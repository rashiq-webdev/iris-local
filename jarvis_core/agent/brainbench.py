"""Brain benchmark harness (Intelligence 2.0, M4): measures INSTALLED Ollama models, one at a time, within safety rails.

What it measures per model: load time, prompt-evaluation and generation tokens/s, time to first token, peak GPU memory
(nvidia-smi sampling), peak Ollama RAM and lowest free system RAM, how much of the model Ollama put on the GPU, and a
small deterministic quality probe set (JSON tool calls, arithmetic, instruction following, Tamil and English echo and
translation, and a coding probe whose output is executed against unit tests in a temp directory).

Safety rails (all enforced by the runner itself and tested with fakes):
  * models run strictly one at a time, smallest first; nothing is ever pulled or downloaded;
  * before each load: free RAM >= MIN_FREE_RAM_MB and GPU memory used by other processes < MAX_OTHER_GPU_MB, else the
    run records "skipped: resources" for that model and STOPS (no retry loop);
  * if Ollama already holds a model this runner did not load, the run stops: it never evicts the owner's models;
  * free RAM below ABORT_FREE_RAM_MB while a model runs aborts it and unloads it;
  * the model is always unloaded afterwards (keep_alive 0), even after an error or an abort;
  * a global time limit; Iris's own settings are never read or written here.
The engine and the resource monitor are injected, so tests use fakes and never touch a real Ollama or GPU.
"""

import ast
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

MIN_FREE_RAM_MB = 2500
MAX_OTHER_GPU_MB = 3000
ABORT_FREE_RAM_MB = 1200
GLOBAL_LIMIT_S = 40 * 60
CALL_TIMEOUT_S = 150
NUM_CTX = 4096
RUNS = 3
SPEED_NUM_PREDICT = 128
PROBE_NUM_PREDICT = 200
SAMPLE_EVERY_S = 0.5


# ------------------------------------------------------------------------------------------------ result types
@dataclass
class ChatResult:
    text: str = ""
    tool_calls: list = field(default_factory=list)
    ttft_s: float | None = None
    total_s: float = 0.0
    prompt_tokens: int = 0
    prompt_eval_s: float = 0.0
    gen_tokens: int = 0
    gen_s: float = 0.0
    load_s: float = 0.0
    aborted: bool = False
    error: str = ""


# ------------------------------------------------------------------------------------------------ real engine
class OllamaEngine:
    """Raw HTTP to the Ollama the Iris server uses. Read-only apart from loading and unloading the model under test."""

    def __init__(self, base_url="http://127.0.0.1:11436"):
        self.base = base_url.rstrip("/")
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _open(self, path, body=None, timeout=15):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data,
                                         headers={"Content-Type": "application/json"} if data else {})
        return self._opener.open(request, timeout=timeout)

    def _json(self, path, body=None, timeout=15):
        with self._open(path, body, timeout) as response:
            return json.load(response)

    def version(self):
        return self._json("/api/version")["version"]

    def list_models(self):
        return self._json("/api/tags")["models"]

    def show(self, tag):
        return self._json("/api/show", {"model": tag})

    def loaded(self):
        return self._json("/api/ps")["models"]

    def load(self, tag, options):
        started = time.monotonic()
        self._json("/api/generate", {"model": tag, "prompt": "", "stream": False, "keep_alive": "10m",
                                     "options": options}, timeout=300)
        return time.monotonic() - started

    def unload(self, tag):
        try:
            self._json("/api/generate", {"model": tag, "prompt": "", "stream": False, "keep_alive": 0}, timeout=30)
        except Exception:  # noqa: BLE001 - the runner checks /api/ps afterwards
            pass

    def chat(self, tag, messages, options, *, tools=None, fmt=None, abort=None, timeout=CALL_TIMEOUT_S):
        body = {"model": tag, "messages": messages, "stream": True, "think": False, "keep_alive": "10m",
                "options": options}
        if tools:
            body["tools"] = tools
        if fmt:
            body["format"] = fmt
        result = ChatResult()
        started = time.monotonic()
        parts = []
        try:
            with self._open("/api/chat", body, timeout=timeout) as response:
                for line in response:
                    if abort is not None and abort.is_set():
                        result.aborted = True
                        break
                    if time.monotonic() - started > timeout:
                        result.error = "call timeout"
                        break
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    message = chunk.get("message") or {}
                    piece = (message.get("content") or "") + (message.get("thinking") or "")
                    if piece and result.ttft_s is None:
                        result.ttft_s = time.monotonic() - started
                    parts.append(message.get("content") or "")
                    for call in message.get("tool_calls") or []:
                        if result.ttft_s is None:
                            result.ttft_s = time.monotonic() - started
                        result.tool_calls.append(call.get("function") or call)
                    if chunk.get("done"):
                        result.prompt_tokens = int(chunk.get("prompt_eval_count") or 0)
                        result.prompt_eval_s = (chunk.get("prompt_eval_duration") or 0) / 1e9
                        result.gen_tokens = int(chunk.get("eval_count") or 0)
                        result.gen_s = (chunk.get("eval_duration") or 0) / 1e9
                        result.load_s = (chunk.get("load_duration") or 0) / 1e9
        except Exception as error:  # noqa: BLE001
            result.error = f"{type(error).__name__}: {error}"[:200]
        result.text = "".join(parts)
        result.total_s = time.monotonic() - started
        return result


# ---------------------------------------------------------------------------------------------- real monitor
class SystemMonitor:
    """GPU memory from nvidia-smi, RAM from psutil. Every method returns None when it cannot read."""

    def _smi(self, query):
        try:
            out = subprocess.run(["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10).stdout.strip().splitlines()[0]
            return [part.strip() for part in out.split(",")]
        except Exception:  # noqa: BLE001
            return None

    def gpu_used_mb(self):
        row = self._smi("memory.used")
        return float(row[0]) if row else None

    def gpu_total_mb(self):
        row = self._smi("memory.total")
        return float(row[0]) if row else None

    def driver(self):
        row = self._smi("driver_version")
        return row[0] if row else None

    def ram_free_mb(self):
        try:
            import psutil

            return psutil.virtual_memory().available / 2**20
        except Exception:  # noqa: BLE001
            return None

    def ram_total_mb(self):
        try:
            import psutil

            return psutil.virtual_memory().total / 2**20
        except Exception:  # noqa: BLE001
            return None

    def ollama_ram_mb(self):
        try:
            import psutil

            total = 0
            for process in psutil.process_iter(["name", "memory_info"]):
                # The model itself runs in llama-server.exe, a child of ollama.exe.
                if (process.info["name"] or "").lower().startswith(("ollama", "llama-server")) and process.info["memory_info"]:
                    total += process.info["memory_info"].rss
            return total / 2**20
        except Exception:  # noqa: BLE001
            return None

    def programs_mb(self):
        """{program: {"ram", "reserved", "n"}} in MiB, all processes of one name together; reserved = private bytes on Windows.
        Names only: no command line, path or user."""
        try:
            import psutil

            found = {}
            for process in psutil.process_iter(["name", "memory_info"]):
                info = process.info["memory_info"]
                if info:
                    entry = found.setdefault((process.info["name"] or "?").lower(), {"ram": 0.0, "reserved": 0.0, "n": 0})
                    entry["ram"] += info.rss / 2**20
                    entry["reserved"] += getattr(info, "private", info.vms) / 2**20
                    entry["n"] += 1
            return found
        except Exception:  # noqa: BLE001
            return None


class Watch:
    """Samples the monitor on a thread while a model is in use: peaks, lowest free RAM, and the RAM abort rail."""

    def __init__(self, monitor, *, on_abort, abort_free_mb=ABORT_FREE_RAM_MB, every=SAMPLE_EVERY_S):
        self.monitor, self.on_abort, self.abort_free_mb, self.every = monitor, on_abort, abort_free_mb, every
        self.abort = threading.Event()
        self.peak_gpu_used_mb = None
        self.peak_ollama_ram_mb = None
        self.min_free_ram_mb = None
        self._programs_at_start = self._programs_at_low = None  # who held the memory when the least was free
        self._low_seen = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def sample(self):
        gpu, ram, free = self.monitor.gpu_used_mb(), self.monitor.ollama_ram_mb(), self.monitor.ram_free_mb()
        if gpu is not None:
            self.peak_gpu_used_mb = gpu if self.peak_gpu_used_mb is None else max(self.peak_gpu_used_mb, gpu)
        if ram is not None:
            self.peak_ollama_ram_mb = ram if self.peak_ollama_ram_mb is None else max(self.peak_ollama_ram_mb, ram)
        if free is not None:
            self.min_free_ram_mb = free if self.min_free_ram_mb is None else min(self.min_free_ram_mb, free)
            self._note_programs(free)
            if free < self.abort_free_mb and not self.abort.is_set():
                self.abort.set()
                self.on_abort()

    def _note_programs(self, free):
        # Listing every process takes about 0.1 s: only at the start, and when free memory is 256 MiB under the last list or
        # crosses the abort rail.
        read = getattr(self.monitor, "programs_mb", None)
        crossed = free < self.abort_free_mb and not self.abort.is_set()
        if read is None or not (self._low_seen is None or crossed or free < self._low_seen - 256):
            return
        programs = read()
        if programs is None:
            return
        if self._programs_at_start is None:
            self._programs_at_start = programs
        self._programs_at_low, self._low_seen = programs, free

    def memory_growth(self, top=8):
        """What grew most between the start and the lowest free memory: [{"program", "n", "ram_mb", "grew_mb", "reserved_mb",
        "reserved_grew_mb"}], biggest first."""
        if not self._programs_at_low:
            return []
        none = {"ram": 0.0, "reserved": 0.0, "n": 0}
        rows = []
        for name, now in self._programs_at_low.items():
            was = self._programs_at_start.get(name, none)
            rows.append({"program": name, "n": now["n"], "ram_mb": round(now["ram"]), "grew_mb": round(now["ram"] - was["ram"]),
                         "reserved_mb": round(now["reserved"]), "reserved_grew_mb": round(now["reserved"] - was["reserved"])})
        return sorted(rows, key=lambda row: -max(row["grew_mb"], row["reserved_grew_mb"]))[:top]

    def _loop(self):
        while not self._stop.is_set():
            self.sample()
            self._stop.wait(self.every)

    def __enter__(self):
        self.sample()
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=5)
        self.sample()
        return False


# --------------------------------------------------------------------------------------------------- probes
def _norm(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    return text.strip()


def _number(text):
    found = re.findall(r"-?\d+(?:\.\d+)?", _norm(text).replace(",", ""))
    return float(found[-1]) if found else None


def extract_code(text):
    found = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text or "", re.S)
    return (found[0] if found else _norm(text)).strip()


SAFE_IMPORTS = {"math", "re", "itertools", "collections", "string", "functools", "typing"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "input", "globals", "locals", "getattr", "setattr",
                "breakpoint", "exit", "quit"}


def code_is_safe(source):
    """Static allowlist before any model-written code runs: only a few pure-computation imports, no file, process or
    dynamic-code calls. This plus a temp cwd, `-I`, a clean environment and a timeout is the sandbox."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False, "syntax error"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in SAFE_IMPORTS:
                    return False, f"import {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in SAFE_IMPORTS or node.level:
                return False, f"import from {node.module}"
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            return False, f"name {node.id}"
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            return False, f"attribute {node.attr}"
    return True, ""


def run_code_tests(source, tests, *, sandbox_root=None, timeout=10):
    """Run `source` plus `tests` (assert statements) in a fresh temp dir with a clean interpreter. True when all pass."""
    ok, why = code_is_safe(source)
    if not ok:
        return False, f"rejected: {why}"
    with tempfile.TemporaryDirectory(prefix="brainbench-", dir=sandbox_root) as directory:
        path = Path(directory) / "case.py"
        path.write_text(source + "\n\n" + tests + "\nprint('OK')\n", encoding="utf-8")
        env = {"PYTHONIOENCODING": "utf-8", "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        try:
            done = subprocess.run([sys.executable, "-I", str(path)], cwd=directory, capture_output=True, text=True,
                                  timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            return False, "timeout"
        return done.returncode == 0 and done.stdout.strip().endswith("OK"), (done.stderr.strip()[-120:] or "")


@dataclass(frozen=True)
class Probe:
    id: str
    category: str                 # tool_json | tool_native | reasoning | format | language | coding
    prompt: str
    check: object                 # callable(result: ChatResult, probe) -> bool
    fmt: str | None = None
    tools: tuple = ()
    tests: str = ""
    system: str = ""
    needs_capability: str = ""    # e.g. "tools": recorded as unsupported, not as a failure, when absent


WEATHER_TOOL = {"type": "function", "function": {
    "name": "get_weather", "description": "Current weather for a city.",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}


def _json_tool(result, _):
    try:
        data = json.loads(_norm(result.text))
    except ValueError:
        return False
    args = data.get("arguments") if isinstance(data, dict) else None
    return (isinstance(data, dict) and data.get("tool") == "get_weather" and isinstance(args, dict)
            and "chennai" in str(args.get("city", "")).lower())


def _json_object(result, _):
    try:
        data = json.loads(_norm(result.text))
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("name") == "Asha" and data.get("age") == 31


def _native_tool(result, _):
    for call in result.tool_calls:
        args = call.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        if call.get("name") == "get_weather" and "chennai" in str((args or {}).get("city", "")).lower():
            return True
    return False


def _equals_number(value):
    return lambda result, _: _number(result.text) == value


def _exact(value):
    return lambda result, _: _norm(result.text).strip(" .\"'`*") == value


def _any_of(*values):
    return lambda result, _: any(value in _norm(result.text) for value in values)


def _three_words(result, _):
    words = _norm(result.text).strip(" .!").split()
    return len(words) == 3 and all(word.isalpha() and word.islower() for word in words)


def _coding(result, probe):
    return run_code_tests(extract_code(result.text), probe.tests)[0]


PROBES = (
    Probe("tool_json_weather", "tool_json",
          'You can call one tool. Tool get_weather(city: string). Reply with ONE JSON object only, in the form '
          '{"tool": "<name>", "arguments": {...}}. User: What is the weather in Chennai right now?',
          _json_tool, fmt="json"),
    Probe("tool_json_object", "tool_json",
          'Reply with only a JSON object with keys "name" and "age" for: Asha is 31 years old.', _json_object,
          fmt="json"),
    Probe("tool_native_weather", "tool_native", "What is the weather in Chennai right now?", _native_tool,
          tools=(WEATHER_TOOL,), needs_capability="tools"),
    Probe("arith_product", "reasoning", "What is 17 * 23? Reply with only the number.", _equals_number(391)),
    Probe("arith_sum", "reasoning", "What is 48 + 79? Reply with only the number.", _equals_number(127)),
    Probe("word_problem", "reasoning",
          "A train travels at 60 km/h for 2.5 hours. How many kilometres does it cover? Reply with only the number.",
          _equals_number(150)),
    Probe("format_three_words", "format",
          "Reply with exactly three words, all lowercase letters, no punctuation, about the sea.", _three_words),
    Probe("format_csv", "format", "Write the numbers 1 to 5 separated by commas with no spaces. Nothing else.",
          _exact("1,2,3,4,5")),
    Probe("format_yes_no", "format", "Is 7 a prime number? Answer with only YES or NO.", _exact("YES")),
    Probe("lang_echo_tamil", "language",
          "Repeat exactly this sentence and nothing else: வணக்கம், நீங்கள் எப்படி இருக்கிறீர்கள்?",
          _any_of("வணக்கம், நீங்கள் எப்படி இருக்கிறீர்கள்?")),
    Probe("lang_echo_english", "language", "Repeat exactly this sentence and nothing else: The quick brown fox.",
          _exact("The quick brown fox")),
    Probe("lang_en_to_ta", "language", "Translate to Tamil, reply with only the Tamil text: Good morning",
          _any_of("காலை வணக்கம்")),
    Probe("lang_ta_to_en", "language", "Translate to English, reply with only the English word: தண்ணீர்",
          lambda result, _: _norm(result.text).strip(" .\"'").lower() == "water"),
    Probe("code_palindrome", "coding",
          "Write a Python function is_palindrome(s) that returns True when the string s reads the same forwards and "
          "backwards, ignoring case and non-alphanumeric characters. Reply with only the code in one python block.",
          _coding, tests="assert is_palindrome('A man, a plan, a canal: Panama') is True\n"
                         "assert is_palindrome('hello') is False\nassert is_palindrome('') is True\n"
                         "assert is_palindrome('No lemon, no melon') is True"),
    Probe("code_fizzbuzz", "coding",
          "Write a Python function fizzbuzz(n) returning a list of strings for 1..n: 'Fizz' for multiples of 3, "
          "'Buzz' for multiples of 5, 'FizzBuzz' for both, otherwise the number as a string. Reply with only the code "
          "in one python block.",
          _coding, tests="assert fizzbuzz(5) == ['1','2','Fizz','4','Buzz']\nassert fizzbuzz(15)[-1] == 'FizzBuzz'\n"
                         "assert fizzbuzz(0) == []"),
)

_FILLER = ("The harbour was quiet at dawn. Fishermen mended their nets while gulls circled above the water, and a "
           "small bakery on the corner opened its shutters. ") * 6


def speed_prompt(nonce):
    """A prompt of a few hundred tokens that is different on every run, so Ollama cannot reuse a cached prefix."""
    return f"Run {nonce}. {_FILLER}\nNow write a long, detailed explanation of how photosynthesis works."


# ------------------------------------------------------------------------------------------------- the runner
def _median(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 3) if values else None


def _rate(tokens, seconds):
    return round(tokens / seconds, 2) if tokens and seconds and seconds > 0 else None


@dataclass
class Limits:
    min_free_ram_mb: float = MIN_FREE_RAM_MB
    max_other_gpu_mb: float = MAX_OTHER_GPU_MB
    abort_free_ram_mb: float = ABORT_FREE_RAM_MB
    global_limit_s: float = GLOBAL_LIMIT_S
    runs: int = RUNS
    num_ctx: int = NUM_CTX
    sample_every_s: float = SAMPLE_EVERY_S


class Runner:
    def __init__(self, engine, monitor, *, limits=None, clock=time.monotonic, probes=PROBES, log=print,
                 unload_wait_s=20.0, sleep=time.sleep):
        self.engine, self.monitor, self.limits, self.clock = engine, monitor, limits or Limits(), clock
        self.probes, self.log, self.unload_wait_s, self.sleep = probes, log, unload_wait_s, sleep
        self.unloaded = []   # every unload this runner issued (tests read it)

    # -- helpers
    def _options(self, seed, num_predict, temperature=0.0):
        return {"num_ctx": self.limits.num_ctx, "temperature": temperature, "seed": seed, "num_predict": num_predict}

    def _unload_and_wait(self, tag):
        self.engine.unload(tag)
        self.unloaded.append(tag)
        deadline = self.clock() + self.unload_wait_s
        while True:
            try:
                names = [item.get("name") for item in self.engine.loaded()]
            except Exception:  # noqa: BLE001
                return False
            if tag not in names:
                return True
            if self.clock() >= deadline:
                return False
            self.sleep(0.5)

    def _resource_problem(self):
        free = self.monitor.ram_free_mb()
        if free is None or free < self.limits.min_free_ram_mb:
            return f"free RAM {None if free is None else round(free)} MiB < {self.limits.min_free_ram_mb:.0f} MiB"
        used = self.monitor.gpu_used_mb()
        if used is not None and used >= self.limits.max_other_gpu_mb:
            return f"GPU memory used by other processes {round(used)} MiB >= {self.limits.max_other_gpu_mb:.0f} MiB"
        return ""

    # -- one model
    def run_model(self, row, deadline):
        """The result entry for one model. Always unloads it (keep_alive 0) before returning."""
        tag = row["name"]
        entry = {"tag": tag, "size_gb": round(row.get("size", 0) / 1e9, 2),
                 "parameter_size": (row.get("details") or {}).get("parameter_size"),
                 "quantization": (row.get("details") or {}).get("quantization_level"),
                 "capabilities": row.get("capabilities") or [], "status": "ran", "reason": ""}
        problem = self._resource_problem()
        if problem:
            entry.update(status="skipped: resources", reason=problem)
            return entry
        baseline_gpu = self.monitor.gpu_used_mb()
        entry["gpu_baseline_mb"] = baseline_gpu
        watch = Watch(self.monitor, on_abort=lambda: self.engine.unload(tag), abort_free_mb=self.limits.abort_free_ram_mb,
                      every=self.limits.sample_every_s)
        try:
            with watch:
                try:
                    wall = self.engine.load(tag, {"num_ctx": self.limits.num_ctx})
                except Exception as error:  # noqa: BLE001
                    entry.update(status="failed: load", reason=f"{type(error).__name__}: {error}"[:200])
                    return entry
                entry["load_seconds"] = round(wall, 2)
                try:
                    ps = [item for item in self.engine.loaded() if item.get("name") == tag]
                    if ps:
                        size, vram = ps[0].get("size") or 0, ps[0].get("size_vram") or 0
                        entry["loaded_size_mib"] = round(size / 2**20)
                        entry["gpu_offload_pct"] = round(100 * vram / size, 1) if size else None
                        entry["context_length"] = ps[0].get("context_length")
                except Exception:  # noqa: BLE001
                    pass
                try:
                    entry["speed"] = self._speed(tag, watch, deadline)
                    if not watch.abort.is_set() and self.clock() < deadline:
                        entry["probes"] = self._probes(tag, row, watch, deadline)
                except Exception as error:  # noqa: BLE001 - recorded; the finally block still unloads the model
                    entry.update(status="failed: error", reason=f"{type(error).__name__}: {error}"[:200])
                if entry["status"].startswith("failed"):
                    pass
                elif watch.abort.is_set():
                    entry.update(status="aborted: free RAM below the abort rail", reason="free RAM fell under "
                                 f"{self.limits.abort_free_ram_mb:.0f} MiB")
                elif self.clock() >= deadline:
                    entry.update(status="stopped: time limit", reason="global time limit reached")
        finally:
            entry["unloaded"] = self._unload_and_wait(tag)  # always, even after a failed load or an abort
            entry["peak_gpu_used_mb"] = watch.peak_gpu_used_mb
            entry["peak_gpu_delta_mb"] = (round(watch.peak_gpu_used_mb - baseline_gpu)
                                          if watch.peak_gpu_used_mb is not None and baseline_gpu is not None else None)
            entry["peak_ollama_ram_mb"] = None if watch.peak_ollama_ram_mb is None else round(watch.peak_ollama_ram_mb)
            entry["min_free_ram_mb"] = None if watch.min_free_ram_mb is None else round(watch.min_free_ram_mb)
        return entry

    def _speed(self, tag, watch, deadline):
        runs = []
        for index in range(self.limits.runs):
            if watch.abort.is_set() or self.clock() >= deadline:
                break
            result = self.engine.chat(tag, [{"role": "user", "content": speed_prompt(f"{tag}-{index}-{time.time_ns()}")}],
                                      self._options(index, SPEED_NUM_PREDICT, 0.2), abort=watch.abort)
            if result.error or result.aborted:
                runs.append({"error": result.error or "aborted"})
                continue
            runs.append({"ttft_s": None if result.ttft_s is None else round(result.ttft_s, 3),
                         "prompt_tokens": result.prompt_tokens,
                         "prompt_tps": _rate(result.prompt_tokens, result.prompt_eval_s),
                         "gen_tokens": result.gen_tokens, "gen_tps": _rate(result.gen_tokens, result.gen_s)})
        good = [r for r in runs if "error" not in r]
        return {"runs": runs, "num_ctx": self.limits.num_ctx, "ttft_s_median": _median(r["ttft_s"] for r in good),
                "prompt_tps_median": _median(r["prompt_tps"] for r in good),
                "gen_tps_median": _median(r["gen_tps"] for r in good)}

    def _probes(self, tag, row, watch, deadline):
        caps = set(row.get("capabilities") or [])
        out = {}
        for probe in self.probes:
            if probe.needs_capability and probe.needs_capability not in caps:
                out[probe.id] = {"category": probe.category, "status": "unsupported", "passed": 0, "runs": 0}
                continue
            passed = ran = 0
            errors = []
            for index in range(self.limits.runs):
                if watch.abort.is_set() or self.clock() >= deadline:
                    break
                messages = ([{"role": "system", "content": probe.system}] if probe.system else []) + \
                    [{"role": "user", "content": probe.prompt}]
                result = self.engine.chat(tag, messages, self._options(100 + index, PROBE_NUM_PREDICT, 0.3 if index else 0.0),
                                          tools=list(probe.tools) or None, fmt=probe.fmt, abort=watch.abort)
                if result.error or result.aborted:
                    errors.append(result.error or "aborted")
                    continue
                ran += 1
                try:
                    passed += bool(probe.check(result, probe))
                except Exception:  # noqa: BLE001 - a checker error counts as a failed run
                    pass
            out[probe.id] = {"category": probe.category, "status": "ran" if ran else "no result", "passed": passed,
                             "runs": ran, **({"errors": errors[:2]} if errors else {})}
        return out

    # -- the whole run
    def run(self, only=None):
        started = self.clock()
        deadline = started + self.limits.global_limit_s
        rows = [row for row in self.engine.list_models() if isinstance(row, dict) and row.get("name")
                and (row.get("size") or 0) > 0 and not row.get("remote_model") and not row.get("remote_host")]
        if only:
            rows = [row for row in rows if row["name"] in only]
        rows.sort(key=lambda row: row.get("size") or 0)
        entries, stopped = [], ""
        for row in rows:
            if stopped:
                entries.append({"tag": row["name"], "status": f"not run: {stopped}", "reason": stopped})
                continue
            if self.clock() >= deadline:
                stopped = "global time limit reached"
                entries.append({"tag": row["name"], "status": f"not run: {stopped}", "reason": stopped})
                continue
            try:
                foreign = [item.get("name") for item in self.engine.loaded()]
            except Exception as error:  # noqa: BLE001
                foreign = None
                stopped = f"Ollama /api/ps unreadable ({type(error).__name__})"
            if foreign:
                stopped = f"skipped: resources (Ollama already holds {', '.join(foreign)}; never evicting them)"
            if stopped:
                entries.append({"tag": row["name"], "status": "skipped: resources" if foreign else "not run",
                                "reason": stopped})
                continue
            self.log(f"[bench] {row['name']}")
            entry = self.run_model(row, deadline)
            clean = entry.get("unloaded", True)
            entries.append(entry)
            if entry["status"] == "skipped: resources":
                stopped = f"stopped after a resource skip ({entry['reason']}); not retried"
            elif entry["status"].startswith(("aborted", "stopped", "failed")) or not clean:
                stopped = f"stopped after {row['name']}: {entry['status']}"
        return {"models": entries, "stopped": stopped, "elapsed_s": round(self.clock() - started, 1)}


# ---------------------------------------------------------------------------------------------- summarising
def summarise(entry):
    """Pass rates per category and overall (unsupported probes excluded) for one measured model."""
    probes = entry.get("probes") or {}
    cats = {}
    for result in probes.values():
        if result.get("status") != "ran" or not result.get("runs"):
            continue
        cat = cats.setdefault(result["category"], [0, 0])
        cat[0] += result["passed"]
        cat[1] += result["runs"]
    by_cat = {name: round(p / n, 2) for name, (p, n) in cats.items() if n}
    total = sum(n for _, n in cats.values())
    overall = round(sum(p for p, _ in cats.values()) / total, 2) if total else None
    return {"by_category": by_cat, "overall": overall, "runs_scored": total}


def recommendations(result):
    """Role -> model from the measured entries only. Each row cites its evidence; an unmeasured role says so."""
    measured = []
    for entry in result.get("models", []):
        if entry.get("status") != "ran" or not (entry.get("speed") or {}).get("gen_tps_median"):
            continue
        s = summarise(entry)
        measured.append({"tag": entry["tag"], "tps": entry["speed"]["gen_tps_median"], "overall": s["overall"] or 0.0,
                         "cat": s["by_category"], "gpu": entry.get("gpu_offload_pct"),
                         "vram": entry.get("peak_gpu_delta_mb"), "size": entry.get("size_gb") or 0})
    rows = []

    def cite(m):
        return (f"{m['tag']}: {m['tps']} tok/s, quality {m['overall']:.2f}, GPU offload {m['gpu']}%, "
                f"peak GPU +{m['vram']} MiB")

    if not measured:
        for role in ("fast", "chat", "deep", "coder", "vision", "verifier"):
            rows.append((role, "not measured", "no model completed a measured run"))
        return rows
    on_gpu = [m for m in measured if (m["gpu"] or 0) >= 99] or measured
    rows.append(("fast", *(lambda m: (m["tag"], cite(m)))(max(
        [m for m in on_gpu if m["cat"].get("tool_json", 0) >= 0.5] or on_gpu, key=lambda m: (m["tps"], m["overall"])))))
    rows.append(("chat", *(lambda m: (m["tag"], cite(m)))(max(on_gpu, key=lambda m: (m["overall"], m["tps"])))))
    deep = max(measured, key=lambda m: (m["cat"].get("reasoning", 0), m["overall"], m["size"]))
    rows.append(("deep", deep["tag"], cite(deep) + f", reasoning {deep['cat'].get('reasoning', 0):.2f}"))
    coders = [m for m in measured if "coding" in m["cat"]]
    if coders:
        coder = max(coders, key=lambda m: (m["cat"]["coding"], m["overall"], m["tps"]))
        rows.append(("coder", coder["tag"], cite(coder) + f", coding {coder['cat']['coding']:.2f}"))
    else:
        rows.append(("coder", "not measured", "no coding probe result"))
    rows.append(("vision", "not measured", "this harness has no vision probe"))
    fast = rows[0]
    rows.append(("verifier", "deterministic checks first; model only when undecided: " + fast[1], fast[2]))
    return rows


def render_markdown(result):
    """BRAIN_BENCH.md body, built only from a real result dict."""
    meta = result["meta"]
    lines = ["# Brain benchmark (measured)", "",
             f"Generated from `eval/results/{meta.get('file', '')}` by `scripts/bench_brains.py` (`--render`). Every number "
             "below came from that real run on the machine described here; anything not in the table was not measured.", "",
             "## Machine", "",
             f"- Date: {meta.get('date')}; commit `{meta.get('commit')}`",
             f"- GPU: {meta.get('gpu')} ({meta.get('gpu_total_mb')} MiB), driver {meta.get('driver')}",
             f"- RAM: {meta.get('ram_total_mb')} MiB total, {meta.get('ram_free_at_start_mb')} MiB free at start; "
             f"CPU: {meta.get('cpu')}",
             f"- Ollama {meta.get('ollama_version')} at {meta.get('ollama_url')}; fixed num_ctx {meta.get('num_ctx')}, "
             "temperature 0 to 0.3, think off",
             f"- Rails: free RAM >= {meta['limits']['min_free_ram_mb']} MiB to start, abort below "
             f"{meta['limits']['abort_free_ram_mb']} MiB, other-process GPU < {meta['limits']['max_other_gpu_mb']} MiB, "
             f"{meta['limits']['runs']} runs per probe", "",
             "## Results", "",
             "| Model | Status | Load s | TTFT s | Prompt tok/s | Gen tok/s | GPU % | Peak GPU +MiB | Peak Ollama RAM MiB "
             "| Min free RAM MiB | Quality |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for entry in result["models"]:
        speed = entry.get("speed") or {}
        quality = summarise(entry)
        cells = [entry["tag"], entry["status"] + (f" ({entry['reason']})" if entry.get("reason") and entry["reason"] not in entry["status"] else ""),
                 entry.get("load_seconds"), speed.get("ttft_s_median"), speed.get("prompt_tps_median"),
                 speed.get("gen_tps_median"), entry.get("gpu_offload_pct"), entry.get("peak_gpu_delta_mb"),
                 entry.get("peak_ollama_ram_mb"), entry.get("min_free_ram_mb"), quality["overall"]]
        lines.append("| " + " | ".join("-" if c is None else str(c) for c in cells) + " |")
    lines += ["", "Quality is the pass rate over all probe runs (unsupported probes excluded): "
              "category pass rates per model:", ""]
    for entry in result["models"]:
        if entry.get("probes"):
            lines.append(f"- {entry['tag']}: " + ", ".join(f"{k} {v:.2f}" for k, v in summarise(entry)["by_category"].items()))
    if result.get("stopped"):
        lines += ["", f"Run stopped: {result['stopped']}."]
    lines += ["", "## Recommended roles for this machine (from the rows above only)", "",
              "| Role | Model | Evidence |", "|---|---|---|"]
    for role, model, evidence in recommendations(result):
        lines.append(f"| {role} | {model} | {evidence} |")
    lines += ["", "Small sample: 3 runs per probe, one machine, one day. Treat differences of a few points as noise.", "",
              NOT_MEASURED]
    return "\n".join(lines) + "\n"


NOT_MEASURED = """## Settings worth trying (documented, NOT measured here, NOT implemented)

These are real Ollama / llama.cpp options. None was tested on this machine by this benchmark, so no speed or quality
claim is made for them. Ollama reads them from the server environment (restart needed), not per request.

- KV-cache quantisation: `OLLAMA_KV_CACHE_TYPE=q8_0` (about half the cache memory of f16) or `q4_0`. Needs flash
  attention. Expect more context for the same VRAM; quality impact not measured.
- Flash attention: `OLLAMA_FLASH_ATTENTION=1`. Lowers attention memory use; speed effect not measured.
- CPU offload: per-request option `num_gpu` (layers on the GPU). Fewer layers frees VRAM for context but is slower;
  `OLLAMA_GPU_OVERHEAD` reserves VRAM for other apps.
- Residency: `keep_alive` per request and `OLLAMA_MAX_LOADED_MODELS` decide how many models stay loaded.
- Vision, and any model not in the table: not measured.
"""


def write_results(result, directory, *, date):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"brainbench-{date}.json"
    counter = 2
    while path.exists():
        path = directory / f"brainbench-{date}-{counter}.json"
        counter += 1
    result["meta"]["file"] = path.name
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    return path
