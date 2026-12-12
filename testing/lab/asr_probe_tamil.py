"""Probe: raw Tamil-model segments (text, avg_logprob, no_speech_prob, compression_ratio) for clips the app returned empty,
with the app's decode options and with the VAD filter off. Read-only. python asr_probe_tamil.py RESULT.json N"""
import json, os, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2])); sys.path.insert(0, str(Path(__file__).parent))
from asr_benchmark import DATA, load_wav
from jarvis_core import speech
res = json.load(open(sys.argv[1], encoding="utf-8")); n = int(sys.argv[2])
model = speech.tamil_recognizer()
print("tamil model:", type(model).__name__, flush=True)
folder = DATA / "ta_in" / "audio" / "test"
for c in [c for c in res["clips"] if not c["hyp"]][:n]:
    a = load_wav(folder / c["file"]); a = np.clip(a * (0.1 / max(float((a ** 2).mean() ** 0.5), 1e-6)), -1, 1)
    for label, opts in (("app opts", speech.OPTIONS),) if os.environ.get("ONLY_APP") else (("app opts", speech.OPTIONS), ("no VAD", dict(speech.OPTIONS, vad_filter=False))):
        segs = list(model.transcribe(a, language="ta", **opts)[0])
        print(c["file"], c["seconds"], label, "segments:", len(segs), "believable:", sum(1 for s in segs if speech._believable(s)), "ratios", [round(s.compression_ratio,2) for s in segs], "logp", [round(s.avg_logprob,2) for s in segs], "nsp", [round(s.no_speech_prob,2) for s in segs], flush=True)
        for s in segs[:(0 if os.environ.get("ONLY_APP") else 4)]:
            print("   ", round(s.avg_logprob, 2), round(s.no_speech_prob, 2), round(s.compression_ratio, 2), s.text[:60], flush=True)
