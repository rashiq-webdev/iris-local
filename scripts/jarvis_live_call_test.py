"""Headless Jarvis Live call test: speak a question into a fresh room, time the agent's first reply audio.
Run with the LiveKit venv. No microphone; nothing recorded beyond a temp WAV of the reply for this test."""
import asyncio
import json
import os
import sys
import time
import urllib.request
import wave

import numpy as np
from livekit import rtc

BASE = "http://127.0.0.1:8765/api/v1"
DATA = os.path.join(os.environ["LOCALAPPDATA"], "OpenJarvisLocal")
QUESTION = sys.argv[1] if len(sys.argv) > 1 else "What time is it?"
LANG = sys.argv[2] if len(sys.argv) > 2 else "en"  # "ta": the question is spoken in Tamil
# Optional third argument: a 16-bit WAV of REAL speech (any rate, mono or stereo) spoken instead of Jarvis's own voice,
# e.g.  python jarvis_live_call_test.py "" ta my_tamil_question.wav   (synthetic Tamil is not what a person says)
WAV = sys.argv[3] if len(sys.argv) > 3 else ""


def resample(samples, source, target):
    """Band-limited polyphase resampling (scipy), int16 in and out. The old np.repeat(x, 2) (sample repetition) adds
    imaging noise above 12 kHz; speech recognition measured the same with it, but a real caller's audio is not that."""
    from math import gcd

    if source == target:
        return samples
    divisor = gcd(source, target)
    up, down = target // divisor, source // divisor
    try:
        from scipy.signal import resample_poly

        out = resample_poly(samples.astype(np.float64), up, down)
    except ImportError:  # the LiveKit venv has numpy only
        if max(up, down) > 8:  # odd rates (44.1 kHz...): plain interpolation, fine for a test
            positions = np.arange(0, len(samples), source / target)
            out = np.interp(positions, np.arange(len(samples)), samples.astype(np.float64))
        else:  # zero-stuff, windowed-sinc low-pass at the lower Nyquist, keep every `down`-th sample
            taps = 20 * max(up, down) + 1
            n = np.arange(taps) - taps // 2
            h = np.sinc(n / max(up, down)) / max(up, down) * np.hamming(taps) * up
            stuffed = np.zeros(len(samples) * up)
            stuffed[::up] = samples
            out = np.convolve(stuffed, h)[taps // 2:taps // 2 + len(stuffed)][::down]
    return np.clip(np.rint(out), -32768, 32767).astype("<i2")


def read_wav(path):
    with wave.open(path, "rb") as source:
        if source.getsampwidth() != 2:
            raise SystemExit("Use a 16-bit WAV file.")
        data = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
        if source.getnchannels() > 1:
            data = data.reshape(-1, source.getnchannels()).mean(axis=1).astype("<i2")
        return data, source.getframerate()


def call(path, body=None, bearer=None, raw=False, data=None, query=""):
    headers = {"Authorization": "Bearer " + bearer} if bearer else {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path + query, data=data, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=120) as r:
        payload = r.read()
        return payload if raw else json.loads(payload or b"{}")


async def main():
    token = open(os.path.join(DATA, "local-hud-token"), encoding="utf-8").read().strip()
    desk = call("/session", {"token": token})["session"]
    if WAV:
        recorded, rate = read_wav(WAV)
        pcm48 = resample(recorded, rate, 48000)
    else:
        pcm24 = np.frombuffer(call("/live/tts", {"text": QUESTION, "lang": LANG}, desk, raw=True), dtype="<i2")
        pcm48 = resample(pcm24, 24000, 48000)
    session = call("/live/session", {}, desk)
    room = rtc.Room()
    first_audio = asyncio.get_running_loop().create_future()
    reply = []
    speaking = {"since": None}

    async def listen(track):
        stream = rtc.AudioStream(track, sample_rate=48000, num_channels=1)
        async for event in stream:
            samples = np.frombuffer(event.frame.data, dtype="<i2")
            # Only Jarvis's answer counts: the greeting it says on joining plays before the question.
            asking = speaking["since"] is not None
            if asking and not first_audio.done() and samples.size and \
                    np.sqrt(np.mean(samples.astype(float) ** 2)) > 300:
                first_audio.set_result(time.monotonic())
            if first_audio.done():
                reply.append(samples.copy())

    @room.on("track_subscribed")
    def on_track(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.ensure_future(listen(track))

    t0 = time.monotonic()
    await room.connect(session["url"], session["token"])
    connected = time.monotonic()
    source = rtc.AudioSource(48000, 1)
    await room.local_participant.publish_track(rtc.LocalAudioTrack.create_audio_track("mic", source),
                                              rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
    # Wait for the agent to join, then speak.
    for _ in range(100):
        if any(p.identity.startswith("agent") for p in room.remote_participants.values()):
            break
        await asyncio.sleep(0.1)
    agent_joined = time.monotonic()
    await asyncio.sleep(4.0)  # let the agent subscribe to our audio first, and its greeting finish
    step = 480  # 10 ms at 48 kHz
    spoke_start = time.monotonic()
    speaking["since"] = spoke_start
    for i in range(0, len(pcm48), step):
        chunk = pcm48[i:i + step]
        if len(chunk) < step:
            chunk = np.pad(chunk, (0, step - len(chunk)))
        await source.capture_frame(rtc.AudioFrame(chunk.tobytes(), 48000, 1, step))
    await source.wait_for_playout()
    # wait_for_playout() returns once the frames are handed to WebRTC, not once they have been sent: WebRTC sends in
    # real time, so the question really ends len/rate after the first frame (2026-11-30: lined up on the shared
    # clock, the old mark was ~1 s early and the agent's VAD saw the end within 10 ms of start + length).
    spoke_end = max(time.monotonic(), spoke_start + len(pcm48) / 48000)
    silence = np.zeros(step, dtype="<i2").tobytes()
    deadline = spoke_end + 30
    while not first_audio.done() and time.monotonic() < deadline:
        await source.capture_frame(rtc.AudioFrame(silence, 48000, 1, step))
    result = {"connect_s": round(connected - t0, 2), "agent_join_s": round(agent_joined - connected, 2),
              "question_s": round(len(pcm48) / 48000, 2)}
    if first_audio.done():
        result["speech_end_to_first_reply_audio_s"] = round(first_audio.result() - spoke_end, 2)
        # Same-PC clock as the agent's "monotonic_s" log marks, to line the two sides up.
        result["caller_monotonic"] = {"speech_sent": round(spoke_end, 3), "speech_started": round(spoke_start, 3),
                                      "first_reply_audio": round(first_audio.result(), 3)}
        end = time.monotonic() + 6
        while time.monotonic() < end:
            await source.capture_frame(rtc.AudioFrame(silence, 48000, 1, step))
        audio = np.concatenate(reply) if reply else np.zeros(0, dtype="<i2")
        pcm16 = resample(audio, 48000, 16000).tobytes()  # 48 kHz -> 16 kHz (filtered) for Jarvis's recognizer
        heard = call("/live/stt", bearer=desk, data=pcm16, query="?lang=" + LANG) if len(pcm16) > 3200 else {}
        result["reply_heard_back"] = heard.get("text", "")[:200]
    else:
        result["speech_end_to_first_reply_audio_s"] = None
    print(json.dumps(result, indent=2))
    await room.disconnect()


asyncio.run(main())
