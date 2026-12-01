"""Headless Jarvis Live barge-in test: ask for something long, interrupt while Jarvis is talking, time the stop.

Run with the LiveKit venv. Same-PC only; no microphone. The caller doesn't play Jarvis's audio, so there is no echo:
this measures the pipeline (VAD on the interruption -> playout stops -> the new answer), not a room.
"""
import asyncio
import json
import os
import sys
import time
import urllib.request

import numpy as np
from livekit import rtc

BASE = "http://127.0.0.1:8765/api/v1"
DATA = os.path.join(os.environ["LOCALAPPDATA"], "OpenJarvisLocal")
FIRST = sys.argv[1] if len(sys.argv) > 1 else "Tell me a long story about a friendly dragon."
SECOND = sys.argv[2] if len(sys.argv) > 2 else "Wait. What time is it?"
INTERRUPT_AFTER = float(sys.argv[3]) if len(sys.argv) > 3 else 1.5  # seconds of Jarvis talking before we interrupt
WARM = "What day is it today?"
LOUD = 300  # RMS of 16-bit samples: above this the agent is talking
QUIET_FOR = 0.3  # this long below LOUD counts as stopped


def call(path, body=None, bearer=None, raw=False, data=None, query=""):
    headers = {"Authorization": "Bearer " + bearer} if bearer else {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path + query, data=data, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=120) as r:
        payload = r.read()
        return payload if raw else json.loads(payload or b"{}")


def speech(text, desk):
    pcm24 = np.frombuffer(call("/live/tts", {"text": text, "lang": "en"}, desk, raw=True), dtype="<i2")
    return np.repeat(pcm24, 2)  # 24 kHz -> 48 kHz


async def main():
    token = open(os.path.join(DATA, "local-hud-token"), encoding="utf-8").read().strip()
    desk = call("/session", {"token": token})["session"]
    first, second = speech(FIRST, desk), speech(SECOND, desk)
    session = call("/live/session", {}, desk)
    room = rtc.Room()
    frames = []  # (monotonic, rms, samples) of everything Jarvis sends

    async def listen(track):
        async for event in rtc.AudioStream(track, sample_rate=48000, num_channels=1):
            samples = np.frombuffer(event.frame.data, dtype="<i2")
            rms = float(np.sqrt(np.mean(samples.astype(float) ** 2))) if samples.size else 0.0
            frames.append((time.monotonic(), rms, samples.copy()))

    @room.on("track_subscribed")
    def on_track(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.ensure_future(listen(track))

    await room.connect(session["url"], session["token"])
    # A small queue, like a live microphone: with the default 1 s queue the idle silence this caller feeds sits ahead
    # of what it says, so its speech really started ~1 s after it was queued (2026-12-01 measurement artifact).
    source = rtc.AudioSource(48000, 1, queue_size_ms=100)
    await room.local_participant.publish_track(rtc.LocalAudioTrack.create_audio_track("mic", source),
                                              rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
    for _ in range(100):
        if any(p.identity.startswith("agent") for p in room.remote_participants.values()):
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(3.0)
    step = 480
    silence = np.zeros(step, dtype="<i2").tobytes()

    async def say(pcm):
        source.clear_queue()  # drop queued idle silence: speech starts now
        started = time.monotonic()
        for i in range(0, len(pcm), step):
            chunk = pcm[i:i + step]
            if len(chunk) < step:
                chunk = np.pad(chunk, (0, step - len(chunk)))
            await source.capture_frame(rtc.AudioFrame(chunk.tobytes(), 48000, 1, step))
        await source.wait_for_playout()
        return started, max(time.monotonic(), started + len(pcm) / 48000)  # see jarvis_live_call_test.py

    async def idle_until(predicate, limit):
        deadline = time.monotonic() + limit
        while not predicate() and time.monotonic() < deadline:
            await source.capture_frame(rtc.AudioFrame(silence, 48000, 1, step))

    def first_loud(after):
        return next((t for t, rms, _ in frames if t > after and rms > LOUD), None)

    # livekit-agents ignores interruptions during the first 3 s of the agent's FIRST reply in a call (echo-
    # cancellation warm-up, aec_warmup_duration). A short exchange first, so this measures the normal case.
    _, warm_end = await say(speech(WARM, desk))
    await idle_until(lambda: first_loud(warm_end) is not None, 30)
    heard_from = first_loud(warm_end)
    await idle_until(lambda: heard_from is None or (time.monotonic() > heard_from + 1 and all(
        rms <= LOUD for t, rms, _ in frames if t > time.monotonic() - 0.6)), 20)
    _, first_end = await say(first)
    await idle_until(lambda: first_loud(first_end) is not None, 30)
    talking_from = first_loud(first_end)
    result = {"first_reply_after_s": round(talking_from - first_end, 2) if talking_from else None}
    if talking_from is None:
        print(json.dumps(result, indent=2))
        await room.disconnect()
        return
    await idle_until(lambda: time.monotonic() >= talking_from + INTERRUPT_AFTER, INTERRUPT_AFTER + 1)
    interrupt_start, interrupt_end = await say(second)

    def stopped_at():
        """First moment after the interruption began from which Jarvis stayed quiet for QUIET_FOR."""
        quiet_since = None
        for t, rms, _ in frames:
            if t < interrupt_start:
                continue
            if rms > LOUD:
                quiet_since = None
            elif quiet_since is None:
                quiet_since = t
            elif t - quiet_since >= QUIET_FOR:
                return quiet_since
        return None

    await idle_until(lambda: stopped_at() is not None, 15)
    stop = stopped_at()
    result["interrupt_speech_s"] = round(interrupt_end - interrupt_start, 2)
    result["still_talking_when_interrupting"] = any(rms > LOUD for t, rms, _ in frames
                                                    if interrupt_start <= t <= interrupt_start + 0.2)
    result["stop_after_interrupt_start_s"] = round(stop - interrupt_start, 2) if stop else None
    # Same-PC clock as the agent's log marks ("event=interrupted monotonic_s=..."), to line the two sides up.
    result["caller_monotonic"] = {"interrupt_start": round(interrupt_start, 3), "stopped": round(stop, 3) if stop else None}
    if stop:
        await idle_until(lambda: first_loud(max(stop, interrupt_end)) is not None, 30)
        answer_at = first_loud(max(stop, interrupt_end))
        result["new_answer_after_interrupt_end_s"] = round(answer_at - interrupt_end, 2) if answer_at else None
        if answer_at:
            await idle_until(lambda: time.monotonic() >= answer_at + 5, 6)
            audio = np.concatenate([s for t, _, s in frames if t >= answer_at]) if frames else np.zeros(0, "<i2")
            pcm16 = audio[::3].astype("<i2").tobytes()
            heard = call("/live/stt", bearer=desk, data=pcm16, query="?lang=en") if len(pcm16) > 3200 else {}
            result["new_answer_heard"] = heard.get("text", "")[:200]
    print(json.dumps(result, indent=2))
    await room.disconnect()


asyncio.run(main())
