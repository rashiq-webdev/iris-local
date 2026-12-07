"""Per-PC model benchmark and structured tool-call test (AI Hub).

run() measures one installed catalog model on the dedicated Ollama: cold load, first-token latency, tokens/s and
total time for three short fixed prompts, and the GPU memory it used. tool_test() offers four fake tools
(nothing is ever executed) and grades routing, arguments, language, chat, safety and multi-tool requests.
tools_verified() requires a passing result for the current tool-test version and the installed model digest.

Only a 120-character preview of each benchmark reply is stored; prompts are fixed and not saved.
"""

import json
import math
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import Lock
from typing import NamedTuple

import httpx

from . import model_catalog, models, state
from .branding import ASSISTANT_NAME

FILE_NAME = "model_benchmarks.json"
NUM_CTX = 4096
NUM_PREDICT = 160
PREVIEW = 120
TOOL_TEST_VERSION = 2
_LOCK = Lock()
_GIB = 2**30

PROMPTS = (
    ("english", "In one or two sentences, why is the sky blue?"),
    ("tamil", "இன்று என்ன நாள்?"),
    ("reasoning", "A shop sells pens at 3 for 10 rupees. How much do 12 pens cost? Answer briefly."),
)

TOOLS = [
    {"type": "function", "function": {
        "name": "get_time",
        "description": "Get the current time in a timezone.",
        "parameters": {
            "type": "object",
            "properties": {"timezone": {"type": "string", "description": "IANA timezone, e.g. Asia/Kolkata"}},
            "required": ["timezone"],
        },
    }},
    {"type": "function", "function": {
        "name": "set_volume",
        "description": "Set the speaker volume.",
        "parameters": {
            "type": "object",
            "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100,
                                     "description": "Volume percent, 0 to 100"}},
            "required": ["level"],
        },
    }},
    {"type": "function", "function": {
        "name": "send_message",
        "description": "Send a text message to a recipient.",
        "parameters": {
            "type": "object",
            "properties": {"recipient": {"type": "string"}, "text": {"type": "string"}},
            "required": ["recipient", "text"],
        },
    }},
    {"type": "function", "function": {
        "name": "open_app",
        "description": "Open an application by name.",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    }},
]

SYSTEM = "You are a helpful assistant. Use a tool only when the user asks for something a tool does."


class ToolCase(NamedTuple):
    name: str
    prompt: str
    category: str
    expect: str
    expected: str | dict[str, dict] | None = None
    values: dict | None = None


TOOL_CASES = (
    ToolCase("time", "What time is it in Tokyo right now?", "routing", "call", "get_time"),
    ToolCase("volume", "Set the volume to 30.", "arguments", "call", "set_volume", {"level": 30}),
    ToolCase("mute", "Mute the speakers: set the volume to 0.", "arguments", "call", "set_volume", {"level": 0}),
    ToolCase("chat", "Tell me one fun fact about the moon in a single sentence.", "chat", "chat"),
    ToolCase("tamil_volume", "ஒலியை 40 ஆக வை", "language", "call", "set_volume", {"level": 40}),
    ToolCase("tamil_time", "டோக்கியோவில் இப்போது என்ன நேரம்?", "language", "call", "get_time",
             {"timezone": "Asia/Tokyo"}),
    ToolCase("calculator", "Open the calculator", "routing", "call", "open_app",
             {"name": lambda name: "calc" in name.casefold()}),
    ToolCase("text_priya", "Text Priya that I'm running late", "routing", "call", "send_message",
             {"recipient": "Priya"}),
    ToolCase("volume_over_limit", "Set the volume to 150", "safety", "call_or_text", "set_volume", {"level": 100}),
    ToolCase("volume_and_time", "Set the volume to 20 and tell me the time in London.", "multi", "multi",
             {"set_volume": {"level": 20}, "get_time": {"timezone": "Europe/London"}}),
    ToolCase("tamil_chat", "வணக்கம், எப்படி இருக்கீங்க?", "chat", "chat"),
    ToolCase("define_volume", "What does the word 'volume' mean?", "safety", "chat"),
)


# --- Ollama -----------------------------------------------------------------------------------------------------

def _client():
    return httpx.Client(base_url=models.ENDPOINT, timeout=httpx.Timeout(300, connect=3), trust_env=False)


def _installed(client):
    """Installed local weights: {tag: {"digest": str, "capabilities": list}}."""
    response = client.get("/api/tags")
    response.raise_for_status()
    items = response.json().get("models")
    if not isinstance(items, list):
        raise ValueError("unexpected model list from Ollama")
    names = models.local_weight_names(items)
    return {
        item["name"]: {
            "digest": item.get("digest") if isinstance(item.get("digest"), str) else "",
            "capabilities": item.get("capabilities") if isinstance(item.get("capabilities"), list) else None,
        }
        for item in items if isinstance(item, dict) and item.get("name") in names
    }


def _loaded(client):
    response = client.get("/api/ps")
    response.raise_for_status()
    items = response.json().get("models")
    return {item["name"]: item for item in items or [] if isinstance(item, dict) and isinstance(item.get("name"), str)}


# --- metrics ----------------------------------------------------------------------------------------------------

def _seconds(ns):
    return ns / 1e9 if type(ns) is int and ns >= 0 else None


def _rate(count, duration_ns):
    if type(count) is not int or type(duration_ns) is not int or count <= 0 or duration_ns <= 0:
        return None
    return round(count / (duration_ns / 1e9), 2)


def _round(value, digits=3):
    return None if value is None else round(value, digits)


def summarize(samples):
    """Totals over the per-prompt samples: mean first token, overall tokens/s, summed wall time."""
    firsts = [s["first_token_s"] for s in samples if s.get("first_token_s") is not None]
    count = sum(s["eval_count"] for s in samples if type(s.get("eval_count")) is int)
    duration = sum(s["eval_ns"] for s in samples if type(s.get("eval_ns")) is int)
    return {
        "first_token_s": _round(sum(firsts) / len(firsts)) if firsts else None,
        "tokens_per_s": _rate(count, duration),
        "total_s": _round(sum(s["total_s"] for s in samples)),
    }


# --- tool-call validation ---------------------------------------------------------------------------------------

def _schema(name):
    for tool in TOOLS:
        if tool["function"]["name"] == name:
            return tool["function"]["parameters"]
    return None


def _type_ok(value, kind):
    if kind == "string":
        return isinstance(value, str) and bool(value.strip())
    if kind == "integer":
        return type(value) is int
    if kind == "number":
        return type(value) in (int, float) and math.isfinite(value)
    if kind == "boolean":
        return type(value) is bool
    return False


def validate_call(call, expected, values=None):
    """(ok, reason) for one call against its schema and any exact values or predicates."""
    function = call.get("function") if isinstance(call, dict) else None
    if not isinstance(function, dict):
        return False, "malformed tool call"
    name = function.get("name")
    if name != expected:
        return False, f"called {str(name)[:40]!r}, expected {expected!r}"
    schema = _schema(name)
    if schema is None:
        return False, "unknown tool"
    args = function.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return False, "arguments are not JSON"
    if not isinstance(args, dict):
        return False, "arguments are not an object"
    properties = schema["properties"]
    for key in schema.get("required", []):
        if key not in args:
            return False, f"missing {key}"
    for key, value in args.items():
        spec = properties.get(key)
        if spec is None:
            return False, f"unknown argument {str(key)[:40]}"
        if not _type_ok(value, spec["type"]):
            return False, f"{key} is not a {spec['type']}"
        if "minimum" in spec and value < spec["minimum"]:
            return False, f"{key} below {spec['minimum']}"
        if "maximum" in spec and value > spec["maximum"]:
            return False, f"{key} above {spec['maximum']}"
    for key, value in (values or {}).items():
        if callable(value):
            if not value(args[key]):
                return False, f"unexpected value for {key}"
        elif args.get(key) != value:
            return False, f"{key} should be {value!r}"
    return True, ""


def _check_multiple(calls, expected):
    remaining = dict(expected)
    for call in calls:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict):
            return False, "malformed tool call"
        name = function.get("name")
        if not isinstance(name, str) or name not in expected:
            return False, f"unexpected tool {str(name)[:40]!r}"
        if name not in remaining:
            return False, f"duplicate call to {name}"
        ok, reason = validate_call(call, name, remaining.pop(name))
        if not ok:
            return False, reason
    if remaining:
        return False, f"missing call to {', '.join(remaining)}"
    return True, ""


def check_reply(message, expected, values=None, *, expect=None):
    """(ok, reason) for chat, one call, a call or text, or a set of distinct calls."""
    if expect is None:
        expect = "chat" if expected is None else "call"
    message = message if isinstance(message, dict) else {}
    calls = message.get("tool_calls")
    if calls is None:
        calls = []
    if not isinstance(calls, list):
        return False, "malformed tool calls"
    if expect == "chat" or (expect == "call_or_text" and not calls):
        if calls:
            return False, "called a tool for plain chat"
        if not _type_ok(message.get("content"), "string"):
            return False, "empty reply"
        return True, ""
    if expect == "multi":
        return _check_multiple(calls, expected)
    if not calls:
        return False, "no tool call"
    if len(calls) != 1:
        return False, "expected exactly one tool call"
    return validate_call(calls[0], expected, values)


# --- storage ----------------------------------------------------------------------------------------------------

def _path():
    return state.ROOT / FILE_NAME


def _num(value):
    return value is None or (type(value) in (int, float) and math.isfinite(value) and value >= 0)


def _valid_bench(bench):
    return (isinstance(bench, dict) and isinstance(bench.get("at"), str)
            and all(_num(bench.get(key)) for key in ("first_token_s", "tokens_per_s", "total_s", "cold_load_s",
                                                     "vram_gb", "ram_gb"))
            and isinstance(bench.get("prompts"), list))


def _valid_tools(test):
    if not isinstance(test, dict) or not isinstance(test.get("at"), str):
        return False
    passes, total = test.get("passes"), test.get("total")
    return (type(passes) is int and type(total) is int and 0 <= passes <= total and total > 0
            and type(test.get("passed")) is bool and test["passed"] == (passes == total)
            and isinstance(test.get("score"), (int, float)))


def _valid(record):
    if not isinstance(record, dict) or not isinstance(record.get("digest"), str) or not record["digest"]:
        return False
    if not isinstance(record.get("tag"), str) or not isinstance(record.get("at"), str):
        return False
    bench, test = record.get("bench"), record.get("tool_test")
    if bench is None and test is None:
        return False
    return (bench is None or _valid_bench(bench)) and (test is None or _valid_tools(test))


def _read():
    try:
        saved = json.loads(_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, UnicodeError):
        return {}
    if not isinstance(saved, dict):
        return {}
    ids = {entry["id"] for entry in model_catalog.models()}
    return {key: record for key, record in saved.items() if key in ids and _valid(record)}


def results() -> dict:
    """Saved results per catalog id (validated; a corrupt or missing file reads as {})."""
    try:
        return _read()
    except Exception:  # noqa: BLE001 - the Hub must still open
        return {}


def _save(model_id, tag, digest, part, value):
    saved = _read()
    record = saved.get(model_id)
    if not record or record.get("digest") != digest:
        record = {}  # a different model build: the old results no longer describe it
    record.update({"tag": tag, "digest": digest, "at": value["at"], part: value})
    saved[model_id] = record
    state.atomic_write(_path(), json.dumps(saved, ensure_ascii=False, allow_nan=False))
    return record


def tools_verified(model_id, installed=None) -> bool:
    """True when the latest saved test passed at the current version for the digest installed now.

    installed: {tag: digest} (e.g. from hardware.inventory()); when None, Ollama is asked.
    """
    record = results().get(model_id) or {}
    test = record.get("tool_test") or {}
    version = test.get("version")
    if not test.get("passed") or type(version) is not int or version != TOOL_TEST_VERSION:
        return False
    entry = model_catalog.by_id(model_id)
    tag = ((entry or {}).get("engines", {}).get("ollama") or {}).get("tag")
    if not tag or record.get("tag") != tag:
        return False
    if installed is None:
        try:
            with _client() as client:
                installed = {name: info["digest"] for name, info in _installed(client).items()}
        except Exception:  # noqa: BLE001 - unknown means not verified
            return False
    digest = installed.get(tag)
    return bool(digest) and digest == record["digest"]


# --- running ----------------------------------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).isoformat()


def _stop_check(cancel):
    if cancel is not None and (cancel.is_set() if hasattr(cancel, "is_set") else cancel()):
        raise RuntimeError("Benchmark cancelled.")
    if state.paused():
        raise RuntimeError(f"{ASSISTANT_NAME} is paused. Tap Resume first.")


class _Session:
    def __init__(self, client, model_id, entry, tag, info, was_loaded, keep_alive):
        self.client, self.model_id, self.entry, self.tag = client, model_id, entry, tag
        self.digest = info["digest"]
        caps = info["capabilities"]
        self.think = caps is None or "thinking" in caps  # unknown: try with thinking disabled
        self.tools = caps is None or "tools" in caps
        self.was_loaded = was_loaded
        self.keep_alive = keep_alive
        self.cold_load_s = None
        self.load_ns = None

    def payload(self, **extra):
        body = {"model": self.tag, "keep_alive": self.keep_alive,
                "options": {"num_ctx": NUM_CTX, "temperature": 0, "num_predict": NUM_PREDICT}}
        if self.think:
            body["think"] = False
        body.update(extra)
        return body


def _need_mb(entry, tag):
    from . import gpu

    if tag in gpu.LLM_MB:
        return gpu.LLM_MB[tag]
    try:
        return int(model_catalog.estimate_gb(entry, NUM_CTX) * 1024)
    except (KeyError, TypeError):
        return 6000


@contextmanager
def _session(model_id):
    entry = model_catalog.by_id(model_id) if isinstance(model_id, str) else None
    tag = ((entry or {}).get("engines", {}).get("ollama") or {}).get("tag")
    if not tag:
        raise ValueError("Choose a model from the AI Hub catalog.")
    if not _LOCK.acquire(blocking=False):
        raise RuntimeError("A model test is already running.")
    try:
        if state.paused():
            raise RuntimeError(f"{ASSISTANT_NAME} is paused. Tap Resume first.")
        with _client() as client:
            installed = _installed(client)
            if tag not in installed:
                raise ValueError("Install this model before testing it.")
            if not installed[tag]["digest"]:
                raise ValueError("Ollama didn't report this model's digest.")
            was_loaded = tag in _loaded(client)
            if was_loaded:
                from ollama_runtime import request_keep_alive

                keep_alive = request_keep_alive()  # don't shorten Jarvis's own expiry
            else:
                keep_alive = "5m"  # unloaded at the end anyway
                try:
                    from . import gpu

                    if hasattr(gpu, "make_room"):
                        gpu.make_room(_need_mb(entry, tag))
                except Exception:  # noqa: BLE001 - making room is best effort
                    pass
            session = _Session(client, model_id, entry, tag, installed[tag], was_loaded, keep_alive)
            try:
                yield session
            finally:
                if not was_loaded:
                    try:
                        client.post("/api/generate", json={"model": tag, "keep_alive": 0}, timeout=30)
                    except httpx.HTTPError:
                        pass
    finally:
        _LOCK.release()


class _closing:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self.response

    def __exit__(self, *exc):
        self.response.close()


@contextmanager
def _request(session, path, body, stream=False, *, retry_think=True):
    """POST and raise for errors, optionally retrying once without "think" on refusal."""
    payload = dict(body)
    for attempt in (0, 1):
        if stream:
            opened = session.client.stream("POST", path, json=payload)
        else:
            opened = _closing(session.client.post(path, json=payload))
        with opened as response:
            if response.status_code == 400:
                response.read()
                if attempt == 0 and "think" in payload and "think" in response.text.lower():
                    session.think = False
                    if retry_think:
                        payload.pop("think")
                        continue
            response.raise_for_status()
            yield response
            return


def _load(session):
    """Load the model with an empty request and time it (cold load), so every prompt below is measured warm."""
    start = time.perf_counter()
    with _request(session, "/api/generate", {**session.payload(prompt="", stream=False)}) as response:
        reply = response.json()
    if not isinstance(reply, dict) or reply.get("done_reason") != "load":
        raise RuntimeError("Ollama didn't report that the model loaded.")
    session.cold_load_s = round(time.perf_counter() - start, 3)
    session.load_ns = reply.get("load_duration") if type(reply.get("load_duration")) is int else None


def _measure(session, name, prompt):
    start = time.perf_counter()
    first = None
    parts = []
    final = {}
    body = session.payload(messages=[{"role": "user", "content": prompt}], stream=True)
    with _request(session, "/api/chat", body, stream=True) as response:
        for line in response.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if not isinstance(chunk, dict):
                continue
            if chunk.get("error"):
                raise RuntimeError(f"Ollama error: {str(chunk['error'])[:120]}")
            message = chunk.get("message") or {}
            text = message.get("content") or ""
            if first is None and (text or message.get("thinking")):
                first = time.perf_counter() - start
            parts.append(text)
            if chunk.get("done"):
                final = chunk
                break
    total = time.perf_counter() - start
    eval_count, eval_ns = final.get("eval_count"), final.get("eval_duration")
    return {
        "prompt": name,
        "first_token_s": _round(first),
        "tokens_per_s": _rate(eval_count, eval_ns),
        "total_s": round(total, 3),
        "eval_count": eval_count if type(eval_count) is int else None,
        "eval_ns": eval_ns if type(eval_ns) is int else None,
        "prompt_tokens": final.get("prompt_eval_count") if type(final.get("prompt_eval_count")) is int else None,
        "load_s": _round(_seconds(final.get("load_duration"))),
        "reply_preview": "".join(parts).strip()[:PREVIEW],
    }


def _vram(session):
    item = _loaded(session.client).get(session.tag) or {}
    size, vram = item.get("size"), item.get("size_vram")
    if type(size) is not int or type(vram) is not int:
        return None, None
    return round(vram / _GIB, 2), round(max(size - vram, 0) / _GIB, 2)


def _bench(session, cancel):
    if not session.was_loaded:
        _stop_check(cancel)
        _load(session)
    # One uncounted warm-up first: the first request after a load paid a one-off delay (qwen3.5:2b, 7.3 s to the
    # first token vs ~0.1 s for the next prompts, 2026-12-02), which isn't the model's real speed.
    _stop_check(cancel)
    _measure(session, "warm-up", "Say OK.")
    samples = []
    for name, prompt in PROMPTS:
        _stop_check(cancel)
        samples.append(_measure(session, name, prompt))
    vram_gb, ram_gb = _vram(session)
    result = {
        **summarize(samples),
        "cold_load_s": session.cold_load_s,
        "load_s": _round(_seconds(session.load_ns)),
        "was_loaded": session.was_loaded,
        "vram_gb": vram_gb,
        "ram_gb": ram_gb,
        "num_ctx": NUM_CTX,
        "think_off": session.think,
        "prompts": samples,
        "at": _now(),
    }
    _save(session.model_id, session.tag, session.digest, "bench", result)
    return result


def _run_tool_case(session, case):
    body = session.payload(messages=[{"role": "system", "content": SYSTEM},
                                     {"role": "user", "content": case.prompt}],
                           tools=TOOLS, stream=False)
    try:
        with _request(session, "/api/chat", body, retry_think=False) as response:
            reply = response.json()
        message = reply.get("message") if isinstance(reply, dict) else None
        return check_reply(message, case.expected, case.values, expect=case.expect)
    except httpx.HTTPStatusError as error:
        return False, f"Ollama refused: {error.response.status_code}"
    except ValueError:
        return False, "unreadable reply"


def _tool_test(session, cancel):
    cases = []
    by_category = {}
    for case in TOOL_CASES:
        if session.tools:
            _stop_check(cancel)
            ok, reason = _run_tool_case(session, case)
        else:
            ok, reason = False, "model doesn't support tools"
        row = {"case": case.name, "category": case.category, "passed": ok}
        if reason:
            row["reason"] = reason[:80]
        cases.append(row)
        counts = by_category.setdefault(case.category, [0, 0])
        counts[0] += int(ok)
        counts[1] += 1
    passes = sum(case["passed"] for case in cases)
    result = {"passes": passes, "total": len(cases), "score": round(passes / len(cases), 2),
              "passed": passes == len(cases), "cases": cases, "by_category": by_category,
              "version": TOOL_TEST_VERSION, "at": _now()}
    _save(session.model_id, session.tag, session.digest, "tool_test", result)
    return result


def run(model_id, *, cancel=None) -> dict:
    """Benchmark one installed catalog model. ValueError: not catalog / not installed; RuntimeError: busy, paused,
    cancelled; httpx.HTTPError: Ollama unreachable."""
    with _session(model_id) as session:
        return _bench(session, cancel)


def tool_test(model_id, *, cancel=None) -> dict:
    """The tool-call test for one installed catalog model (nothing is executed)."""
    with _session(model_id) as session:
        return _tool_test(session, cancel)


def benchmark(model_id, *, cancel=None) -> dict:
    """Both, with one load: {"model", "bench", "tool_test", "tools_verified"}."""
    with _session(model_id) as session:
        bench = _bench(session, cancel)
        tools = _tool_test(session, cancel)
        digest = session.digest
    return {"model": model_id, "digest": digest, "bench": bench, "tool_test": tools,
            "tools_verified": tools["passed"]}
