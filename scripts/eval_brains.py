"""Score one local brain on tool choice and short reasoning questions.

    python scripts/eval_brains.py --dry-run
    python scripts/eval_brains.py --model qwen3.5:9b
    python scripts/eval_brains.py --model <installed-moe-tag>
    python scripts/eval_brains.py --engine colibri

Run each model separately when the GPU is free. Keep the same token cap and GPU
conditions, and repeat both runs for a warm comparison. First-token latency can
include a cold model load. Reports are written under OpenJarvisLocal/benchmarks.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

TOOL_CASES = (
    ("Check my GPU temperature", "gpu_metrics", {}),
    ("How much disk space is free?", "disk_space", {}),
    ("Lock the computer", "lock_computer", {}),
    ("Turn the volume down three steps", "media_key", {"key": "volume_down", "times": 3}),
    ("Open Calculator", "open_app", {"name": "calculator"}),
    ("Open https://example.com", "open_website", {"url": "https://example.com"}),
)
REASONING_CASES = (
    ("A $60 item is discounted by 25%, then taxed at 10%. Give the final price in cents.", "4950"),
    ("A train leaves at 22:45 and takes 2 hours 35 minutes. Give its arrival time as HH:MM.", "01:20"),
    ("Four identical taps fill a tank in 12 minutes. Give the minutes needed by six taps.", "8"),
    ("There are 23 people. Each table seats 4. Give the minimum number of tables.", "6"),
    ("Ana is older than Bo. Cy is younger than Bo. Give the name of the oldest person.", "Ana"),
    ("Every dax is a mip. No mip is a bev. Can a dax be a bev? Give yes or no.", "no"),
    ("A box has red, blue, and green socks. How many must you draw to guarantee a matching pair?", "4"),
    ("What is the smallest positive integer divisible by both 6 and 14?", "42"),
    ("All but 7 of 19 birds fly away. How many birds remain?", "7"),
    ("A bag contains 3 red and 2 blue balls. Give the probability of drawing blue as a reduced fraction.", "2/5"),
)


def score_tool(calls, expected_name, expected_args):
    if len(calls) != 1 or calls[0].get("name") != expected_name:
        return False
    try:
        actual = json.loads(calls[0].get("arguments", ""))
    except (TypeError, ValueError):
        return False
    if not isinstance(actual, dict) or actual.keys() != expected_args.keys():
        return False
    return all(type(actual[key]) is type(value) and (
        actual[key].casefold() == value if expected_name == "open_app" and key == "name"
        else actual[key] == value
    ) for key, value in expected_args.items())


def score_answer(text, calls, expected):
    normalized = text.strip().removesuffix(".").casefold()
    return not calls and normalized == expected.casefold()


def build_cases(runtime):
    catalog = runtime.all_tools(None)
    cases = []
    for prompt, name, arguments in TOOL_CASES:
        groups, _ = runtime.select_groups_info(prompt, "assistant")
        tools = runtime.pick_tools(catalog, groups)
        by_name = {tool.name: tool for tool in tools}
        if name not in by_name:
            raise ValueError(f"Expected tool {name} is not offered for {prompt!r}")
        schema = by_name[name].schema()
        types = {"string": str, "integer": int}
        if set(schema.get("required", ())) - arguments.keys():
            raise ValueError(f"Missing required fixture arguments for {name}")
        for key, value in arguments.items():
            prop = schema.get("properties", {}).get(key, {})
            if type(value) is not types.get(prop.get("type")) or value not in prop.get("enum", [value]):
                raise ValueError(f"Invalid fixture argument {key} for {name}")
        offered = [{"type": "function", "function": {"name": tool.name, "description": tool.description,
                    "parameters": tool.schema()}} for tool in tools]
        cases.append((prompt, offered, name, arguments))
    for prompt, answer in REASONING_CASES:
        cases.append((prompt, [], answer, None))
    if len(REASONING_CASES) != 10 or len({case[0] for case in cases}) != len(cases):
        raise ValueError("Expected ten reasoning cases and unique prompts")
    return cases


def endpoint(client, args, models, state):
    if args.engine == "ollama":
        model = args.model or models.MODELS[0]
        response = client.get(models.ENDPOINT + "/api/tags")
        response.raise_for_status()
        if not any(
            item.get("name") == model and item.get("size", 0) > 0
            and not item.get("remote_model") and not item.get("remote_host")
            for item in response.json()["models"]
        ):
            raise RuntimeError(f"Install the local Ollama tag {model!r} before running the evaluation.")
        return models.ENDPOINT + "/v1", {}, model
    settings = state.load_settings()
    base = models.colibri_url(settings)
    model = args.model or settings.get("colibri_model")
    if not base or not model:
        raise RuntimeError("Colibri needs a configured local address and a model.")
    key = models.colibri_key()
    return base + "/v1", {"Authorization": f"Bearer {key}"} if key else {}, model


def measure(client, base, headers, model, system, prompt, tools, max_tokens):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    body = {"model": model, "messages": messages, "stream": True, "temperature": 0,
            "max_tokens": max_tokens, "reasoning_effort": "none", "stream_options": {"include_usage": True}}
    if tools:
        body["tools"] = tools
    else:
        messages[-1]["content"] += " Reply with only the final answer."
    started = time.perf_counter()
    first = None
    text, calls = [], {}
    completion = None
    finish = None
    with client.stream("POST", base + "/chat/completions", headers=headers, json=body) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            event = json.loads(data)
            if event.get("error"):
                raise RuntimeError("Server reported a streaming error")
            usage = event.get("usage") or {}
            if "completion_tokens" in usage:
                completion = usage["completion_tokens"]
            for choice in event.get("choices", []):
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta") or {}
                piece = delta.get("content") or ""
                updates = delta.get("tool_calls") or []
                if first is None and (piece or updates or delta.get("reasoning") or delta.get("reasoning_content")):
                    first = time.perf_counter()
                text.append(piece)
                for update in updates:
                    call = calls.setdefault(update["index"], {"name": "", "arguments": ""})
                    function = update.get("function") or {}
                    for field in call:
                        call[field] += function.get(field) or ""
    ended = time.perf_counter()
    if finish is None:
        raise RuntimeError("Stream ended without a finish reason")
    decode = (completion - 1) / (ended - first) if completion and completion > 1 and first and ended > first else None
    return "".join(text), list(calls.values()), {
        "first_token_s": None if first is None else first - started, "total_s": ended - started,
        "completion_tokens": completion, "decode_tokens_s": decode, "finish_reason": finish,
    }


def evaluate(client, base, headers, model, system, cases, max_tokens):
    results = []
    for prompt, tools, expected, arguments in cases:
        row = {"prompt": prompt, "kind": "tool" if tools else "reasoning", "passed": False}
        row.update(expected=expected, expected_arguments=arguments)
        try:
            text, calls, timing = measure(client, base, headers, model, system, prompt, tools, max_tokens)
            row.update(timing, answer=text, calls=calls)
            if timing["finish_reason"] not in ("length", "content_filter"):
                row["passed"] = score_tool(calls, expected, arguments) if tools else score_answer(text, calls, expected)
        except (ValueError, TypeError, KeyError, RuntimeError) as error:
            row["error"] = type(error).__name__
        results.append(row)
    return results


def write_report(root, args, model, results):
    directory = root / "benchmarks"
    directory.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="eval-brains-", dir=directory))
    summary = {}
    for kind in ("tool", "reasoning"):
        rows = [row for row in results if row["kind"] == kind]
        summary[kind] = {"correct": sum(row["passed"] for row in rows), "total": len(rows)}
    report = {"engine": args.engine, "model": model, "max_tokens": args.max_tokens,
              "summary": summary, "cases": results}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [f"# Brain evaluation for {model}", "", f"Engine `{args.engine}` · Token cap {args.max_tokens}", ""]
    for kind, counts in summary.items():
        lines.append(f"- {kind.capitalize()} accuracy {counts['correct']}/{counts['total']}")
    lines.extend(["", "Missing timings or token counts appear as `—`.", "",
                  "| Case | Result | First token (s) | Total (s) | Decode tokens/s |",
                  "| --- | --- | ---: | ---: | ---: |"])
    for row in results:
        status = row.get("error") or ("Pass" if row["passed"] else "Fail")
        timings = [row.get(key) for key in ("first_token_s", "total_s", "decode_tokens_s")]
        cells = " | ".join("—" if value is None else f"{value:.2f}" for value in timings)
        lines.append(f"| {row['prompt']} | {status} | {cells} |")
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", choices=("ollama", "colibri"), default="ollama")
    parser.add_argument("--model", help="Installed Ollama tag or served Colibri model ID")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--timeout", type=float, default=600, help="Stream inactivity timeout in seconds")
    args = parser.parse_args(argv)
    if args.max_tokens <= 0 or not 0 < args.timeout < float("inf"):
        parser.error("token cap and timeout must be positive and finite")
    from jarvis_core import runtime

    cases = build_cases(runtime)
    if args.dry_run:
        print(f"Validated {len(TOOL_CASES)} tool cases and {len(REASONING_CASES)} reasoning cases.")
        return 0
    import httpx
    from jarvis_core import models, state

    try:
        with httpx.Client(timeout=httpx.Timeout(args.timeout, connect=5), trust_env=False) as client:
            base, headers, model = endpoint(client, args, models, state)
            results = evaluate(client, base, headers, model, runtime.SYSTEM_PROMPT, cases, args.max_tokens)
    except (httpx.HTTPError, RuntimeError) as error:
        parser.exit(1, f"Evaluation could not complete ({type(error).__name__}).\n")
    output = write_report(state.ROOT, args, model, results)
    print(f"Reports written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
