"""Tamil Whisper on the GPU versus the CPU: load time, transcribe time and error rate (local only, no server, no network).

Uses the same isolated data folder as scripts/tamil_stt_eval.py (junctions to the installed models, the owner's data
is never written) and Jarvis's own MMS Tamil voice for the phrases. Take %TEMP%\\jarvis-bench.lock around a run:
other benchmarks share this GPU.

    python scripts/tamil_device_bench.py [--out results.json] [--repeat 3]
"""
import argparse
import json
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tamil_stt_eval as ev  # noqa: E402


def free_mb():
    try:
        import pynvml

        pynvml.nvmlInit()
        return pynvml.nvmlDeviceGetMemoryInfo(pynvml.nvmlDeviceGetHandleByIndex(0)).free // (1024 * 1024)
    except Exception:  # noqa: BLE001
        return None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    temp = ev.make_environment(False)
    try:
        sys.path.insert(0, str(ev.REPO))
        import io

        import numpy
        from jarvis_core import speech
        from faster_whisper import WhisperModel

        assert str(speech.state.ROOT).startswith(str(temp))
        speech.recognizer()  # sets up the CUDA libraries
        clips = []
        for name, text in ev.TAMIL[:6]:
            with wave.open(io.BytesIO(speech.tamil_wav(text))) as source:
                voice = numpy.frombuffer(source.readframes(source.getnframes()), "<i2").astype("float32") / 32768
                rate = source.getframerate()
            clips.append((name, text, ev.to_rate(voice, rate, 16000)))
        result = {"free_mb_before": free_mb(), "devices": {}}
        for device in ("cuda", "cpu"):
            before = free_mb()
            began = time.monotonic()
            model = WhisperModel(str(speech.TAMIL_DIR), device=device,
                                 compute_type="int8_float16" if device == "cuda" else "int8", local_files_only=True,
                                 **({"cpu_threads": 12} if device == "cpu" else {}))
            load = time.monotonic() - began
            after = free_mb()
            rows = []
            for repeat in range(args.repeat):
                for name, text, samples in clips:
                    began = time.monotonic()
                    segments, _info = model.transcribe(samples, language="ta", beam_size=1, vad_filter=False)
                    heard = " ".join(s.text.strip() for s in segments)
                    rows.append({"clip": name, "run": repeat, "seconds": round(time.monotonic() - began, 3),
                                 "cer": ev.cer(text, heard), "audio_seconds": round(len(samples) / 16000, 2)})
            warm = [r["seconds"] for r in rows if r["run"] > 0] or [r["seconds"] for r in rows]
            result["devices"][device] = {
                "load_seconds": round(load, 2), "vram_mb_used_by_model": None if None in (before, after) else before - after,
                "first_transcribe_seconds": rows[0]["seconds"], "warm_median_seconds": round(sorted(warm)[len(warm) // 2], 3),
                "warm_max_seconds": max(warm), "mean_cer": round(sum(r["cer"] for r in rows) / len(rows), 3), "rows": rows}
            print(device, {k: v for k, v in result["devices"][device].items() if k != "rows"})
            del model
        if args.out:
            Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        ev.remove_environment(temp)


if __name__ == "__main__":
    main()
