"""Compare Jarvis's local brains on Jarvis-shaped requests (launch brief B2).

Measures, per engine and per number of tool schemas sent (0, 6, 18: what the router sends at most):
- time to first token (prefill: the system prompt + tool schemas + the question), separately from
- decode speed (completion tokens per second after the first token),
through each engine's OpenAI-compatible streaming endpoint, with the real Jarvis system prompt and real tool schemas.

    python scripts/benchmark_brains.py --engine ollama --model qwen3.5:9b
    python scripts/benchmark_brains.py --engine colibri            (the deep brain set up in settings)

Results go to stdout and to %LOCALAPPDATA%\\OpenJarvisLocal\\benchmarks\\brains.jsonl. Nothing leaves this PC: both
engines run on 127.0.0.1, and only numbers are recorded (never the model's answer text beyond its length).
"""
import argparse
import json
from pathlib import Path
import platform
import sys
import time

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

QUESTION = ("I have three days before an exam on operating systems: scheduling, memory, file systems and "
            "concurrency. Plan the three days hour by hour, and say which topic to revise first and why.")


def tool_schemas(count):
    """The first `count` tools in Jarvis's own priority order, as OpenAI function schemas."""
    from jarvis_core import runtime

    if count <= 0:
        return []
    tools = runtime.all_tools(lambda *args, **kwargs: None)
    rank = {}
    for index, name in enumerate(runtime.PRIORITY):
        rank.setdefault(name, index)
    tools = sorted(tools, key=lambda tool: rank.get(tool.name, 999))[:count]
    return [{"type": "function", "function": {"name": tool.name, "description": tool.description,
                                              "parameters": tool.schema()}} for tool in tools]


def endpoint(engine, model):
    """(base url, headers, model id) for an engine on this PC."""
    from jarvis_core import models, state

    if engine == "ollama":
        return models.ENDPOINT + "/v1", {}, model or models.MODELS[0]
    settings = state.load_settings()
    url = models.colibri_url(settings)
    if not url:
        raise SystemExit("Colibri isn't set up (colibri_url).")
    key = models.colibri_key()
    served = models.colibri_models(settings, key)
    chosen = model or settings.get("colibri_model") or (served[0] if served else "")
    return url + "/v1", ({"Authorization": f"Bearer {key}"} if key else {}), chosen


def measure(base, headers, model, tools, max_tokens, timeout, think=False):
    """One streamed request: seconds to the first token, decode tokens/s, token counts."""
    import httpx

    from jarvis_core import runtime

    body = {"model": model, "stream": True, "max_tokens": max_tokens, "temperature": 0,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "system", "content": runtime.SYSTEM_PROMPT}, {"role": "user", "content": QUESTION}]}
    if tools:
        body["tools"] = tools
    if not think:
        body["reasoning_effort"] = "none"  # both engines: no thinking (how Jarvis runs the local brain)
    started = time.perf_counter()
    first = None
    visible = None
    chunks = 0
    usage = {}
    text_length = 0
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
        with client.stream("POST", base + "/chat/completions", json=body, headers=headers) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if event.get("usage"):
                    usage = event["usage"]
                for choice in event.get("choices") or []:
                    delta = choice.get("delta") or {}
                    thought = (delta.get("reasoning") or "") + (delta.get("reasoning_content") or "")
                    said = (delta.get("content") or "") + (json.dumps(delta["tool_calls"]) if delta.get("tool_calls") else "")
                    if thought or said:
                        if first is None:
                            first = time.perf_counter()
                        chunks += 1
                    if said:
                        if visible is None:
                            visible = time.perf_counter()
                        text_length += len(said)
    ended = time.perf_counter()
    completion = usage.get("completion_tokens") or chunks
    decode_seconds = (ended - first) if first else None
    return {"first_token_s": round(first - started, 2) if first else None,
            "first_visible_s": round(visible - started, 2) if visible else None,
            "total_s": round(ended - started, 2),
            "decode_tok_s": round((completion - 1) / decode_seconds, 1) if decode_seconds and completion > 1 else None,
            "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": completion,
            "usage_reported": bool(usage), "answer_chars": text_length}


def hardware():
    info = {"os": platform.platform(), "cpu": platform.processor()}
    try:
        from jarvis_core import gpu

        info["gpu_free_mb"] = gpu.free_mb()
        info["gpu_loaded"] = gpu.loaded_models()
    except Exception:  # noqa: BLE001 - the numbers still count without it
        info["gpu_free_mb"] = None
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", choices=("ollama", "colibri"), required=True)
    parser.add_argument("--model", default="")
    parser.add_argument("--tools", default="0,6,18", help="tool schema counts to try, comma separated")
    parser.add_argument("--runs", type=int, default=2, help="runs per setting (the first warms the engine up)")
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--think", action="store_true", help="let the model think (default: off, as Jarvis runs it)")
    parser.add_argument("--note", default="", help="free text stored with the result (e.g. 'Ollama model unloaded')")
    args = parser.parse_args()

    from jarvis_core import state

    base, headers, model = endpoint(args.engine, args.model)
    out_dir = state.ROOT / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    for count in [int(part) for part in args.tools.split(",") if part.strip()]:
        tools = tool_schemas(count)
        for run in range(1, args.runs + 1):
            try:
                result = measure(base, headers, model, tools, args.max_tokens, args.timeout, args.think)
                error = ""
            except Exception as failure:  # noqa: BLE001 - record the failure as a result
                result, error = {}, f"{type(failure).__name__}: {str(failure)[:300]}"
            record = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "engine": args.engine, "model": model,
                      "tools": count, "run": run, "max_tokens": args.max_tokens, "think": args.think,
                      "note": args.note,
                      **result, "error": error}
            print(json.dumps(record), flush=True)
            with open(out_dir / "brains.jsonl", "a", encoding="utf-8") as handle:
                handle.write(json.dumps({**record, "hardware": hardware() if run == 1 else None}) + "\n")


if __name__ == "__main__":
    main()
