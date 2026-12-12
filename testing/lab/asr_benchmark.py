"""Benchmark IRIS's own speech recognition (jarvis_core.speech.transcribe) on human-recorded FLEURS test clips.

    python testing/lab/asr_benchmark.py --lang ta --n 100 --out result_ta.json

Data: google/fleurs test split (CC-BY-4.0), human-read sentences with reference transcripts, downloaded to
%LOCALAPPDATA%/OpenJarvisLocal/lab-data/fleurs (never committed). This is DIRECT AUDIO INJECTION into the recognizer: no
microphone, room or loudspeaker is involved, and these are not IRIS user recordings. Deterministic sample: unique sentences,
ordered by SHA-1 of the file name. Pure standard library (no jiwer/soundfile) so it runs in the project venv unchanged.
"""
import argparse, csv, hashlib, json, os, statistics, subprocess, sys, threading, time, unicodedata, wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DATA = Path(os.environ["LOCALAPPDATA"]) / "OpenJarvisLocal" / "lab-data" / "fleurs" / "data"


def norm(text):
    text = unicodedata.normalize("NFC", text.casefold())
    text = "".join(c for c in text if not unicodedata.category(c).startswith("P"))
    return " ".join(text.split())


def edit_distance(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def load_wav(path):
    """RIFF/WAVE reader for 16 kHz mono PCM16 or float32 (FLEURS ships float32, which the wave module rejects)."""
    import struct
    raw = Path(path).read_bytes()
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(raw):
        tag, size = raw[pos:pos + 4], struct.unpack("<I", raw[pos + 4:pos + 8])[0]
        body = raw[pos + 8:pos + 8 + size]
        if tag == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif tag == b"data":
            data = body
        pos += 8 + size + (size & 1)
    code, channels, rate, _, _, bits = fmt
    assert rate == 16000 and channels == 1, f"expected 16 kHz mono, got {rate} Hz x{channels}"
    if code == 3 and bits == 32:
        return np.frombuffer(data, dtype="<f4").astype(np.float32)
    if code == 1 and bits == 16:
        return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    raise AssertionError(f"unsupported WAV format {code}/{bits}")


def vram_poll(stop, peak):
    while not stop.is_set():
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            peak[0] = max(peak[0], int(out.strip().splitlines()[0]))
        except Exception:
            pass
        stop.wait(1.0)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--lang", choices=["ta", "en"], required=True)
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--page", default="auto", help="the call page's language choice passed to transcribe()")
    p.add_argument("--normalize-rms", type=float, default=0.0, help="scale each clip to this RMS first (separates the model from IRIS's quiet-audio gate)")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    folder = DATA / ("ta_in" if a.lang == "ta" else "en_us")
    rows, seen = [], set()
    for r in csv.reader(open(folder / "test.tsv", encoding="utf-8"), delimiter="\t"):
        ref = r[3] if len(r) > 3 else r[2]  # raw transcription column is index 2, normalised is 3
        raw = r[2]
        if raw in seen:
            continue
        seen.add(raw)
        rows.append((hashlib.sha1(r[1].encode()).hexdigest(), r[1], raw))
    rows.sort()
    rows = rows[: a.n]
    from jarvis_core import speech
    base_vram = [0]; peak = [0]; stop = threading.Event()
    threading.Thread(target=vram_poll, args=(stop, peak), daemon=True).start()
    speech.transcribe(load_wav(folder / "audio" / "test" / rows[0][1]), a.page)  # warm-up, not scored
    results, lat = [], []
    w_err = w_len = c_err = c_len = lang_ok = 0
    for _, name, raw in rows:
        audio = load_wav(folder / "audio" / "test" / name)
        if a.normalize_rms:
            audio = np.clip(audio * (a.normalize_rms / max(float((audio ** 2).mean() ** 0.5), 1e-6)), -1.0, 1.0)
        t0 = time.perf_counter()
        text, lang = speech.transcribe(audio, a.page)
        dt = time.perf_counter() - t0
        ref_n, hyp_n = norm(raw), norm(text)
        we = edit_distance(ref_n.split(), hyp_n.split()); ce = edit_distance(list(ref_n.replace(" ", "")), list(hyp_n.replace(" ", "")))
        w_err += we; w_len += len(ref_n.split()); c_err += ce; c_len += len(ref_n.replace(" ", ""))
        lang_ok += lang == a.lang
        lat.append(dt)
        results.append({"file": name, "ref": ref_n, "hyp": hyp_n, "lang": lang, "seconds": round(len(audio) / 16000, 2), "latency_s": round(dt, 3)})
    stop.set()
    dur = sum(r["seconds"] for r in results)
    summary = {"language": a.lang, "clips": len(results), "audio_seconds": round(dur, 1), "WER": round(w_err / w_len, 4),
               "CER": round(c_err / c_len, 4), "language_detection_accuracy": round(lang_ok / len(results), 4),
               "latency_p50_s": round(statistics.median(lat), 3), "latency_p95_s": round(sorted(lat)[int(0.95 * (len(lat) - 1))], 3),
               "real_time_factor": round(sum(lat) / dur, 3), "gpu_memory_used_peak_mib": peak[0],
               "engine": "jarvis_core.speech.transcribe (Whisper large-v3-turbo + Tamil Whisper medium)", "evidence": "human-recorded corpus, direct audio injection",
               "dataset": "google/fleurs test, CC-BY-4.0", "normalize_rms": a.normalize_rms,
               "empty_results": sum(1 for r in results if not r["hyp"]), "median_input_rms": round(statistics.median(float((load_wav(folder / "audio" / "test" / r["file"]) ** 2).mean() ** 0.5) for r in results[:25]), 4), "git": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()}
    json.dump({"summary": summary, "clips": results}, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
