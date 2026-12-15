"""Offline Tamil speech-recognition evaluation for Jarvis (no server, no network, no stored audio).

It makes Tamil and English test phrases with Jarvis's own voices (Meta MMS Tamil, Kokoro English), degrades them the
ways a real call would (several resampling paths, speed, noise at a stated SNR) and runs them through the SAME
function the /live/stt route uses (jarvis_server.live_voice._recognize). Per utterance it reports the recognised text,
whether it was empty, a character error rate, the language, timing and why (voice gate, general model, Tamil model).

The owner's data folder is never written: LOCALAPPDATA is pointed at a temp folder that holds directory junctions to
the already-installed model folders (read only use). No voiceprint or settings are copied unless --voiceprint is given
(then only a copy of voiceprint.json goes into the temp folder, for reproducing a voice-lock rejection).

    python scripts/tamil_stt_eval.py [--out results.json] [--variants native,harness,clean,slow,fast,noisy]
    python scripts/tamil_stt_eval.py --wav my_real_speech.wav --expected "இப்போது நேரம் என்ன"   # real voice
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REAL_ROOT = Path(os.environ["LOCALAPPDATA"]) / "OpenJarvisLocal"
LINKED = ("speech-model", "speech-model-turbo", "speech-model-tamil", "tts", "speaker-model")

TAMIL = [
    ("time", "இப்போது நேரம் என்ன?"),
    ("day", "இன்று என்ன கிழமை?"),
    ("volume_up", "ஒலியை கூட்டு."),
    ("volume_down", "ஒலியை குறை."),
    ("open_chrome", "குரோம் ஆப்பை திற."),
    ("weather", "இன்று வானிலை எப்படி இருக்கிறது?"),
    ("capital", "இந்தியாவின் தலைநகரம் எது?"),
    ("joke", "ஒரு சிறிய நகைச்சுவை சொல்லுங்கள்."),
    ("battery", "என் கணினியில் பேட்டரி எவ்வளவு இருக்கிறது?"),
    ("reminder", "நாளை காலை ஏழு மணிக்கு நினைவூட்டு."),
]
ENGLISH = [
    ("en_time", "What time is it?"),
    ("en_volume", "Turn the volume down."),
    ("en_weather", "How is the weather today?"),
    ("en_capital", "What is the capital of India?"),
]


def make_environment(with_voiceprint):
    """Temp LOCALAPPDATA with junctions to the installed models. Returns the temp folder."""
    temp = Path(tempfile.mkdtemp(prefix="tamil-stt-eval-"))
    root = temp / "OpenJarvisLocal"
    root.mkdir()
    for name in LINKED:
        if (REAL_ROOT / name).exists():
            subprocess.run(["cmd", "/c", "mklink", "/J", str(root / name), str(REAL_ROOT / name)], check=True,
                           capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if with_voiceprint and (REAL_ROOT / "voiceprint.json").is_file():
        shutil.copy(REAL_ROOT / "voiceprint.json", root / "voiceprint.json")
        (root / "settings.json").write_text(json.dumps({"voice_lock": True}), encoding="utf-8")
    os.environ["LOCALAPPDATA"] = str(temp)
    return temp


def remove_environment(temp):
    root = temp / "OpenJarvisLocal"
    for name in LINKED:  # a junction is removed with rmdir; rmtree must never see it (it would follow the link)
        link = root / name
        if link.exists():
            os.rmdir(link)
    shutil.rmtree(temp, ignore_errors=True)


# ------------------------------------------------------------------ audio paths and degradations ------------------

def to_rate(samples, source, target, how="poly"):
    import numpy
    from scipy.signal import resample_poly

    if source == target:
        return samples.astype("float32")
    if how == "linear":  # what speech._resample does (fine for going up, aliases going down)
        positions = numpy.arange(0, len(samples), source / target)
        return numpy.interp(positions, numpy.arange(len(samples)), samples).astype("float32")
    from math import gcd

    divisor = gcd(source, target)
    return resample_poly(samples, target // divisor, source // divisor).astype("float32")


def harness_path(samples16):
    """The old scripts/jarvis_live_call_test.py chain: 16 kHz voice -> 24 kHz (server, linear) -> 48 kHz by sample
    repetition (harness) -> 16 kHz by taking every 3rd sample (harness decimation, no filter)."""
    import numpy

    pcm24 = numpy.rint(to_rate(samples16, 16000, 24000, "linear") * 32767)
    pcm48 = numpy.repeat(pcm24, 2)
    return (pcm48[::3] / 32767).astype("float32")


def add_noise(samples, snr_db, seed=7):
    import numpy

    rng = numpy.random.default_rng(seed)
    power = float(numpy.mean(samples ** 2))
    noise = rng.standard_normal(len(samples)).astype("float32") * (power / 10 ** (snr_db / 10)) ** 0.5
    return (samples + noise).astype("float32")


def change_speed(samples, factor):
    """Speed by resampling (pitch moves with speed, like a faster or slower speaker): factor 1.1 = 10% faster."""
    from scipy.signal import resample_poly

    return resample_poly(samples, 100, int(round(100 * factor))).astype("float32")


def variants_of(samples16, wanted):
    """samples16: the voice already at 16 kHz mono float32. Yields (name, 16 kHz float32)."""
    table = {
        "native": lambda s: s,
        "harness": harness_path,
        "clean": lambda s: to_rate(to_rate(s, 16000, 48000), 48000, 16000),
        "slow": lambda s: change_speed(s, 0.9),
        "fast": lambda s: change_speed(s, 1.1),
        "noisy": lambda s: add_noise(s, 20),
    }
    for name in wanted:
        yield name, table[name](samples16)


# ------------------------------------------------------------------ scoring ---------------------------------------

def normalise(text):
    import re

    return re.sub(r"[^\w]", "", text.lower().replace("_", ""))


def edit_distance(a, b):
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            row.append(min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (ca != cb)))
        previous = row
    return previous[-1]


def cer(expected, heard):
    expected, heard = normalise(expected), normalise(heard)
    return round(edit_distance(expected, heard) / max(1, len(expected)), 3)


def stats(samples):
    import numpy

    return {"seconds": round(len(samples) / 16000, 2), "rms": round(float(numpy.sqrt(numpy.mean(samples ** 2))), 4),
            "peak": round(float(numpy.abs(samples).max()), 3)}


# ------------------------------------------------------------------ recognition with stage detail ---------------

def stages(live_voice, speech, voiceprint, samples, lang, source):
    """What each step of live_voice._recognize sees for this clip (same calls, so the evidence is the pipeline's)."""
    import numpy

    gate = voiceprint.gate(samples, source)
    detail = {"gate_ok": gate["ok"], "gate_reason": gate["reason"], "speech_seconds": gate["speech_seconds"],
              "speech_rms": gate["loudness"]}
    if voiceprint.lock_on():
        detail["voiceprint"] = {k: v for k, v in voiceprint.verify(samples, gate["speech"], source).items()
                                if k in ("ok", "score", "reason")}
    with speech._hear_lock:
        general = live_voice._Segmented(speech.recognizer())
        text, score, problem = speech._decode(general, samples, "en", speech.HOTWORDS)
        detail["general_en"] = {"text": text, "score": None if score is None else round(score, 2), "problem": problem}
        raw = [s for s in general.transcribe(samples, language="en", **dict(speech.OPTIONS))[0]]
        detail["general_en"]["raw_segments"] = [
            {"text": s.text.strip()[:60], "avg_logprob": round(s.avg_logprob, 2), "no_speech": round(s.no_speech_prob, 2),
             "compression": round(s.compression_ratio, 2)} for s in raw][:4]
        tamil = speech.tamil_recognizer()
        if tamil is not None:
            ta, ta_score, ta_problem = speech._decode(live_voice._Segmented(tamil), samples, "ta")
            detail["tamil_model"] = {"text": ta, "score": None if ta_score is None else round(ta_score, 2),
                                     "problem": ta_problem}
            raw = [s for s in live_voice._Segmented(tamil).transcribe(samples, language="ta",
                                                                      **dict(speech.OPTIONS))[0]]
            detail["tamil_model"]["raw_segments"] = [
                {"text": s.text.strip()[:60], "avg_logprob": round(s.avg_logprob, 2),
                 "no_speech": round(s.no_speech_prob, 2), "compression": round(s.compression_ratio, 2)}
                for s in raw][:4]
    return detail


def pcm_of(samples):
    import numpy

    return (numpy.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()


def read_wav16(path):
    import numpy

    with wave.open(str(path), "rb") as source:
        rate, channels, width = source.getframerate(), source.getnchannels(), source.getsampwidth()
        data = numpy.frombuffer(source.readframes(source.getnframes()), "<i2" if width == 2 else "u1")
    if width != 2:
        raise SystemExit("Use a 16-bit WAV.")
    data = data.astype("float32") / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return to_rate(data, rate, 16000)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", help="write the full results as JSON (text and numbers only, no audio)")
    parser.add_argument("--variants", default="native,harness,clean,slow,fast,noisy")
    parser.add_argument("--langs", default="ta,en", help="call-page languages to try for Tamil phrases")
    parser.add_argument("--source", default="desktop", choices=("desktop", "app"))
    parser.add_argument("--voiceprint", action="store_true", help="copy the owner's voiceprint into the temp folder "
                        "(lock on) to see voice-lock rejections of the synthetic voice")
    parser.add_argument("--no-stages", action="store_true", help="skip the per-stage decode (faster)")
    parser.add_argument("--warm", action="store_true", help="load the Tamil model first (as call-start warm-up now does)")
    parser.add_argument("--wav", help="a real recording (any rate, 16-bit) instead of the synthetic phrases")
    parser.add_argument("--expected", default="", help="what the --wav says, for the error rate")
    parser.add_argument("--wav-lang", default="ta")
    args = parser.parse_args()

    temp = make_environment(args.voiceprint)
    try:
        sys.path.insert(0, str(REPO))
        import numpy
        from jarvis_core import speech, voiceprint
        from jarvis_server import live_voice

        assert str(speech.state.ROOT).startswith(str(temp)), "must not touch the real data folder"
        if args.warm:
            speech.tamil_recognizer()
        wanted = [name for name in args.variants.split(",") if name]
        jobs = []  # (id, expected, variant, samples16, [langs], kind)
        if args.wav:
            jobs.append(("wav", args.expected, "real", read_wav16(args.wav), [args.wav_lang], "ta"))
        else:
            for name, text in TAMIL:
                wav = speech.tamil_wav(text)
                with wave.open(__import__("io").BytesIO(wav)) as source:
                    voice = numpy.frombuffer(source.readframes(source.getnframes()), "<i2").astype("float32") / 32768
                    rate = source.getframerate()
                voice = to_rate(voice, rate, 16000)
                for variant, samples in variants_of(voice, wanted):
                    jobs.append((name, text, variant, samples, args.langs.split(","), "ta"))
            for name, text in ENGLISH:
                wav = speech.english_wav(text)
                with wave.open(__import__("io").BytesIO(wav)) as source:
                    voice = numpy.frombuffer(source.readframes(source.getnframes()), "<i2").astype("float32") / 32768
                    rate = source.getframerate()
                voice = to_rate(voice, rate, 16000)
                for variant, samples in variants_of(voice, wanted):
                    jobs.append((name, text, variant, samples, ["en"], "en"))
        results = []
        for ident, expected, variant, samples, langs, kind in jobs:
            for lang in langs:
                began = time.monotonic()
                text, language = live_voice._recognize(pcm_of(samples), lang, args.source)
                took = time.monotonic() - began
                row = {"id": ident, "kind": kind, "variant": variant, "page_lang": lang, "expected": expected,
                       "text": text, "empty": not text, "language": language, "cer": cer(expected, text) if expected
                       else None, "seconds_taken": round(took, 2), "audio": stats(samples)}
                if not args.no_stages:
                    row["stages"] = stages(live_voice, speech, voiceprint, samples, lang, args.source)
                results.append(row)
                print(f"{ident:12} {variant:8} page={lang:2} -> {language} {'EMPTY' if not text else text!r} "
                      f"cer={row['cer']} {took:.2f}s", flush=True)
        summary = {}
        for row in results:
            key = f"{row['kind']}/{row['variant']}/page={row['page_lang']}"
            bucket = summary.setdefault(key, {"n": 0, "empty": 0, "cer_sum": 0.0, "cer_n": 0, "seconds": 0.0})
            bucket["n"] += 1
            bucket["empty"] += row["empty"]
            bucket["seconds"] += row["seconds_taken"]
            if row["cer"] is not None:
                bucket["cer_sum"] += row["cer"]
                bucket["cer_n"] += 1
        for key, bucket in sorted(summary.items()):
            print(f"{key:32} n={bucket['n']:2} empty={bucket['empty']:2} mean_cer="
                  f"{bucket['cer_sum'] / max(1, bucket['cer_n']):.3f} mean_s={bucket['seconds'] / bucket['n']:.2f}")
        if args.out:
            Path(args.out).write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False,
                                                 indent=1), encoding="utf-8")
    finally:
        remove_environment(temp)


if __name__ == "__main__":
    main()
