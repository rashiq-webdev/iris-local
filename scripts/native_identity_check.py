"""Does the native worker pass the output-identity check on THIS PC, through the real supervised path?

    <venv python> scripts/native_identity_check.py [monitor] [rust|python] [identify|plain]

Runs VideoSession(identify=True) with video_engine=rust in a temporary data folder (the owner's settings are not read or
written) and prints, per frame, the header fields only: backend, whether it fell back to Python, capture kind, the
capture target and the encoder. No pixels are printed or saved. Exit 0 only if the requested engine delivered frames without
falling back (and, with `identify`, with a verified capture target).
"""
import json
import os
import sys
import tempfile
from pathlib import Path

TEMP = tempfile.mkdtemp(prefix="jarvis-identity-")
os.makedirs(os.path.join(TEMP, "OpenJarvisLocal"), exist_ok=True)
os.environ["LOCALAPPDATA"] = TEMP
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import state, video_stream  # noqa: E402

monitor = int(sys.argv[1]) if len(sys.argv) > 1 else 0
engine = sys.argv[2] if len(sys.argv) > 2 else "rust"
identify = (sys.argv[3] if len(sys.argv) > 3 else "identify") == "identify"
state.save_settings({"video_engine": engine})
session = video_stream.VideoSession(monitor, "balanced", identify=identify)
result = {"engine": engine, "identify": identify, "backend_requested": session.backend, "frames": []}
try:
    for index in range(6):
        header, payload = session.next(key=index == 0)
        result["frames"].append({k: header.get(k) for k in ("type", "key", "capture", "capture_target", "encoder", "w", "h", "codec")}
                                | {"bytes": len(payload or b"")})
    result["backend_after"] = session.backend
    result["fell_back"] = bool(getattr(session, "_fell_back", False))
finally:
    session.close()
log = Path(TEMP, "OpenJarvisLocal", "video-worker.log")
result["worker_log_tail"] = log.read_text(errors="replace")[-600:] if log.exists() else ""
frames = [f for f in result["frames"] if f["type"] == "frame"]
result["got_capture_target"] = any(f.get("capture_target") for f in frames)
result["verdict"] = ("PASS" if frames and result["backend_after"] == engine and not result["fell_back"]
                     and (result["got_capture_target"] or not identify) else "FAIL")
print(json.dumps(result, indent=1))
sys.exit(0 if result["verdict"] == "PASS" else 1)
