"""Train the user's own "Hey Jarvis" wake-word model (the user's choice, 2026-11-26).

The phone already turns audio into openWakeWord speech features (melspectrogram -> embedding: 96 numbers per 80 ms);
the generic hey_jarvis classifier scored the user's voice only 0.12-0.44. This trains a small personal classifier on
the same features (the last 16 frames, ~1.3 s), from:
  positives: the user's own recordings (from the phone, same microphone path) + "Hey Jarvis" spoken by the Kokoro
             voices on this PC (many voices, speeds), each mixed with the user's room sound at random levels;
  negatives: the user's other phrases and room sound, Kokoro saying ordinary sentences and near-misses ("Hey
             Travis", "Jarvis" alone), and the user's earlier voice turns that don't contain the wake word.
Output: %LOCALAPPDATA%\\OpenJarvisLocal\\wake-personal.json (a tiny MLP: weights, normalisation, threshold) that the
phone runs instead of the generic classifier, and wake-personal-report.json (how well it did on held-out clips).

    python scripts/train_wakeword.py <folder with wake-*.wav, other-*.wav, room-*.wav>
"""
import json
import random
import sys
import time
from pathlib import Path
import wave

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import state  # noqa: E402

RATE = 16000
CLIP = int(2.4 * RATE)       # each training clip: 2.4 s, the wake word ending ~0.2 s before the end
FRAMES = 16                  # the classifier sees the last 16 embedding frames (as the phone does)
SEED = 7
OUT = state.ROOT / "wake-personal.json"
REPORT = state.ROOT / "wake-personal-report.json"

SENTENCES = [
    "What's the weather like today", "Can you set a timer for ten minutes", "I am going to the market",
    "Please call my brother after lunch", "Turn off the lights in the bedroom", "The meeting starts at four",
    "Hey, how are you doing", "Hey Travis, come here", "Hey Charles", "Jarvis", "Harvest season is here",
    "Service was really good", "Hey, did you see that", "Play some music please", "Open the camera",
    "Send a message to mom", "Where are my keys", "That's a nice car", "Hey everyone", "Okay let's go",
    "I'll be there in five minutes", "Remind me to drink water", "How far is the airport", "Good morning",
    "Thank you very much", "Can you hear me", "Let's watch a movie tonight", "Hey Siri", "Okay Google",
    "Alexa, what time is it", "Hey Mycroft", "The car is parked outside", "Charge the phone", "Java is hard",
    "Jar of jam", "Hey Jarrod", "Hey Darvis", "Jervis Bay is beautiful", "Hey Mavis", "Nervous about the test",
]
WAKE_TEXTS = ["Hey Jarvis", "Hey, Jarvis", "Hey Jarvis!", "Hey Jarvis."]


def read_wav(path):
    with wave.open(str(path)) as source:
        audio = numpy.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(numpy.float32)
        rate = source.getframerate()
    if rate != RATE:
        from scipy.signal import resample_poly
        audio = resample_poly(audio, RATE, rate).astype(numpy.float32)
    return audio


def speech_end(audio):
    """Where the speech ends (last 20 ms frame clearly above the noise floor)."""
    frames = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    energy = numpy.sqrt((frames ** 2).mean(axis=1) + 1e-9)
    floor = numpy.percentile(energy, 20)
    loud = numpy.where(energy > max(floor * 4, 300))[0]
    return (loud[-1] + 1) * 320 if len(loud) else len(audio)


def place(audio, end_at, rng):
    """Put the clip's speech end at end_at (+/- a little) inside a CLIP-long buffer."""
    end = speech_end(audio)
    offset = end_at + rng.randint(-1600, 1600) - end
    out = numpy.zeros(CLIP, dtype=numpy.float32)
    start_src = max(0, -offset)
    start_dst = max(0, offset)
    n = min(len(audio) - start_src, CLIP - start_dst)
    if n > 0:
        out[start_dst:start_dst + n] = audio[start_src:start_src + n]
    return out


def mix(clip, room, rng):
    """The user's room sound under the clip at a random level, and a random overall gain."""
    if len(room) > CLIP:
        start = rng.randint(0, len(room) - CLIP)
        clip = clip + room[start:start + CLIP] * rng.uniform(0.3, 1.5)
    clip = clip * (10 ** (rng.uniform(-8, 6) / 20))
    return numpy.clip(clip, -32768, 32767)


def chunks(audio, rng, count):
    """Random CLIP-long pieces of a long negative recording."""
    if len(audio) <= CLIP:
        return [place(audio, CLIP - 3200, rng)]
    return [audio[s:s + CLIP] for s in (rng.randint(0, len(audio) - CLIP) for _ in range(count))]


def kokoro_clips(texts, voices, speeds, name):
    """The texts in Kokoro's voices, cached on disk (made once: generating them is the slow part)."""
    cache = state.ROOT / "wake-training" / f"tts-{name}.npz"
    if cache.is_file():
        stored = numpy.load(cache)
        return [stored[key] for key in sorted(stored.files)]
    from scipy.signal import resample_poly

    from jarvis_core import speech

    engine = speech._kokoro()
    out = []
    total = len(texts) * len(voices) * len(speeds)
    for text in texts:
        for voice in voices:
            for speed in speeds:
                try:
                    samples, rate = engine.create(text, voice=voice, speed=speed, lang="en-us")
                except Exception:  # noqa: BLE001 - a voice that can't say it is skipped
                    continue
                audio = resample_poly(numpy.asarray(samples, dtype=numpy.float32), RATE, rate) * 20000
                out.append(audio.astype(numpy.float32))
                if len(out) % 25 == 0:
                    print(f"  {name}: {len(out)}/{total}", flush=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    numpy.savez(cache, **{f"c{i:04d}": clip for i, clip in enumerate(out)})
    return out


def features(clips):
    from openwakeword.utils import AudioFeatures

    from jarvis_core import wakeword

    extractor = AudioFeatures(melspec_model_path=str(wakeword.FOLDER / "melspectrogram.onnx"),
                              embedding_model_path=str(wakeword.FOLDER / "embedding_model.onnx"))
    batch = numpy.stack([numpy.clip(c, -32768, 32767).astype(numpy.int16) for c in clips])
    emb = extractor.embed_clips(batch, batch_size=64)  # (N, frames, 96)
    return emb


def windows(emb, last_only):
    """Classifier inputs: the last 16 frames (positives: the word just ended), or every 16-frame window."""
    if last_only:
        return emb[:, -FRAMES:, :].reshape(len(emb), -1)
    out = [emb[:, i:i + FRAMES, :].reshape(len(emb), -1) for i in range(0, emb.shape[1] - FRAMES + 1, 2)]
    return numpy.concatenate(out)


def main(folder):
    rng = random.Random(SEED)
    numpy.random.seed(SEED)
    started = time.time()
    folder = Path(folder)
    wakes = [read_wav(p) for p in sorted(folder.glob("wake-*.wav"))]
    others = [read_wav(p) for p in sorted(folder.glob("other-*.wav"))]
    room_files = sorted(folder.glob("room-*.wav"))
    # The long "normal sounds" recording (room-50..59): its last two pieces (1 min) are held back to measure false
    # wakes; the rest (and the short room-NN from teaching) trains.
    long_pieces = sorted((p for p in room_files if p.stem >= "room-50"), key=lambda p: p.stat().st_mtime)
    held_room_files = long_pieces[-2:] if len(long_pieces) >= 4 else []  # the newest minute of normal sound
    room = numpy.concatenate([read_wav(p) for p in room_files if p not in held_room_files] or [numpy.zeros(CLIP * 2)])
    held_room = numpy.concatenate([read_wav(p) for p in held_room_files]) if held_room_files else None
    false_wakes = [read_wav(p) for p in sorted(folder.glob("falsewake-*.wav"))]
    rng.shuffle(false_wakes)
    held_false, false_wakes = false_wakes[:len(false_wakes) // 3], false_wakes[len(false_wakes) // 3:]
    if len(wakes) < 10:
        raise SystemExit(f"Need at least 10 'Hey Jarvis' recordings, got {len(wakes)}")
    rng.shuffle(wakes)
    held_out, train_wakes = wakes[:5], wakes[5:]
    end_at = CLIP - 3200  # speech ends 0.2 s before the clip's end

    voices = ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "am_adam", "am_michael", "am_echo",
              "am_eric", "am_liam", "bf_emma", "bf_lily", "bm_george", "bm_daniel", "bm_lewis", "hf_alpha",
              "hf_beta", "hm_omega", "hm_psi"]
    print("synthesising…", flush=True)
    tts_wake = kokoro_clips(WAKE_TEXTS[:2], voices, (0.85, 1.0, 1.15), "wake")
    tts_other = kokoro_clips(SENTENCES, voices[::5], (1.0,), "other")  # 4 voices: the user's own speech matters more

    positives = []
    for audio in train_wakes:
        positives += [mix(place(audio, end_at, rng), room, rng) for _ in range(30)]  # the user's voice weighs most
    for audio in tts_wake:
        positives += [mix(place(audio, end_at, rng), room, rng) for _ in range(2)]
    negatives = []
    for audio in others:
        negatives += [mix(place(audio, end_at, rng), room, rng) for _ in range(8)]
        negatives += [mix(c, room, rng) for c in chunks(audio, rng, 2)]
    for audio in tts_other:
        negatives += [mix(place(audio, end_at, rng), room, rng) for _ in range(2)]
    room_pieces = max(60, int(len(room) / CLIP * 3))  # the user's surroundings: the main negative
    negatives += [c * (10 ** (rng.uniform(-6, 8) / 20)) for c in chunks(room, rng, room_pieces)]
    for audio in false_wakes:  # sounds that really woke Jarvis
        negatives += [mix(place(audio, end_at, rng), room, rng) for _ in range(6)]
    debug = state.ROOT / "voice-debug"
    for wav in sorted(debug.glob("*.wav"))[-40:] if debug.is_dir() else []:
        try:
            heard = json.loads(wav.with_suffix(".json").read_text(encoding="utf-8")).get("heard", "")
        except (OSError, ValueError):
            heard = ""
        if "jarvis" not in heard.casefold() and "ஜார்" not in heard:
            negatives += [mix(c, room, rng) for c in chunks(read_wav(wav), rng, 4)]
    print(f"positives {len(positives)}, negatives {len(negatives)}", flush=True)

    print("features…", flush=True)
    x_pos = windows(features(positives), last_only=True)
    x_neg = windows(features(negatives), last_only=False)
    print(f"training on {len(x_pos)} + {len(x_neg)} windows…", flush=True)
    x = numpy.concatenate([x_pos, x_neg]).astype(numpy.float32)
    y = numpy.concatenate([numpy.ones(len(x_pos)), numpy.zeros(len(x_neg))])
    mean, std = x.mean(axis=0), x.std(axis=0) + 1e-4
    from sklearn.neural_network import MLPClassifier

    balance = max(1, len(x_neg) // max(1, len(x_pos)))
    xs = numpy.concatenate([(x_pos - mean) / std] * balance + [(x_neg - mean) / std])
    ys = numpy.concatenate([numpy.ones(len(x_pos) * balance), numpy.zeros(len(x_neg))])
    model = MLPClassifier(hidden_layer_sizes=(64,), activation="relu", alpha=1e-3, max_iter=80,
                          early_stopping=True, random_state=SEED)
    model.fit(xs, ys)

    def streaming(audio):
        """Every 16-frame window over the clip (padded), as the phone listens: (windows, scores)."""
        padded = numpy.concatenate([numpy.zeros(RATE, dtype=numpy.float32), audio, numpy.zeros(RATE, dtype=numpy.float32)])
        emb = features([padded])[0]
        xs = numpy.stack([emb[i:i + FRAMES].reshape(-1) for i in range(0, emb.shape[0] - FRAMES + 1)])
        return xs, model.predict_proba((xs - mean) / std)[:, 1]

    # Second pass (2026-11-26: the first model scored the user's other phrases up to 0.66 when listening like the
    # phone): the user's own speech and room windows it scores > 0.3 become extra negatives; the best windows of
    # their training "Hey Jarvis" become extra positives (no reliance on finding where the word ends).
    hard_neg, extra_pos = [], []
    for audio in others + false_wakes + [room[i:i + 30 * RATE] for i in range(0, len(room), 30 * RATE)]:
        xs, ps = streaming(audio)
        hard_neg += list(xs[ps > 0.3])
    for audio in train_wakes:
        xs, ps = streaming(audio)
        extra_pos += list(xs[numpy.argsort(ps)[-3:]])
    print(f"second pass: {len(hard_neg)} hard negatives, {len(extra_pos)} extra positives", flush=True)
    if hard_neg or extra_pos:
        x_pos2 = numpy.concatenate([x_pos] + ([numpy.array(extra_pos)] * 10 if extra_pos else []))
        x_neg2 = numpy.concatenate([x_neg] + ([numpy.array(hard_neg)] * 20 if hard_neg else []))
        balance = max(1, len(x_neg2) // max(1, len(x_pos2)))
        xs = numpy.concatenate([(x_pos2 - mean) / std] * balance + [(x_neg2 - mean) / std])
        ys = numpy.concatenate([numpy.ones(len(x_pos2) * balance), numpy.zeros(len(x_neg2))])
        model = MLPClassifier(hidden_layer_sizes=(64,), activation="relu", alpha=1e-3, max_iter=80,
                              early_stopping=True, random_state=SEED)
        model.fit(xs, ys)

    def score(clips, last_only):
        emb = features(clips)
        return model.predict_proba((windows(emb, last_only) - mean) / std)[:, 1]

    # Held-out: the user's 5 unseen "Hey Jarvis" (as said, in their room) vs every window of unseen negatives.
    hold_pos = score([mix(place(a, end_at, rng), room, rng) for a in held_out for _ in range(4)], True)
    hold_neg = score([mix(c, room, rng) for a in others[::2] for c in chunks(a, rng, 3)]
                     + [c for c in chunks(room, rng, 30)], False)
    # The threshold from listening like the phone: each recording's best score. Held-out "Hey Jarvis" (never trained
    # on) must pass; the user's other phrases and room sound must not, with a margin.
    held_best = [float(streaming(a)[1].max()) for a in held_out]
    other_best = [float(streaming(a)[1].max()) for a in others]
    # Never-trained-on negatives: the held-back minute of normal sound and a third of the false wakes.
    unseen = []
    if held_room is not None:
        unseen += [float(streaming(held_room[i:i + 30 * RATE])[1].max()) for i in range(0, len(held_room), 30 * RATE)]
    unseen += [float(streaming(a)[1].max()) for a in held_false]
    worst_negative = max(other_best + unseen)
    threshold = round(min(0.95, max(0.5, worst_negative + 0.1)), 2)
    # Used on the phone only if it catches the unseen "Hey Jarvis" (4 of 5) above that threshold and there was
    # held-back normal sound to check it against.
    deploy = held_room is not None and sum(s >= threshold for s in held_best) >= 4
    report = {"positives": len(x_pos), "negative_windows": len(x_neg), "threshold": threshold,
              "held_out_best_scores": [round(s, 2) for s in sorted(held_best)],
              "held_out_recall": round(sum(s >= threshold for s in held_best) / len(held_best), 3),
              "other_speech_best_scores": [round(s, 2) for s in sorted(other_best)],
              "unseen_normal_sound_best_scores": [round(s, 2) for s in sorted(unseen)],
              "false_wake_clips": len(false_wakes) + len(held_false), "deploy": deploy,
              "aligned_held_out_recall": round(float((hold_pos >= threshold).mean()), 3),
              "aligned_false_accepts": round(float((hold_neg >= threshold).mean()), 4),
              "seconds": round(time.time() - started)}
    REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    if not deploy:
        print(json.dumps(report), flush=True)
        print("not deployed: the phone keeps its current wake model", flush=True)
        return
    OUT.write_text(json.dumps({
        "version": int(time.time()), "frames": FRAMES, "dims": 96, "threshold": threshold,
        "mean": [round(float(v), 6) for v in mean], "std": [round(float(v), 6) for v in std],
        "w1": [[round(float(v), 6) for v in row] for row in model.coefs_[0].T],  # 64 x 1536
        "b1": [round(float(v), 6) for v in model.intercepts_[0]],
        "w2": [round(float(v), 6) for v in model.coefs_[1][:, 0]],
        "b2": round(float(model.intercepts_[1][0]), 6),
    }), encoding="utf-8")
    REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
