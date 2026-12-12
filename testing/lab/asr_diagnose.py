"""Diagnose why Tamil FLEURS clips came back empty: re-run jarvis_core.speech.transcribe on the empty clips of a
benchmark result and record each candidate (model, text, score, rejection reason). Evidence: human-recorded corpus,
direct injection. Read-only: changes nothing in the app.   python testing/lab/asr_diagnose.py RESULT.json OUT.json"""
import json, os, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2])); sys.path.insert(0, str(Path(__file__).parent))
from asr_benchmark import DATA, load_wav
from jarvis_core import speech

res = json.load(open(sys.argv[1], encoding="utf-8"))
norm_rms = float(os.environ.get("NORM_RMS", "0.1"))
folder = DATA / "ta_in" / "audio" / "test"
out = []
for c in res["clips"]:
    if c["hyp"]:
        continue
    a = load_wav(folder / c["file"])
    a = np.clip(a * (norm_rms / max(float((a ** 2).mean() ** 0.5), 1e-6)), -1, 1)
    text, lang = speech.transcribe(a, "auto")
    t = speech.LAST_TURN
    out.append({"file": c["file"], "seconds": c["seconds"], "ref": c["ref"], "final": text, "bar": t["bar"],
                "candidates": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in cand.items()} for cand in t["candidates"]]})
    print(c["file"], c["seconds"], [(x["model"], x["problem"], x["score"], x["text"][:40]) for x in t["candidates"]], flush=True)
json.dump(out, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
