"""Measure three Fast-brain turns twice. Use --legacy-prefix to compare the previous clock placement."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from time import perf_counter_ns

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis_core import models, runtime, state
from jarvis_core.model_choice import everyday_model
from ollama_runtime import request_keep_alive

QUESTIONS = (
    "Remember the word maple for this conversation. Reply with just OK.",
    "What word did I give you? Reply with just the word.",
    "Spell that word backwards. Reply with just the result.",
)


def measure(client, payload):
    parts = []
    ttft_ms = None
    start = perf_counter_ns()
    with client.stream("POST", "/api/chat", json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.strip():
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                raise RuntimeError(chunk["error"])
            piece = (chunk.get("message") or {}).get("content")
            if piece:
                if ttft_ms is None:
                    ttft_ms = (perf_counter_ns() - start) / 1_000_000
                parts.append(piece)
            if chunk.get("done"):
                return "".join(parts), chunk, ttft_ms
    raise RuntimeError("Ollama closed the stream before returning final metrics.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-prefix", action="store_true",
                        help="place the advancing clock in the system message")
    args = parser.parse_args()
    settings = state.load_settings()
    if models.local_provider(settings) != "ollama":
        raise RuntimeError("The selected Fast brain uses a different provider.")
    model = everyday_model(settings)
    profile = models.PROFILES[settings["performance_profile"]]
    clock = datetime.now(state.IST)
    requests = []
    history = []
    with httpx.Client(base_url=models.ENDPOINT, trust_env=False,
                      timeout=httpx.Timeout(300, connect=3)) as client:
        tags = client.get("/api/tags")
        tags.raise_for_status()
        if not any(item.get("name") == model and item.get("size", 0) > 0
                   and not item.get("remote_model") and not item.get("remote_host")
                   for item in tags.json()["models"]):
            raise RuntimeError(f"The selected local model is unavailable: {model}")
        resident = client.get("/api/ps")
        resident.raise_for_status()
        if not any(item.get("name") == model for item in resident.json()["models"]):
            raise RuntimeError(f"Use the Fast brain once to warm {model}, then rerun the benchmark.")
        print(f"model={model} legacy_prefix={args.legacy_prefix}")
        print("pass turn prompt_eval_count prompt_eval_duration_ns first_text_token_ms")
        for run in (1, 2):
            for index, question in enumerate(QUESTIONS):
                if state.paused():
                    raise RuntimeError("Jarvis is paused.")
                if run == 1:
                    system, user = runtime.turn_prompts(
                        question, "\n".join(history), (), "en", False, ollama=not args.legacy_prefix,
                        now=clock + timedelta(minutes=index))
                    requests.append({
                        "model": model, "think": False, "stream": True, "keep_alive": request_keep_alive(),
                        "options": {"temperature": 0, "num_ctx": profile["num_ctx"], "num_predict": 32},
                        "messages": [{"role": "system", "content": system},
                                     {"role": "user", "content": user}],
                    })
                answer, final, ttft = measure(client, requests[index])
                if run == 1:
                    history.extend((f"User: {question}", f"Jarvis: {answer}"))
                latency = "n/a" if ttft is None else f"{ttft:.2f}"
                print(f"{run} {index + 1} {final.get('prompt_eval_count', 'n/a')} "
                      f"{final.get('prompt_eval_duration', 'n/a')} {latency}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
