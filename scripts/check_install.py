"""Check Jarvis from the installed server folder using the installed venv."""

import argparse
import importlib
import io
import os
from pathlib import Path
import sys
import wave


def report(label, check, *args, **kwargs):
    try:
        result = check(*args, **kwargs)
    except (Exception, SystemExit) as error:
        reason = " ".join(str(error).split())
        print(f"FAIL {label} ({type(error).__name__}: {reason})", flush=True)
        raise SystemExit(1) from None
    print(f"OK   {label}", flush=True)
    return result


def installed_modules(server):
    yield from (path.stem for path in sorted(server.glob("*.py")))
    for package in ("jarvis_core", "jarvis_server"):
        yield package
        for path in sorted((server / package).glob("*.py")):
            if path.stem != "__init__":
                yield f"{package}.{path.stem}"


def open_session(client, token_path):
    response = client.post("/api/v1/session", json={"token": token_path.read_text(encoding="utf-8").strip()})
    if response.status_code != 200:
        raise RuntimeError(f"expected HTTP 200, got {response.status_code}")
    session = response.json().get("session")
    if not isinstance(session, str) or not session:
        raise RuntimeError("response did not contain a session token")
    return session


def check_endpoint(client, path, session):
    response = client.get(path, headers={"Authorization": f"Bearer {session}"})
    if response.status_code != 200:
        raise RuntimeError(f"expected HTTP 200, got {response.status_code}")


def synthesize(speech):
    audio = speech.english_wav("Jarvis is ready on this computer.")
    with wave.open(io.BytesIO(audio), "rb") as wav:
        if wav.getsampwidth() != 2 or not wav.getnframes():
            raise RuntimeError("expected a nonempty 16-bit PCM WAV")
    return audio


def transcribe(audio, model_dir):
    import audioop

    from faster_whisper import WhisperModel
    import numpy as np

    with wave.open(io.BytesIO(audio), "rb") as wav:
        channels = wav.getnchannels()
        pcm = wav.readframes(wav.getnframes())
        if channels == 2:
            pcm = audioop.tomono(pcm, 2, 0.5, 0.5)
        elif channels != 1:
            raise RuntimeError(f"expected mono or stereo WAV, got {channels} channels")
        pcm, _ = audioop.ratecv(pcm, 2, 1, wav.getframerate(), 16000, None)
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if not model_dir.is_dir():
        raise FileNotFoundError(f"Whisper model directory is missing: {model_dir}")
    model = WhisperModel(str(model_dir), device="cpu", compute_type="int8", local_files_only=True)
    segments, _ = model.transcribe(samples, language="en")
    transcript = " ".join(" ".join(segment.text for segment in segments).split())
    if "jarvis is ready" not in transcript.casefold():
        raise RuntimeError(f"expected 'Jarvis is ready' in transcript, got {transcript!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speech", action="store_true", help="check synthesis, transcription and voiceprint")
    args = parser.parse_args()

    server = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(server))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    for name in installed_modules(server):
        report(f"import {name}", importlib.import_module, name)

    import voice_call_server as jarvis
    from starlette.testclient import TestClient

    report("settings", jarvis.settings)
    report("local token", jarvis.ensure_local_token)
    app = report("build app", jarvis.build_app)
    client = report("create loopback test client", TestClient, app, client=("127.0.0.1", 50000))
    with client:
        session = report("POST /api/v1/session", open_session, client, jarvis.LOCAL_TOKEN)
        for path in ("/api/v1/health", "/api/v1/status", "/api/v1/models/install"):
            report(f"GET {path}", check_endpoint, client, path, session)

    if args.speech:
        from jarvis_core import speech, voiceprint

        audio = report("English speech synthesis", synthesize, speech)
        report("Whisper transcription", transcribe, audio, speech.BASE_DIR)
        report("load voiceprint extractor", voiceprint._extractor)


if __name__ == "__main__":
    main()
