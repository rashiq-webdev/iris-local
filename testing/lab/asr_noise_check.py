"""False-accept check for the Tamil repetition limit: feed non-speech audio (synthetic noise, hum, clicks, silence) through
jarvis_core.speech.transcribe and list any text it returns. Synthetic signals only: no recordings. Evidence: synthetic audio,
direct injection. python asr_noise_check.py OUT.json"""
import json, sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from jarvis_core import speech

rng = np.random.default_rng(7)
SR = 16000

def level(x, rms):
    return np.clip(x * (rms / max(float((x ** 2).mean() ** 0.5), 1e-9)), -1, 1).astype(np.float32)

def pink(n):
    f = np.fft.rfft(rng.standard_normal(n)); f /= np.sqrt(np.maximum(np.arange(len(f)), 1)); return np.fft.irfft(f, n)

cases = {}
for sec in (10, 20):
    n = sec * SR
    for rms in (0.03, 0.1):
        cases[f"white_{sec}s_rms{rms}"] = level(rng.standard_normal(n), rms)
        cases[f"pink_{sec}s_rms{rms}"] = level(pink(n), rms)
    t = np.arange(n) / SR
    cases[f"hum50_{sec}s"] = level(np.sin(2 * np.pi * 50 * t) + 0.3 * np.sin(2 * np.pi * 150 * t), 0.1)
    clicks = np.zeros(n); clicks[::SR // 2] = 1.0
    cases[f"clicks_{sec}s"] = level(clicks + 0.01 * rng.standard_normal(n), 0.1)
cases["silence_10s"] = np.zeros(10 * SR, dtype=np.float32)
out = []
for name, audio in cases.items():
    for page in ("auto", "ta"):
        t0 = time.perf_counter(); text, lang = speech.transcribe(audio, page)
        out.append({"case": name, "page": page, "text": text, "lang": lang, "s": round(time.perf_counter() - t0, 1)})
        print(name, page, repr(text[:60]), lang, flush=True)
json.dump({"limit": speech.COMPRESSION_MAX, "results": out}, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("accepted:", sum(1 for r in out if r["text"]), "of", len(out))
