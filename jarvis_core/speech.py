"""Local speech for Jarvis: Whisper large-v3-turbo recognition, Kokoro (English) and Meta MMS (Tamil) voices.

Everything runs on this PC from model files in %LOCALAPPDATA%\\OpenJarvisLocal (loaded with local files only).
Models load lazily, once, and stay cached. If a new model is missing or fails, the old engines (Whisper base,
Windows SAPI, eSpeak NG) are used instead, so speech never just stops working.
"""
import io
import os
from pathlib import Path
import re
import subprocess
import threading
import wave

from . import state

TURBO_DIR = state.ROOT / "speech-model-turbo"
BASE_DIR = state.ROOT / "speech-model"
KOKORO_DIR = state.ROOT / "tts" / "kokoro"
MMS_TAMIL_DIR = state.ROOT / "tts" / "mms-tam"
ENGLISH_VOICE = "bf_emma"  # British female (user's choice, 2026-11-22)
ENGLISH_SPEED = 1.05
MAX_SPOKEN_CHARS = 900
# Words Whisper tends to mishear in this household (seen in conversation logs: "javas", "cloud terminal").
HOTWORDS = "Iris, Claude, Claude Code, Playwright, YouTube, WhatsApp, Gmail, Tamil, Ollama, Groq"

_cache, _lock = {}, threading.RLock()  # the voices (loading and speaking)
# Recognition has its own lock: after a restart, a request used to wait for the Tamil voice and every other model to
# finish loading (75 s on 2026-11-25) although hearing English only needs the recognizer.
_hear_lock = threading.RLock()


_VOICE_PACKAGES = {"faster_whisper", "ctranslate2", "av", "onnxruntime", "sherpa_onnx", "kokoro_onnx", "espeakng_loader"}


def problem(error):
    """Plain words for a voice package that isn't there (voice is optional at set-up) or doesn't load; None for any other error."""
    if isinstance(error, ModuleNotFoundError) and (error.name or "").split(".")[0] in _VOICE_PACKAGES:
        return "Voice isn't on this PC yet. To add it, open Iris on the PC: Settings, Voice."
    if isinstance(error, ImportError) and "DLL load failed" in str(error):
        system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        if not all((system / name).is_file() for name in ("msvcp140.dll", "msvcp140_1.dll")):  # a brand-new PC may lack them
            return ("Voice can't start yet: this PC lacks a free Microsoft part (Visual C++ Redistributable). In Iris on the PC, open "
                    "Settings, Voice, to get it. Typing still works.")
        return ("Voice can't start on this PC: Windows couldn't load one of its files. Typing still works. To try a repair, open "
                "Settings, About, Repair Iris on the PC.")
    return None


# ---------------------------------------------------------------- text clean-up ---------------------------------

TAMIL_SCRIPT = re.compile(r"[஀-௿]")
_ONES = ["பூஜ்ஜியம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"]
_TEENS = ["பத்து", "பதினொன்று", "பன்னிரண்டு", "பதின்மூன்று", "பதினான்கு", "பதினைந்து", "பதினாறு", "பதினேழு",
          "பதினெட்டு", "பத்தொன்பது"]
_TENS = {2: ("இருபது", "இருபத்து"), 3: ("முப்பது", "முப்பத்து"), 4: ("நாற்பது", "நாற்பத்து"),
         5: ("ஐம்பது", "ஐம்பத்து"), 6: ("அறுபது", "அறுபத்து"), 7: ("எழுபது", "எழுபத்து"), 8: ("எண்பது", "எண்பத்து"),
         9: ("தொண்ணூறு", "தொண்ணூற்று")}
_HUNDREDS = {1: ("நூறு", "நூற்று"), 2: ("இருநூறு", "இருநூற்று"), 3: ("முன்னூறு", "முன்னூற்று"),
             4: ("நானூறு", "நானூற்று"), 5: ("ஐநூறு", "ஐநூற்று"), 6: ("அறுநூறு", "அறுநூற்று"),
             7: ("எழுநூறு", "எழுநூற்று"), 8: ("எண்ணூறு", "எண்ணூற்று"), 9: ("தொள்ளாயிரம்", "தொள்ளாயிரத்து")}


def tamil_number(number):
    """Spell a whole number in Tamil words (0-99999; longer numbers digit by digit)."""
    if number < 10:
        return _ONES[number]
    if number < 20:
        return _TEENS[number - 10]
    if number < 100:
        tens, rest = divmod(number, 10)
        return _TENS[tens][0] if not rest else f"{_TENS[tens][1]} {_ONES[rest]}"
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        return _HUNDREDS[hundreds][0] if not rest else f"{_HUNDREDS[hundreds][1]} {tamil_number(rest)}"
    if number < 100000:
        thousands, rest = divmod(number, 1000)
        head = "ஆயிரம்" if thousands == 1 else f"{tamil_number(thousands)} ஆயிரம்"
        if not rest:
            return head
        return ("ஆயிரத்து" if thousands == 1 else f"{tamil_number(thousands)} ஆயிரத்து") + " " + tamil_number(rest)
    return " ".join(_ONES[int(digit)] for digit in str(number))


def _tamil_numbers(text):
    def spell(match):
        whole, _, fraction = match.group(0).replace(",", "").partition(".")
        words = tamil_number(int(whole))
        if fraction:
            words += " புள்ளி " + " ".join(_ONES[int(digit)] for digit in fraction)
        return f" {words} "

    text = re.sub(r"(\d)\s*%", r"\1 சதவீதம்", text)
    text = re.sub(r"(\d)\s*°\s*C\b", r"\1 டிகிரி", text)
    return re.sub(r"\d[\d,]*(?:\.\d+)?", spell, text)


def clean_for_speech(text, language="en", spell_numbers=True):
    """Turn a chat reply (markdown, links, source lists, symbols) into plain sentences worth hearing."""
    text = str(text or "")
    text = re.sub(r"```.*?(```|$)", " (code shown on screen) ", text, flags=re.S)
    text = re.split(r"\n\s*(?:\*\*)?(?:Sources|References)(?:\*\*)?\s*:?\s*\n", text, maxsplit=1)[0]
    text = re.sub(r"!?\[([^\]]+)\]\([^)]+\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"https?://\S+|www\.\S+", "", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"(\*\*|__|\*|~~)", "", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)  # headings
    text = re.sub(r"^\s*(?:[-•▪◦‣]|\d+[.)])\s+", "", text, flags=re.M)  # bullets and numbered lists
    text = re.sub(r"^\s*\|.*\|\s*$", "", text, flags=re.M)  # tables are for reading, not hearing
    # A line without its own ending punctuation becomes a sentence, so the voice pauses between list items.
    text = "\n".join(line.strip() + ("" if re.search(r"[.!?:;…]$", line.strip()) else ".")
                     for line in text.splitlines() if line.strip())
    text = text.replace("☁", "").replace("⌂", "").replace("—", ", ").replace("–", " to ").replace("·", ", ")
    text = text.replace("&", " and ") if language == "en" else text.replace("&", " ")
    if language == "ta":
        if spell_numbers:  # the local Tamil voice can't read digits or symbols; Gemini can
            text = _tamil_numbers(text)
    else:
        text = re.sub(r"(\d)\s*°\s*C\b", r"\1 degrees", text)
        text = re.sub(r"(\d)\s*%", r"\1 percent", text)
        text = re.sub(r"\bGiB\b", "gigabytes", text)
        text = re.sub(r"\bMiB\b", "megabytes", text)
        text = re.sub(r"(\d)\s*/\s*(\d)", r"\1 of \2", text)
    text = re.sub(r"[^\w\s.,!?;:'\"()\-°%஀-௿]", " ", text)  # emoji and other symbols
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    text = re.sub(r"([.,!?;:])(?:\s*[.,;:])+", r"\1", text)
    if len(text) > MAX_SPOKEN_CHARS:  # stop at a sentence end, never mid-word
        cut = text[:MAX_SPOKEN_CHARS]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[:end + 1] if end > MAX_SPOKEN_CHARS // 3 else cut.rsplit(" ", 1)[0] + "."
    return text


# ---------------------------------------------------------------- recognition -----------------------------------

def _cuda_libraries():
    """cuBLAS/cuDNN come from pip wheels (nvidia-cublas-cu12, nvidia-cudnn-cu12) inside the venv."""
    import glob
    import sys

    folders = glob.glob(str(Path(sys.prefix) / "Lib" / "site-packages" / "nvidia" / "*" / "bin"))
    missing = [folder for folder in folders if folder not in os.environ.get("PATH", "")]
    if missing:
        os.environ["PATH"] = os.pathsep.join(missing) + os.pathsep + os.environ.get("PATH", "")
    return bool(folders)


def recognizer():
    """Whisper large-v3-turbo on the GPU (~0.5 s per phrase; measured 2026-11-22 to fit beside qwen3.5:9b with
    qwen still fully on the GPU), falling back to the CPU, and to the old base model if turbo is missing."""
    with _hear_lock:
        if "whisper" not in _cache:
            from faster_whisper import WhisperModel

            folder = TURBO_DIR if (TURBO_DIR / "model.bin").is_file() else BASE_DIR
            model = None
            if folder == TURBO_DIR and _cuda_libraries():
                try:
                    model = WhisperModel(str(folder), device="cuda", compute_type="int8_float16",
                                         local_files_only=True)
                    model.transcribe(__import__("numpy").zeros(16000, dtype="float32"), language="en")  # loads CUDA
                    _cache["whisper_device"] = "cuda"
                except Exception as error:  # noqa: BLE001 - no GPU / driver / libraries: use the CPU
                    state.audit("speech", "cpu_fallback", {"error": str(error)[:200]})
                    model = None
            if model is None:
                model = WhisperModel(str(folder), device="cpu", compute_type="int8", local_files_only=True,
                                     cpu_threads=min(12, os.cpu_count() or 4))
                _cache["whisper_device"] = "cpu"
            _cache["whisper"], _cache["whisper_name"] = model, folder.name
            device = _cache["whisper_device"]
            state.audit("speech", "recognizer_loaded", {
                "model": "large-v3-turbo" if folder == TURBO_DIR else "base", "device": device,
                "requested_compute_type": "int8_float16" if device == "cuda" else "int8"})
        return _cache["whisper"]


TAMIL_DIR = state.ROOT / "speech-model-tamil"  # vasista22/whisper-tamil-medium (IIT Madras), converted to CTranslate2
LAST_TURN = {}  # details of the latest transcription, for the voice debug log
# English is kept only when the general model is this confident (mean log-probability per character). Measured on
# the user's real calls 2026-11-23: their English commands scored -0.24 to -0.72, their Tamil read as English -0.94
# to -1.76. The call page's language choice moves the bar.
ENGLISH_BAR = {"en": -0.9, "auto": -0.75, "ta": -0.45}
AMBIGUOUS_ENGLISH = -1.0  # between this and the bar, a 3+ word English sentence still beats a one-word Tamil guess
QUIET_RMS = 0.06  # the user's speech on calls measured 0.065-0.19; room noise that became "words" 0.01-0.05
VERY_QUIET_RMS = 0.03  # quieter than anything the user said: never a command
# Whisper's stock phrases on near-silence or room noise (seen on real calls: "Thank you very much.", "Grazie x6").
HALLUCINATIONS = re.compile(r"^(?:(?:thank you(?: very much| so much)?|thanks(?: for watching)?|thank you for watching|"
                            r"grazie|you|bye|okay|subscribe(?: to my channel)?|please subscribe)[\s.,!]*)+$", re.I)


TAMIL_GPU_MB = 850  # measured 2026-11-27: +800 MB


_tamil_load_lock = threading.Lock()  # one load at a time, without holding _hear_lock (English hearing goes on)


def tamil_recognizer():
    """The Tamil-trained Whisper, or None if it isn't installed. On the GPU when there's room next to the local model
    (jarvis_core/gpu.py; 0.32 s per phrase there, 4.2 s on the CPU), loaded when first needed and released after
    10 idle minutes (v2 4.4). The load (12-20 s on the CPU) does not hold the recognition lock, so English turns are
    not stuck behind it (2026-12-04: it is now started in the background when a call begins)."""
    from . import gpu

    with _hear_lock:
        if "tamil" in _cache:
            gpu.touch("tamil_whisper")
            return _cache["tamil"]
    with _tamil_load_lock:
        with _hear_lock:
            if "tamil" in _cache:
                gpu.touch("tamil_whisper")
                return _cache["tamil"]
        model = None
        if (TAMIL_DIR / "model.bin").is_file():
            from faster_whisper import WhisperModel

            recognizer()  # sets up the CUDA libraries and tells us whether the GPU works
            device = _cache.get("whisper_device", "cpu")
            if device == "cuda":
                device = gpu.place("tamil_whisper", TAMIL_GPU_MB)
            model = WhisperModel(str(TAMIL_DIR), device=device,
                                 compute_type="int8_float16" if device == "cuda" else "int8",
                                 local_files_only=True,
                                 **({"cpu_threads": min(12, os.cpu_count() or 4)} if device == "cpu" else {}))
            gpu.optional("tamil_whisper", lambda: _cache.pop("tamil", None))
        with _hear_lock:
            _cache["tamil"] = model
        gpu.touch("tamil_whisper")
        return model


def warm_tamil_async():
    """Start loading the Tamil model in the background (no-op if loaded, loading or not installed). Returns True if a
    load was started. Evidence 2026-12-04: a call starts in English, the Tamil model was never loaded until a Tamil
    call page asked for it, so the first Tamil question on an English-start call came back empty."""
    if "tamil" in _cache or _tamil_load_lock.locked() or not (TAMIL_DIR / "model.bin").is_file():
        return False

    def load():
        try:
            tamil_recognizer()
            state.audit("speech", "tamil_warmed", {})
        except Exception as error:  # noqa: BLE001 - best effort
            state.audit("speech", "tamil_warm_failed", {"error": str(error)[:200]})

    threading.Thread(target=load, name="jarvis-tamil-warm", daemon=True).start()
    return True


# Whisper's repetition test (gzip ratio of the text) was tuned on English. Tamil script is 3 bytes a letter with endings that
# repeat, so real, confident Tamil sentences compress to 2.4-3.9: all 24 clips the benchmark returned empty were correct
# transcripts (avg log-prob >= -0.05, no-speech 0.0) thrown out by the English limit (2026-12-11, docs/testing/VOICE_BENCHMARK_REPORT.md).
# A true loop compresses far past 5, and WORD_LOOP still catches the short ones.
COMPRESSION_MAX = {"en": 2.4, "ta": 5.0}


def _believable(segment, language="en"):
    """Whisper's own signals for text made up from noise: repetitive loops ("Cade, Cade, Cade") or no real speech."""
    if segment.compression_ratio > COMPRESSION_MAX.get(language, 2.4):
        return False
    return not (segment.no_speech_prob > 0.6 and segment.avg_logprob < -1.0) and segment.avg_logprob > -1.5


# Scripts that can't appear in an English or Tamil transcript: Devanagari, Malayalam, Telugu, Kannada, Arabic...
FOREIGN_SCRIPT = re.compile(r"[ऀ-୿ఀ-෿؀-ۿ฀-๿]")
NON_ENGLISH_LATIN = re.compile(r"[ðþæøåäöüßñçłąęśźżčřšžőűáéíóúý]", re.I)
# One is enough: Whisper's Icelandic-looking junk on the user's Tamil ("Bara var nýja." on 2026-11-25).
NEVER_ENGLISH = re.compile(r"[ðþæøý]", re.I)
# The same word or short phrase three or more times in a row ("hvort hvort hvort", "I did, I did, I did").
WORD_LOOP = re.compile(r"\b((?:\w+\W+){0,2}?\w+)\b(?:[\s,.!?]+\1\b){2,}", re.I)


OPTIONS = dict(beam_size=5, vad_filter=True, condition_on_previous_text=False,
               vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300})


def _decode(model, audio, language, hotwords=None):
    """(text, confidence, problem): confidence is the mean log-probability per character, problem why it's unusable."""
    options = dict(OPTIONS, hotwords=hotwords) if hotwords else OPTIONS
    segments = [segment for segment in model.transcribe(audio, language=language, **options)[0]]
    kept = [segment for segment in segments if _believable(segment, language)]
    text = " ".join(segment.text.strip() for segment in kept).strip()
    if not text:
        return "", None, "no believable speech"
    foreign_letters = len(NON_ENGLISH_LATIN.findall(text))
    if FOREIGN_SCRIPT.search(text) or (foreign_letters >= 2 or NEVER_ENGLISH.search(text) if language == "en" else
                                       (foreign_letters and not TAMIL_SCRIPT.search(text))):
        return text, None, "wrong alphabet"
    if WORD_LOOP.search(text):
        return text, None, "repetition loop"
    if HALLUCINATIONS.match(text):
        return text, None, "stock phrase from noise"
    characters = sum(len(segment.text) for segment in kept) or 1
    return text, sum(segment.avg_logprob * len(segment.text) for segment in kept) / characters, None


def transcribe(audio, language="auto"):
    """audio: float32 mono 16 kHz numpy array. Returns (text, language) with language always 'en' or 'ta'.

    What real calls showed (2026-11-23, 19 saved turns): the general model (large-v3-turbo) hears the user's English
    well but turns their Tamil into Icelandic- or Hindi-looking junk, even when told it's Tamil, and language
    detection calls their Tamil "is"/"hi"/"pt". A Tamil-trained model (whisper-tamil-medium) heard the same Tamil
    turns properly. It writes English in Tamil letters, though, so: English first, kept only when the general model
    is clearly confident (ENGLISH_BAR); otherwise the Tamil model. `language` is the call page's choice and only
    moves the bar. Text is "" when neither is believable. (Other people's clear speech still gets through; the
    voice lock in voiceprint.py handles that.)"""
    model = recognizer()
    candidates = []
    text, score, problem = _decode(model, audio, "en", HOTWORDS)
    candidates.append({"model": "general", "language": "en", "text": text, "score": score, "problem": problem})
    bar = ENGLISH_BAR.get(language, ENGLISH_BAR["auto"])
    chosen = None
    if score is not None and score >= bar:
        chosen = (text, "en")
    else:
        tamil_model = tamil_recognizer()
        text_ta, score_ta, problem_ta = _decode(tamil_model or model, audio, "ta")
        candidates.append({"model": "tamil" if tamil_model else "general", "language": "ta", "text": text_ta,
                           "score": score_ta, "problem": problem_ta})
        tamil_ok = score_ta is not None and TAMIL_SCRIPT.search(text_ta)
        # A full English sentence that is only a little unsure beats a one-word Tamil guess: real Tamil speech
        # gives several Tamil words ("What is my GPU and tricks up?" -0.94 vs "பாட்டி" on a real call).
        sentence = score is not None and score >= AMBIGUOUS_ENGLISH and len(text.split()) >= 3
        if tamil_ok and not (sentence and len(text_ta.split()) <= 1):
            chosen = (text_ta, "ta")
        elif score is not None and (sentence or score >= ENGLISH_BAR["en"]):  # shaky English beats nothing
            chosen = (text, "en")
    loudness = float((audio ** 2).mean() ** 0.5)
    if chosen and (loudness < VERY_QUIET_RMS or (len(chosen[0].split()) <= 1 and loudness < QUIET_RMS)):
        chosen = None  # from a very quiet clip: room noise, not a command
    LAST_TURN.clear()
    LAST_TURN.update(page=language, bar=bar, candidates=candidates, chosen=chosen and chosen[1])
    return chosen if chosen else ("", "en")


# ---------------------------------------------------------------- synthesis -------------------------------------

def _pcm16(samples):
    import numpy

    pcm = (numpy.clip(numpy.asarray(samples, dtype="float32").reshape(-1), -1, 1) * 32767).astype("<i2")
    return pcm.tobytes()


def _wav_bytes(samples, rate):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:  # mono 16-bit PCM: what the phone/HUD player and core animation expect
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(_pcm16(samples))
    return buffer.getvalue()


def _kokoro():
    with _lock:
        if "kokoro" not in _cache:
            import onnxruntime
            from kokoro_onnx import Kokoro

            # On the RTX 4070 (onnxruntime-gpu 1.23, CUDA 12 from the nvidia-* wheels): 0.22 s for a short sentence,
            # 0.75 s for 10 s of speech, vs 0.6-1.7 s and 3 s on the CPU (2026-11-25). Falls back to the CPU on
            # its own when CUDA can't load; 8 CPU threads measured a little faster than all 32.
            try:
                onnxruntime.preload_dlls()
            except Exception:  # noqa: BLE001 - CPU-only onnxruntime, or CUDA libraries missing
                pass
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = 8
            options.log_severity_level = 3  # the CUDA build warns about memcpy nodes on every load: harmless
            available = onnxruntime.get_available_providers()
            providers = [name for name in ("CUDAExecutionProvider", "CPUExecutionProvider") if name in available]
            session = onnxruntime.InferenceSession(str(KOKORO_DIR / "kokoro-v1.0.onnx"), options, providers=providers)
            state.audit("speech", "kokoro_device", {"provider": session.get_providers()[0]})
            _cache["kokoro"] = Kokoro.from_session(session, str(KOKORO_DIR / "voices-v1.0.bin"))
        return _cache["kokoro"]


# Loading the Tamil voice (~21 s at start-up) has its own lock: under _lock it held up every English sentence, and the
# first Jarvis Live reply after a restart waited 20-27 s for it (2026-11-30). Tamil synthesis still runs under _lock.
_mms_lock = threading.Lock()


def _mms_tamil():
    with _mms_lock:
        if "mms" not in _cache:
            import torch
            from transformers import AutoTokenizer, VitsModel

            torch.set_num_threads(min(8, os.cpu_count() or 4))
            model = VitsModel.from_pretrained(str(MMS_TAMIL_DIR), local_files_only=True).eval()
            tokenizer = AutoTokenizer.from_pretrained(str(MMS_TAMIL_DIR), local_files_only=True)
            _cache["mms"] = (model, tokenizer)
        return _cache["mms"]


def english_wav(text):
    samples, rate = _kokoro().create(text, voice=ENGLISH_VOICE, speed=ENGLISH_SPEED, lang="en-gb")
    return _wav_bytes(samples, rate)


LIVE_PHONEMES_PER_BATCH = 32  # Kokoro's default of 510 fits most Live sentences in one inference.


def english_pcm_pieces(text, stopped):
    """Yield 24 kHz mono PCM. Each blocking model operation owns the speech lock on its worker thread."""
    from kokoro_onnx.chunker import pause_after, split_phonemes

    with _lock:
        if stopped.is_set():
            return
        model = _kokoro()
        phonemes = model.tokenizer.phonemize(text, "en-gb")
        batches = split_phonemes(" ".join(phonemes.split()), LIVE_PHONEMES_PER_BATCH)
        if not batches:
            raise ValueError("Nothing to synthesize.")
        voice = model.get_voice_style(ENGLISH_VOICE)

    for index, batch in enumerate(batches):
        pause = pause_after(batch, 0.25, 0.1) if index + 1 < len(batches) else 0.0
        with _lock:
            if stopped.is_set():
                return
            samples, _ = model._create_batch(batch, voice, ENGLISH_SPEED, True, pause)
        yield _pcm16(samples)


def _mms_chunk(text):
    import torch

    model, tokenizer = _mms_tamil()
    inputs = tokenizer(text, return_tensors="pt")
    if inputs["input_ids"].shape[-1] == 0:
        return None
    with torch.no_grad():
        return model(**inputs).waveform[0].numpy()


# The Tamil voice (MMS) silently drops Latin letters, so English words in Tamil replies are written in Tamil
# script when common, spelled letter by letter when they are acronyms, and otherwise spoken by the English voice.
TAMIL_LOANWORDS = {
    "jarvis": "ஜார்விஸ்", "iris": "ஐரிஸ்", "claude": "க்ளாட்", "youtube": "யூடியூப்", "chrome": "க்ரோம்", "whatsapp": "வாட்ஸ்அப்",
    "gmail": "ஜிமெயில்", "email": "ஈமெயில்", "emails": "ஈமெயில்கள்", "google": "கூகுள்", "windows": "விண்டோஸ்",
    "code": "கோட்", "ok": "ஓகே", "okay": "ஓகே", "phone": "ஃபோன்", "app": "ஆப்", "wifi": "வைஃபை",
    "internet": "இன்டர்நெட்", "computer": "கம்ப்யூட்டர்", "browser": "ப்ரவுசர்", "file": "ஃபைல்", "files": "ஃபைல்கள்",
    "folder": "ஃபோல்டர்", "python": "பைதான்", "ram": "ராம்", "update": "அப்டேட்", "skill": "ஸ்கில்",
    "prompt": "ப்ராம்ட்", "message": "மெசேஜ்", "online": "ஆன்லைன்", "offline": "ஆஃப்லைன்", "laptop": "லேப்டாப்",
    "mode": "மோட்", "advanced": "அட்வான்ஸ்ட்", "teams": "டீம்ஸ்", "playwright": "ப்ளேரைட்", "ollama": "ஒல்லாமா",
}
TAMIL_LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", [
    "ஏ", "பீ", "சீ", "டீ", "ஈ", "எஃப்", "ஜீ", "எச்", "ஐ", "ஜே", "கே", "எல்", "எம்", "என்", "ஓ", "பீ", "க்யூ", "ஆர்",
    "எஸ்", "டீ", "யூ", "வீ", "டபிள்யூ", "எக்ஸ்", "வை", "இசட்"]))
_LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9'+-]*(?:[ ,]+[A-Za-z][A-Za-z0-9'+-]*)*")


def _tamil_word(word):
    if word.casefold() in TAMIL_LOANWORDS:
        return TAMIL_LOANWORDS[word.casefold()]
    if word.isupper() and 1 < len(word) <= 6 and word.isalpha():
        return " ".join(TAMIL_LETTERS[letter] for letter in word)
    return None


def tamil_segments(text):
    """Split a Tamil reply into [("ta", text) | ("en", text)] runs for the two voices."""
    segments, position = [], 0
    for match in _LATIN_RUN.finditer(text):
        words = re.findall(r"[A-Za-z][A-Za-z0-9'+-]*", match.group(0))
        tamil = [_tamil_word(word) for word in words]
        segments.append(("ta", text[position:match.start()]))
        if all(tamil):
            segments.append(("ta", " ".join(tamil)))
        else:
            segments.append(("en", match.group(0)))
        position = match.end()
    segments.append(("ta", text[position:]))
    merged = []
    for kind, part in segments:  # join neighbours of the same voice
        if not part.strip(" ,"):
            continue
        if merged and merged[-1][0] == kind:
            merged[-1] = (kind, merged[-1][1] + " " + part)
        else:
            merged.append((kind, part))
    return [(kind, re.sub(r"\s+", " ", part).strip()) for kind, part in merged]


def _resample(samples, source, target):
    import numpy

    if source == target:
        return samples
    positions = numpy.arange(0, len(samples), source / target)
    return numpy.interp(positions, numpy.arange(len(samples)), samples).astype("float32")


def tamil_wav(text):
    """Tamil via MMS, sentence by sentence (VITS sounds best on short inputs), with short pauses between."""
    import numpy

    model, _ = _mms_tamil()
    rate = model.config.sampling_rate
    pause = numpy.zeros(int(rate * 0.25), dtype="float32")
    pieces = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for kind, part in tamil_segments(sentence.strip()):
            if kind == "en":
                samples, english_rate = _kokoro().create(part, voice=ENGLISH_VOICE, speed=ENGLISH_SPEED, lang="en-gb")
                audio = _resample(numpy.asarray(samples, dtype="float32"), english_rate, rate)
            else:
                audio = _mms_chunk(part)
            if audio is not None and audio.size:
                pieces.append(audio.astype("float32"))
        if pieces:
            pieces.append(pause)
    if not pieces:
        raise RuntimeError("Nothing speakable in this Tamil reply")
    return _wav_bytes(numpy.concatenate(pieces), rate)


GEMINI_TTS_MODEL = "gemini-3.8-flash-tts"
GEMINI_VOICE = "Kore"  # female, to match the English voice
# The free tier allows only about 10 TTS requests per day per model (measured 2026-11-23). So: try each model in
# turn, and once one reports its daily quota is used up, skip it until the quota resets instead of waiting on a refusal.
GEMINI_TTS_MODELS = (GEMINI_TTS_MODEL, "gemini-3.8-flash-lite-tts")
QUOTA_FILE = state.ROOT / "gemini-tts-quota.json"


def _quota_day():
    """Google resets free-tier daily quotas at midnight Pacific time."""
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")


def _exhausted():
    import json

    try:
        data = json.loads(QUOTA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(data.get("models", [])) if data.get("day") == _quota_day() else set()


def _mark_exhausted(model):
    import json

    state.atomic_write(QUOTA_FILE, json.dumps({"day": _quota_day(), "models": sorted(_exhausted() | {model})}))
    state.audit("speech", "gemini_daily_quota_used", {"model": model})


def gemini_wav(text):
    """Google Gemini TTS (online; the user's choice for Tamil and English, 2026-11-22). Only the reply text is sent."""
    import base64

    from . import strict_local

    strict_local.guard("cloud_speech", "gemini")  # before anything is imported or read: no text leaves the PC
    import httpx

    from .secret_store import get_secret

    key = get_secret("google")
    if not key:
        raise RuntimeError("No Google AI Studio key is stored")
    models = [model for model in GEMINI_TTS_MODELS if model not in _exhausted()]
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": GEMINI_VOICE}}}}}
    response = None
    for model in models:
        response = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=40, trust_env=False)
        if response.status_code == 429 and "PerDay" in response.text:
            _mark_exhausted(model)
            response = None
            continue
        break
    if response is None:
        raise RuntimeError("Gemini's free daily voice quota is used up until it resets")
    if response.status_code != 200:
        raise RuntimeError(f"Gemini TTS HTTP {response.status_code}: {response.text[:160]}")
    part = response.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
    data = base64.b64decode(part["data"])
    import numpy

    if data[:4] == b"RIFF":  # re-encode, so every voice reaches the player in the same mono 16-bit format
        with wave.open(io.BytesIO(data)) as source:
            rate, width, channels = source.getframerate(), source.getsampwidth(), source.getnchannels()
            frames = source.readframes(source.getnframes())
        samples = numpy.frombuffer(frames, "<i2" if width == 2 else "u1").astype("float32")
        samples = samples / 32768.0 if width == 2 else (samples - 128) / 128.0
        if channels > 1:
            samples = samples.reshape(-1, channels).mean(axis=1)
    else:  # raw 16-bit PCM, 24 kHz mono (L16)
        found = re.search(r"rate=(\d+)", part.get("mimeType", ""))
        rate = int(found.group(1)) if found else 24000
        samples = numpy.frombuffer(data, "<i2").astype("float32") / 32768.0
    state.audit("speech", "gemini_tts", {"chars": len(text)})
    return _wav_bytes(samples, rate)


def _legacy_wav(text, language):
    """The old engines: Windows SAPI (English) and eSpeak NG (Tamil)."""
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "reply.wav"
        if language == "ta":
            portable = state.ROOT / "espeak"
            executable = portable / "espeak-ng.exe"
            command = [str(executable), f"--path={portable}"] if executable.is_file() else ["espeak-ng"]
            subprocess.run([*command, "-v", "ta", "-b", "1", "--stdin", "-w", str(target)], input=text.encode("utf-8"),
                           capture_output=True, timeout=30, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                      "$s.SetOutputToWaveFile($env:JARVIS_WAV); $s.Speak([Console]::In.ReadToEnd()); $s.Dispose()")
            subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script], input=text, text=True,
                           encoding="utf-8", capture_output=True, timeout=60, check=True,
                           env={**os.environ, "JARVIS_WAV": str(target)}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return target.read_bytes()


def synthesize(text, language="en", local=False):
    """Speak a reply: returns WAV bytes (mono 16-bit PCM), or b"" when nothing is worth saying.
    local=True uses this PC's voice even when Gemini's is chosen (it starts in ~0.7 s; Gemini's takes ~4 s)."""
    language = "ta" if language == "ta" or (language == "auto" and TAMIL_SCRIPT.search(text or "")) else "en"
    if not local and state.load_settings().get("tamil_voice" if language == "ta" else "english_voice") == "gemini":
        from . import strict_local

        if strict_local.enabled():  # strict local-only mode: this PC's own voice speaks; nothing is sent to Google
            strict_local.audit_block("cloud_speech", "gemini")
            local = True
    if not local and state.load_settings().get("tamil_voice" if language == "ta" else "english_voice") == "gemini":
        spoken = clean_for_speech(text, language, spell_numbers=False)
        if not spoken:
            return b""
        try:
            return gemini_wav(spoken)
        except Exception as error:  # noqa: BLE001 - offline or quota: the local voice still speaks
            state.audit("speech", "gemini_failed_using_local", {"language": language, "error": str(error)[:200]})
    spoken = clean_for_speech(text, language)
    if not spoken:
        return b""
    try:
        with _lock:  # one synthesis at a time: the models are shared and CPU-heavy
            return tamil_wav(spoken) if language == "ta" else english_wav(spoken)
    except Exception as error:  # noqa: BLE001 - a missing model must not silence Jarvis
        state.audit("speech", "fallback", {"language": language, "error": str(error)[:200]})
        return _legacy_wav(spoken, language)


def play(text, language="en"):
    """Speak on this PC's speakers (terminal voice mode)."""
    import winsound

    data = synthesize(text, language)
    if data:
        winsound.PlaySound(data, winsound.SND_MEMORY)


def status():
    return {"recognizer": "large-v3-turbo" if (TURBO_DIR / "model.bin").is_file() else "base",
            "english_voice": "Google Gemini (online)" if state.load_settings().get("english_voice") == "gemini" else
            f"Kokoro {ENGLISH_VOICE}" if (KOKORO_DIR / "kokoro-v1.0.onnx").is_file() else "Windows SAPI",
            "tamil_voice": "Google Gemini (online)" if state.load_settings().get("tamil_voice") == "gemini" else
            "Meta MMS" if (MMS_TAMIL_DIR / "config.json").is_file() else "eSpeak NG"}
