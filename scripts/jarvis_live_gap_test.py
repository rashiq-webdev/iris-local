"""Headless Jarvis Live check for silences inside one reply (between the opening clause and the next sentences).

Run with the LiveKit venv. Prints the reply's loud/quiet stretches: a natural pause between sentences is ~0.1-0.3 s;
a longer one means the caller heard Jarvis stop and wait for the next sentence's speech."""
import asyncio
import json
import os
import sys
import time

import numpy as np
from livekit import rtc

sys.path.insert(0, os.path.dirname(__file__))
from jarvis_live_bargein_test import DATA, LOUD, call, speech  # noqa: E402

QUESTION = sys.argv[1] if len(sys.argv) > 1 else "Tell me a long story about a friendly dragon."
GAP = 0.35  # quieter than LOUD for longer than this inside a reply counts as a gap


async def main():
    token = open(os.path.join(DATA, "local-hud-token"), encoding="utf-8").read().strip()
    desk = call("/session", {"token": token})["session"]
    question = speech(QUESTION, desk)
    session = call("/live/session", {}, desk)
    room = rtc.Room()
    frames = []

    async def listen(track):
        async for event in rtc.AudioStream(track, sample_rate=48000, num_channels=1):
            samples = np.frombuffer(event.frame.data, dtype="<i2")
            frames.append((time.monotonic(), float(np.sqrt(np.mean(samples.astype(float) ** 2))) if samples.size else 0.0))

    @room.on("track_subscribed")
    def on_track(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.ensure_future(listen(track))

    await room.connect(session["url"], session["token"])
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
    for i in range(0, len(question), step):
        chunk = question[i:i + step]
        await source.capture_frame(rtc.AudioFrame(np.pad(chunk, (0, step - len(chunk))).tobytes(), 48000, 1, step))
    end = time.monotonic() + 25
    while time.monotonic() < end:
        await source.capture_frame(rtc.AudioFrame(silence, 48000, 1, step))
    loud = [t for t, rms in frames if rms > LOUD]
    if not loud:
        print(json.dumps({"reply": None}))
        await room.disconnect()
        return
    gaps, previous = [], loud[0]
    for t in loud[1:]:
        if t - previous > GAP:
            gaps.append({"at_s": round(previous - loud[0], 2), "gap_s": round(t - previous, 2)})
        previous = t
    print(json.dumps({"reply_s": round(loud[-1] - loud[0], 2), "gaps_over_0.35_s": gaps}))
    await room.disconnect()


asyncio.run(main())
