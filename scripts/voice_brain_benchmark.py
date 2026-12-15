"""Compare Qwen3.5 2B, 4B and 9B as the Jarvis Live Voice Brain, on this PC, with real measurements only.

    python scripts/voice_brain_benchmark.py models   # speed, graphics memory, tool-call test, English/Tamil accuracy
    python scripts/voice_brain_benchmark.py live     # real Jarvis Live calls: speech end -> first reply audio (needs the server and LiveKit running)
    python scripts/voice_brain_benchmark.py report   # print the table from the saved results

Results go to %LOCALAPPDATA%\\OpenJarvisLocal\\benchmarks\\voice_brain.json (numbers and pass/fail only; answers are
reduced to whether they contained the expected words). The `live` part switches the everyday model setting for each run
and puts it back at the end. Nothing leaves this PC.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

DATA = Path(os.environ["LOCALAPPDATA"]) / "OpenJarvisLocal"
OUT = DATA / "benchmarks" / "voice_brain.json"
LIVEKIT_PYTHON = DATA / "livekit" / "venv" / "Scripts" / "python.exe"
MODELS = (("qwen3.5-2b", "qwen3.5:2b"), ("qwen3.5-4b", "qwen3.5:4b"), ("qwen3.5-9b", "qwen3.5:9b"))

ENGLISH = (
    ("What is the capital of France?", ("paris",)),
    ("What is twelve times eleven?", ("132", "hundred thirty-two", "hundred and thirty-two")),
    ("Which planet is closest to the Sun?", ("mercury",)),
    ("How many minutes are in two hours?", ("120", "hundred and twenty", "hundred twenty")),
    ("What colour do you get by mixing blue and yellow?", ("green",)),
    ("Who wrote the play Romeo and Juliet?", ("shakespeare",)),
    ("What is fifteen percent of eighty?", ("12", "twelve")),
    ("What is the opposite of hot?", ("cold",)),
)
TAMIL = (
    ("இந்தியாவின் தலைநகரம் எது?", ("தில்லி", "டெல்லி", "டில்லி", "delhi")),
    ("ஒரு வாரத்தில் எத்தனை நாட்கள்?", ("ஏழு", "7")),
    ("தமிழ்நாட்டின் தலைநகரம் எது?", ("சென்னை", "chennai")),
    ("ஐந்து கூட்டல் ஏழு எவ்வளவு?", ("12", "பன்னிரண்டு", "பன்னிரெண்டு")),
    ("சூரியன் எந்த திசையில் உதிக்கும்?", ("கிழக்கு",)),
    ("ஒரு மணி நேரத்தில் எத்தனை நிமிடங்கள்?", ("60", "அறுபது")),
    ("திருக்குறளை எழுதியவர் யார்?", ("திருவள்ளுவர்",)),
    ("தண்ணீரின் வேதிக்குறியீடு என்ன?", ("h2o", "h₂o", "எச்2ஓ", "h 2 o")),
)
LIVE_QUESTIONS = {
    "en": (("What is the capital of France?", ("paris",)), ("What is twelve times eleven?", ("132", "hundred")),
           ("Which planet is closest to the Sun?", ("mercury",))),
    "ta": (("இந்தியாவின் தலைநகரம் எது?", ("தில்லி", "டெல்லி", "டில்லி", "delhi")),
           ("ஒரு வாரத்தில் எத்தனை நாட்கள்?", ("ஏழு", "7")), ("தமிழ்நாட்டின் தலைநகரம் எது?", ("சென்னை", "chennai"))),
}


def load():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"models": {}}


def save(data):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def gpu_used_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True,
                         text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return int(out.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def spoken_system(language):
    from datetime import datetime as dt

    from jarvis_core import runtime, state

    system, _ = runtime.turn_prompts("hello", "", [], language, True, ollama=True, now=dt.now(state.IST), lean=True)
    return system


def ask(tag, system, question, think=False):
    import httpx

    from jarvis_core import models

    body = {"model": tag, "stream": False, "keep_alive": "10m", "think": think,
            "options": {"num_ctx": 4096, "temperature": 0.2, "num_predict": 200},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}]}
    start = time.perf_counter()
    reply = httpx.post(models.ENDPOINT + "/api/chat", json=body, timeout=180, trust_env=False)
    reply.raise_for_status()
    text = (reply.json().get("message") or {}).get("content") or ""
    return text, time.perf_counter() - start


def accuracy(tag, questions, language):
    system = spoken_system(language)
    passed, seconds = 0, []
    for question, accepted in questions:
        text, took = ask(tag, system, question)
        seconds.append(took)
        passed += any(word.lower() in text.lower() for word in accepted)
    return {"passed": passed, "total": len(questions), "mean_reply_s": round(sum(seconds) / len(seconds), 2)}


def models_part():
    from jarvis_core import model_bench

    data = load()
    for model_id, tag in MODELS:
        print("==", tag, flush=True)
        result = model_bench.benchmark(model_id)  # bench (first token, tokens/s, graphics memory) + tool test v2
        record = data["models"].setdefault(tag, {})
        record.update(
            at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            first_token_s=result["bench"]["first_token_s"], tokens_per_s=result["bench"]["tokens_per_s"],
            vram_gb=result["bench"]["vram_gb"], cold_load_s=result["bench"]["cold_load_s"],
            tool_test={"passes": result["tool_test"]["passes"], "total": result["tool_test"]["total"],
                       "by_category": result["tool_test"].get("by_category")},
            tools_verified=result["tools_verified"],
            english=accuracy(tag, ENGLISH, "en"), tamil=accuracy(tag, TAMIL, "ta"))
        print(json.dumps({k: record[k] for k in ("first_token_s", "tokens_per_s", "vram_gb", "tool_test", "english",
                                                 "tamil")}, ensure_ascii=False), flush=True)
        save(data)


def live_call(question, language):
    out = subprocess.run([str(LIVEKIT_PYTHON), str(PROJECT / "scripts" / "jarvis_live_call_test.py"), question, language],
                         capture_output=True, text=True, timeout=240, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return json.loads(out.stdout[out.stdout.index("{"):])
    except ValueError:
        return {"error": (out.stdout + out.stderr)[-300:]}


def live_part(runs):
    from jarvis_core import model_choice, state

    data = load()
    original = state.load_settings().get(model_choice.SETTING)
    try:
        for model_id, tag in MODELS:
            if tag not in ("qwen3.5:4b", "qwen3.5:9b"):
                continue  # only these two are selectable as the everyday model today
            state.save_settings({model_choice.SETTING: tag})
            record = data["models"].setdefault(tag, {})
            record["live"] = {}
            print("== live", tag, flush=True)
            live_call("Say hello.", "en")  # warm the model and the call path; not counted
            for language, questions in LIVE_QUESTIONS.items():
                times, heard_ok, errors = [], 0, 0
                for question, accepted in (questions * runs)[: max(runs, len(questions))]:
                    result = live_call(question, language)
                    latency = result.get("speech_end_to_first_reply_audio_s")
                    if latency is None:
                        errors += 1
                        continue
                    times.append(latency)
                    heard_ok += any(word.lower() in str(result.get("reply_heard_back", "")).lower() for word in accepted)
                times.sort()
                record["live"][language] = {
                    "runs": len(times), "failed": errors,
                    "median_s": times[len(times) // 2] if times else None, "best_s": times[0] if times else None,
                    "worst_s": times[-1] if times else None, "reply_heard_as_expected": heard_ok,
                    "gpu_used_mb_with_voices": gpu_used_mb()}
                print(language, json.dumps(record["live"][language]), flush=True)
            save(data)
    finally:
        state.save_settings({model_choice.SETTING: original})


def report():
    data = load()
    rows = ["| Model | First token | Tokens/s | Graphics memory | Tool test | English | Tamil | Live en median | Live ta median |",
            "|---|---|---|---|---|---|---|---|---|"]
    for _, tag in MODELS:
        m = data["models"].get(tag)
        if not m:
            continue
        live = m.get("live") or {}
        cell = lambda lang: (f"{live[lang]['median_s']} s ({live[lang]['runs']} runs)" if lang in live and live[lang]["median_s"] else "n/a")  # noqa: E731
        tools = m["tool_test"]
        rows.append(f"| {tag} | {m['first_token_s']} s | {m['tokens_per_s']} | {m['vram_gb']} GB | {tools['passes']}/{tools['total']} | "
                    f"{m['english']['passed']}/{m['english']['total']} | {m['tamil']['passed']}/{m['tamil']['total']} | "
                    f"{cell('en')} | {cell('ta')} |")
    print("\n".join(rows))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "report"
    if command == "models":
        models_part()
    elif command == "live":
        live_part(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    else:
        report()
