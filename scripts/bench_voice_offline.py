"""Offline voice stack report for this PC: what is installed, what it costs, what it measures.

    python scripts/bench_voice_offline.py [--json out.json] [--md out.md] [--data-dir DIR] [--gpu] [--turbo]

Rules (this script is safe to run next to the live server):
  - It never downloads anything, never uses the microphone, never opens the network and never writes to the data folder.
  - Whatever is not installed is reported as "skipped" with the reason; nothing is invented.
  - Models load on the CPU unless --gpu is given (GPU loads change the VRAM the running server sees). --turbo adds the
    large-v3-turbo recogniser (1.5 GB on disk) to the speech run.
  - The speech input is synthesised by the installed local TTS (no recordings of any person are read), then
    transcribed back, so the word error rate is a round-trip check and not a measure of real-voice accuracy.
Numbers are wall-clock seconds on this machine at the moment of the run, with the conditions printed beside them.
"""
import argparse
import difflib
import importlib.util
import json
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SENTENCE = "Hello, this is Iris. Please open the calculator and tell me the time."
SHORT_SENTENCE = "Opening the calculator."

# Documented in the code base (jarvis_core/gpu.py, jarvis_core/speech.py); these are NOT measured by this script.
DOCUMENTED_VRAM_MB = {
    "qwen3.5:9b (Ollama, 4k ctx)": 6000,
    "qwen3.5:4b (Ollama, 4k ctx)": 3600,
    "Whisper large-v3-turbo int8_float16": 1100,
    "Whisper-tamil-medium int8_float16": 850,
    "Kokoro v1.0 onnx (CUDA)": 660,
}
VRAM_TOTAL_MB = 8188
HEADROOM_MB = 350  # jarvis_core/gpu.py HEADROOM_MB

MODULES = ["numpy", "onnxruntime", "faster_whisper", "ctranslate2", "kokoro_onnx", "openwakeword", "sherpa_onnx",
           "sounddevice", "torch", "transformers", "pynvml"]


def data_root(override=None):
    if override:
        return Path(override)
    spec = importlib.util.spec_from_file_location("_iris_data_root", ROOT / "jarvis_core" / "data_root.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.data_root()


def mb(path):
    path = Path(path)
    if path.is_file():
        return round(path.stat().st_size / 2**20, 1)
    if path.is_dir():
        return round(sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 2**20, 1)
    return None


def timed(function):
    start = time.perf_counter()
    value = function()
    return value, round(time.perf_counter() - start, 3)


def import_seconds(name):
    """Cold import in a fresh interpreter (-I: nothing from the current directory is loaded)."""
    code = f"import time;t=time.perf_counter();import {name};print(time.perf_counter()-t)"
    try:
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return {"status": "skipped", "reason": "import took over 120 s"}
    if out.returncode:
        return {"status": "skipped", "reason": (out.stderr.strip().splitlines() or ["import failed"])[-1][:160]}
    return {"status": "measured", "seconds": round(float(out.stdout.strip()), 3)}


def gpu_state():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free,driver_version",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15)
        if out.returncode:
            return {"status": "skipped", "reason": "nvidia-smi failed"}
        name, total, used, free, driver = [part.strip() for part in out.stdout.strip().splitlines()[0].split(",")]
        return {"status": "measured", "name": name, "total_mb": int(total), "used_mb": int(used), "free_mb": int(free),
                "driver": driver}
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "skipped", "reason": "nvidia-smi not available (no NVIDIA driver?)"}


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def word_error_rate(reference, hypothesis):
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        return None
    matcher = difflib.SequenceMatcher(a=ref, b=hyp)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return round(1 - matched / len(ref), 3)  # approximation: 1 - matched words / reference words


def resample(samples, source, target):
    import numpy

    if source == target:
        return samples.astype("float32")
    count = int(len(samples) * target / source)
    return numpy.interp(numpy.linspace(0, len(samples) - 1, count), numpy.arange(len(samples)), samples).astype("float32")


def providers(use_gpu):
    import onnxruntime

    available = onnxruntime.get_available_providers()
    wanted = ["CUDAExecutionProvider", "CPUExecutionProvider"] if use_gpu else ["CPUExecutionProvider"]
    return [name for name in wanted if name in available], available


def measure_tts(root, use_gpu):
    folder = root / "tts" / "kokoro"
    model, voices = folder / "kokoro-v1.0.onnx", folder / "voices-v1.0.bin"
    if not (model.is_file() and voices.is_file()):
        return {"status": "skipped", "reason": f"Kokoro files not found in {folder}"}, None
    if importlib.util.find_spec("kokoro_onnx") is None or importlib.util.find_spec("onnxruntime") is None:
        return {"status": "skipped", "reason": "kokoro_onnx / onnxruntime not installed"}, None
    import onnxruntime
    from kokoro_onnx import Kokoro

    wanted, available = providers(use_gpu)
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 8
    options.log_severity_level = 3
    session, load = timed(lambda: onnxruntime.InferenceSession(str(model), options, providers=wanted))
    engine = Kokoro.from_session(session, str(voices))
    result = {"status": "measured", "engine": "Kokoro v1.0 (kokoro-onnx)", "model_mb": mb(model), "voices_mb": mb(voices),
              "provider": session.get_providers()[0], "load_seconds": load, "intra_op_threads": 8,
              "api_key_needed": False, "network_needed": False}
    try:
        engine.create("Warm up.", voice="bf_emma", speed=1.05, lang="en-gb")
        runs = {}
        audio = None
        for label, text in (("short", SHORT_SENTENCE), ("sentence", SENTENCE)):
            times = []
            for _ in range(3):
                (samples, rate), seconds = timed(lambda: engine.create(text, voice="bf_emma", speed=1.05, lang="en-gb"))
                times.append(seconds)
            runs[label] = {"text": text, "median_seconds": round(statistics.median(times), 3), "runs": times,
                           "audio_seconds": round(len(samples) / rate, 2),
                           "real_time_factor": round(statistics.median(times) / (len(samples) / rate), 3)}
            if label == "sentence":
                audio = (samples, rate)
        result["synthesis"] = runs
        result["conditions"] = "voice bf_emma, speed 1.05, en-gb, 1 warm-up call then 3 timed calls each"
        return result, audio
    except Exception as error:  # noqa: BLE001 - a missing espeak or voice file must not stop the report
        result.update(status="partial", reason=f"synthesis failed: {type(error).__name__}: {str(error)[:160]}")
        return result, None


def measure_stt(root, audio, use_gpu, turbo):
    if importlib.util.find_spec("faster_whisper") is None:
        return [{"status": "skipped", "reason": "faster_whisper not installed"}]
    if audio is None:
        return [{"status": "skipped", "reason": "no synthesised test audio (local TTS unavailable)"}]
    from faster_whisper import WhisperModel

    samples = resample(audio[0], audio[1], 16000)
    seconds_of_audio = round(len(samples) / 16000, 2)
    candidates = [("whisper-base", root / "speech-model")]
    if turbo:
        candidates.append(("whisper-large-v3-turbo", root / "speech-model-turbo"))
    out = []
    for name, folder in candidates:
        if not (folder / "model.bin").is_file():
            out.append({"engine": name, "status": "skipped", "reason": f"model.bin not found in {folder}"})
            continue
        device, compute = ("cuda", "int8_float16") if use_gpu else ("cpu", "int8")
        try:
            model, load = timed(lambda: WhisperModel(str(folder), device=device, compute_type=compute,
                                                     local_files_only=True, **({"cpu_threads": 8} if device == "cpu" else {})))
            times, text = [], ""
            model.transcribe(samples, language="en", beam_size=1)  # warm-up, result discarded
            for _ in range(3):
                (segments, _), prep = timed(lambda: model.transcribe(samples, language="en", beam_size=5))
                start = time.perf_counter()
                text = " ".join(segment.text.strip() for segment in segments).strip()  # generator: decoding happens here
                times.append(round(prep + time.perf_counter() - start, 3))
            out.append({"engine": name, "status": "measured", "model_mb": mb(folder), "device": device,
                        "compute_type": compute, "load_seconds": load, "audio_seconds": seconds_of_audio,
                        "median_transcribe_seconds": round(statistics.median(times), 3), "runs": times,
                        "real_time_factor": round(statistics.median(times) / seconds_of_audio, 3),
                        "round_trip_word_mismatch": word_error_rate(SENTENCE, text), "transcript": text,
                        "api_key_needed": False, "network_needed": False,
                        "conditions": "synthetic Kokoro speech resampled 24k->16k, beam 5, English forced, "
                                      "1 warm-up then 3 timed runs (feature extraction plus decoding)"})
        except Exception as error:  # noqa: BLE001
            out.append({"engine": name, "status": "skipped", "reason": f"{type(error).__name__}: {str(error)[:160]}"})
    return out


def measure_vad_wake(root):
    result = {}
    if importlib.util.find_spec("onnxruntime") is None:
        return {"status": "skipped", "reason": "onnxruntime not installed"}
    import onnxruntime

    for name, path in (("silero_vad", root / "wakeword" / "silero_vad.onnx"),
                       ("speaker_embedding_campplus", root / "speaker-model" /
                        "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"),
                       ("openwakeword_hey_jarvis", root / "wakeword" / "hey_jarvis_v0.1.onnx"),
                       ("openwakeword_melspectrogram", root / "wakeword" / "melspectrogram.onnx"),
                       ("openwakeword_embedding", root / "wakeword" / "embedding_model.onnx")):
        if not path.is_file():
            result[name] = {"status": "skipped", "reason": f"{path.name} not found"}
            continue
        try:
            options = onnxruntime.SessionOptions()
            options.log_severity_level = 3
            _, load = timed(lambda: onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"]))
            result[name] = {"status": "measured", "model_mb": mb(path), "cpu_load_seconds": load, "api_key_needed": False}
        except Exception as error:  # noqa: BLE001
            result[name] = {"status": "skipped", "reason": f"{type(error).__name__}: {str(error)[:120]}"}
    return result


def vram_fit(gpu):
    """What is documented to fit in 8 GB beside the chat model (arithmetic on documented sizes; not a measurement)."""
    total = gpu.get("total_mb") if gpu.get("status") == "measured" else VRAM_TOTAL_MB
    speech = ["Whisper large-v3-turbo int8_float16", "Kokoro v1.0 onnx (CUDA)"]
    rows = []
    for llm in ("qwen3.5:4b (Ollama, 4k ctx)", "qwen3.5:9b (Ollama, 4k ctx)"):
        for extra in ([], ["Whisper-tamil-medium int8_float16"]):
            names = [llm] + speech + extra
            need = sum(DOCUMENTED_VRAM_MB[n] for n in names)
            rows.append({"resident": names, "documented_mb": need, "budget_mb": total - HEADROOM_MB,
                         "fits": need <= total - HEADROOM_MB, "margin_mb": total - HEADROOM_MB - need})
    return rows


def build_report(args):
    root = data_root(args.data_dir)
    report = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "machine": {
        "platform": platform.platform(), "python": platform.python_version(), "data_root": str(root),
        "data_root_exists": root.is_dir()}, "mode": {"gpu": args.gpu, "turbo": args.turbo}}
    report["gpu"] = gpu_state()
    report["import_seconds"] = {}
    for name in MODULES:
        if importlib.util.find_spec(name) is None:
            report["import_seconds"][name] = {"status": "skipped", "reason": "not installed"}
        else:
            report["import_seconds"][name] = import_seconds(name)
    report["inventory"] = {name: mb(root / sub) for name, sub in (
        ("whisper_base", "speech-model"), ("whisper_large_v3_turbo", "speech-model-turbo"),
        ("whisper_tamil_medium", "speech-model-tamil"), ("kokoro", "tts/kokoro"), ("mms_tamil_tts", "tts/mms-tam"),
        ("wakeword_models", "wakeword"), ("speaker_model", "speaker-model"))}
    if root.is_dir():
        report["tts"], audio = measure_tts(root, args.gpu)
        report["stt"] = measure_stt(root, audio, args.gpu, args.turbo)
        report["vad_wake_speaker"] = measure_vad_wake(root)
    else:
        report["tts"] = report["vad_wake_speaker"] = {"status": "skipped", "reason": f"no data folder at {root}"}
        report["stt"] = [{"status": "skipped", "reason": "no data folder"}]
    report["vram_fit_documented"] = vram_fit(report["gpu"])
    report["not_measured"] = [
        "Real-voice accuracy (no microphone, no recordings of people are read)",
        "Wake-word false accept / reject rates (needs real audio)",
        "Microphone-to-first-audio latency of a full turn (needs the live server)",
        "GPU numbers unless --gpu is given (GPU loads change VRAM seen by the running server)",
        "Tamil Whisper and MMS Tamil TTS speed (large loads; run with a dedicated script when the GPU is idle)",
    ]
    return report


def render_markdown(report):
    lines = ["# Offline voice benchmark", "", f"Generated {report['generated']} on {report['machine']['platform']}, "
             f"Python {report['machine']['python']}. GPU runs: {report['mode']['gpu']}.", ""]
    gpu = report["gpu"]
    lines += ["## GPU", ""]
    lines.append(f"{gpu['name']}: {gpu['used_mb']} of {gpu['total_mb']} MB used, {gpu['free_mb']} MB free "
                 f"(driver {gpu['driver']})." if gpu["status"] == "measured" else f"Skipped: {gpu['reason']}")
    lines += ["", "## Cold import time (fresh interpreter)", "", "| Module | Seconds |", "|---|---|"]
    for name, row in report["import_seconds"].items():
        lines.append(f"| {name} | {row.get('seconds', 'skipped: ' + row.get('reason', ''))} |")
    lines += ["", "## Installed model sizes (MB on disk)", ""]
    lines += [f"- {name}: {size if size is not None else 'not installed'}" for name, size in report["inventory"].items()]
    tts = report["tts"]
    lines += ["", "## Text to speech", ""]
    if tts["status"] == "skipped":
        lines.append(f"Skipped: {tts['reason']}")
    else:
        lines.append(f"{tts['engine']} on {tts['provider']}, load {tts['load_seconds']} s. {tts.get('conditions', '')}")
        for label, row in tts.get("synthesis", {}).items():
            lines.append(f"- {label}: median {row['median_seconds']} s for {row['audio_seconds']} s of audio "
                         f"(real-time factor {row['real_time_factor']})")
        if tts["status"] == "partial":
            lines.append(f"- Partial: {tts['reason']}")
    lines += ["", "## Speech to text", ""]
    for row in report["stt"]:
        if row["status"] != "measured":
            lines.append(f"- {row.get('engine', 'stt')}: skipped: {row['reason']}")
        else:
            lines.append(f"- {row['engine']} on {row['device']} ({row['compute_type']}): load {row['load_seconds']} s, "
                         f"median {row['median_transcribe_seconds']} s for {row['audio_seconds']} s of audio "
                         f"(real-time factor {row['real_time_factor']}), round-trip word mismatch "
                         f"{row['round_trip_word_mismatch']}. {row['conditions']}")
    lines += ["", "## VAD, wake word and speaker models (CPU session load)", ""]
    vws = report["vad_wake_speaker"]
    if "status" in vws:
        lines.append(f"Skipped: {vws['reason']}")
    else:
        for name, row in vws.items():
            lines.append(f"- {name}: " + (f"{row['model_mb']} MB, load {row['cpu_load_seconds']} s"
                                          if row["status"] == "measured" else f"skipped: {row['reason']}"))
    lines += ["", "## What fits in VRAM (arithmetic on documented sizes, not measured)", "",
              "| Resident set | Documented MB | Budget MB | Fits | Margin MB |", "|---|---|---|---|---|"]
    for row in report["vram_fit_documented"]:
        lines.append(f"| {' + '.join(row['resident'])} | {row['documented_mb']} | {row['budget_mb']} | "
                     f"{'yes' if row['fits'] else 'no'} | {row['margin_mb']} |")
    lines += ["", "## Not measured", ""] + [f"- {item}" for item in report["not_measured"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", help="write the report as JSON to this file")
    parser.add_argument("--md", help="write the report as markdown to this file")
    parser.add_argument("--data-dir", help="Iris data folder (default: the normal one)")
    parser.add_argument("--gpu", action="store_true", help="also load models on the GPU (changes VRAM use)")
    parser.add_argument("--turbo", action="store_true", help="include Whisper large-v3-turbo in the speech run")
    args = parser.parse_args(argv)
    report = build_report(args)
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown = render_markdown(report)
    if args.md:
        Path(args.md).write_text(markdown, encoding="utf-8")
    if not (args.json or args.md):
        print(markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
