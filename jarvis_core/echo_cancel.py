"""Echo cancellation for the PC microphone (owner, 2026-12-02: "add echo cancellation built into Jarvis").

With the PC microphone and Talk through PC on together, the PC's microphone hears the phone's voice coming out of the
PC's speakers and sends it back to the phone. This PC's audio driver doesn't cancel it (measured: Windows' call mode
didn't lower it), so Iris does: what the speakers play (the Windows render loopback, jarvis_core.audio_worker) is the
reference, and WebRTC's echo canceller (AEC3, from the LiveKit SDK's AudioProcessingModule) removes it from the
microphone, in 10 ms frames, inside the disposable microphone worker.

Best effort: without the SDK or the loopback, the microphone is sent as before (unchanged).
"""
import numpy as np

RATE = 48000
FRAME = RATE // 100   # WebRTC audio processing takes exactly 10 ms per call
DELAY_MS = 40         # starting hint for render -> microphone delay; AEC3 measures the real one itself


def available():
    try:
        from livekit import rtc

        return hasattr(rtc, "AudioProcessingModule")
    except Exception:  # noqa: BLE001 - not installed / native library missing
        return False


def _mono(pcm):
    """(n, 2) int16 -> (n,) int16, the average of both channels (the engine gives stereo even for mono mics)."""
    return ((pcm[:, 0].astype(np.int32) + pcm[:, 1].astype(np.int32)) // 2).astype(np.int16)


class EchoCancelled:
    """A capture source like Microphone (read() -> (pcm int16 (n, 2), discontinuity) or None) whose audio has the
    PC's own speaker output removed. `reference` is a render-loopback source with the same read(), or None (no speakers to
    listen to). gain: a quiet or far voice is raised to a normal loudness (a voice at -50 dB came out at -25; 2026-12-28)."""

    def __init__(self, microphone, reference, noise_suppression=True, gain=True):
        from livekit import rtc

        self.rtc = rtc
        self.microphone, self.reference = microphone, reference
        self.apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=noise_suppression,
                                             high_pass_filter=True, auto_gain_control=gain)
        self.apm.set_stream_delay_ms(DELAY_MS)
        self.near = np.zeros(0, dtype=np.int16)
        self.far = np.zeros(0, dtype=np.int16)
        self.cut = False

    def _frame(self, samples):
        return self.rtc.AudioFrame(samples.tobytes(), RATE, 1, FRAME)

    def _feed_reference(self):
        """Everything the speakers played since the last call, to the canceller (as the far end)."""
        while self.reference is not None and (item := self.reference.read()) is not None:
            self.far = np.concatenate([self.far, _mono(item[0])])
        while len(self.far) >= FRAME:
            self.apm.process_reverse_stream(self._frame(self.far[:FRAME]))
            self.far = self.far[FRAME:]

    def read(self):
        self._feed_reference()
        item = self.microphone.read()
        if item is None:
            return None
        pcm, discontinuity = item
        self.cut = self.cut or discontinuity
        self.near = np.concatenate([self.near, _mono(pcm)])
        done = []
        while len(self.near) >= FRAME:
            frame = self._frame(self.near[:FRAME])
            self.near = self.near[FRAME:]
            self.apm.process_stream(frame)           # in place: echo (and steady noise) removed
            done.append(np.frombuffer(frame.data, dtype=np.int16).copy())
        if not done:
            return None
        mono = np.concatenate(done)
        cut, self.cut = self.cut, False
        return np.repeat(mono[:, None], 2, axis=1), cut
