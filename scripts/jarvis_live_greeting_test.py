"""Headless Jarvis Live check: Jarvis speaks first. Times agent-joined -> first greeting audio and transcribes it.

Run with the LiveKit venv. Same-PC only; no microphone."""
import asyncio
import json
import os
import sys
import time

import numpy as np
from livekit import rtc

sys.path.insert(0, os.path.dirname(__file__))
from jarvis_live_bargein_test import DATA, LOUD, call  # noqa: E402


async def main():
    token = open(os.path.join(DATA, "local-hud-token"), encoding="utf-8").read().strip()
    desk = call("/session", {"token": token})["session"]
    session = call("/live/session", {}, desk)
    room = rtc.Room()
    frames = []

    async def listen(track):
        async for event in rtc.AudioStream(track, sample_rate=48000, num_channels=1):
            samples = np.frombuffer(event.frame.data, dtype="<i2")
            rms = float(np.sqrt(np.mean(samples.astype(float) ** 2))) if samples.size else 0.0
            frames.append((time.monotonic(), rms, samples.copy()))

    @room.on("track_subscribed")
    def on_track(track, publication, participant):
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.ensure_future(listen(track))

    started = time.monotonic()
    await room.connect(session["url"], session["token"])
    source = rtc.AudioSource(48000, 1, queue_size_ms=100)
    await room.local_participant.publish_track(rtc.LocalAudioTrack.create_audio_track("mic", source),
                                              rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
    joined = None
    silence = np.zeros(480, dtype="<i2").tobytes()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if joined is None and any(p.identity.startswith("agent") for p in room.remote_participants.values()):
            joined = time.monotonic()
        await source.capture_frame(rtc.AudioFrame(silence, 48000, 1, 480))
    loud = [t for t, rms, _ in frames if rms > LOUD]
    result = {"connect_to_agent_s": round(joined - started, 2) if joined else None,
              "agent_to_greeting_s": round(loud[0] - joined, 2) if loud and joined else None}
    if loud:
        audio = np.concatenate([s for t, _, s in frames if t >= loud[0]])
        pcm16 = audio[::3].astype("<i2").tobytes()
        result["greeting_heard"] = call("/live/stt", bearer=desk, data=pcm16, query="?lang=en").get("text", "")[:120]
    print(json.dumps(result))
    await room.disconnect()


asyncio.run(main())
