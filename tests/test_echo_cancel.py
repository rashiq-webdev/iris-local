"""Iris's echo canceller for the PC microphone (jarvis_core.echo_cancel): what the PC's speakers play is removed from
the microphone, and the person at the PC still comes through. A simulated room, so the result is the same on every
run: the "microphone" hears the speakers 30 ms late at half level, plus a voice of its own in some stretches."""
import unittest

import numpy as np

from jarvis_core import echo_cancel

RATE, PACKET = 48000, 480


def babble(seconds, seed):
    """Speech-like: voice-band noise in syllable-sized bursts."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    noise = rng.standard_normal(n)
    kernel = np.hanning(48)
    voice = np.convolve(noise, kernel / kernel.sum(), mode="same")      # tame the highs
    voice -= np.convolve(voice, np.ones(240) / 240, mode="same")       # and the lows
    bursts = (np.sin(2 * np.pi * 3.1 * np.arange(n) / RATE + seed) > -0.2).astype(float)
    return voice / np.abs(voice).max() * 0.5 * bursts


class Source:
    def __init__(self, samples):
        self.samples, self.at = samples, 0

    def read(self):
        if self.at >= len(self.samples):
            return None
        chunk = self.samples[self.at:self.at + PACKET]
        self.at += PACKET
        pcm = np.clip(chunk * 32767, -32768, 32767).astype(np.int16)
        return np.stack([pcm, pcm], axis=1), False


def level(samples):
    return 20 * np.log10(np.sqrt(np.mean(np.square(samples.astype("float64") / 32768))) + 1e-12)


@unittest.skipUnless(echo_cancel.available(), "the LiveKit SDK (WebRTC audio processing) isn't installed here")
class EchoCancelTests(unittest.TestCase):
    def run_room(self, near_voice):
        seconds = 8
        far = babble(seconds, 1)
        delay = int(0.03 * RATE)
        echo = np.concatenate([np.zeros(delay), far[:-delay]]) * 0.5
        voice = babble(seconds, 7) * 0.6 * near_voice
        reference, microphone = Source(far), Source(echo + voice)
        canceller = echo_cancel.EchoCancelled(microphone, None, noise_suppression=False)
        canceller.reference = _Interleaved(reference, microphone)
        out = []
        while microphone.at < len(microphone.samples):
            item = canceller.read()
            if item is not None:
                out.append(item[0][:, 0])
        return np.concatenate(out), echo, voice

    def test_the_speakers_are_removed_from_the_microphone(self):
        out, echo, _ = self.run_room(near_voice=np.zeros(8 * RATE))
        settled = slice(3 * RATE, len(out))                              # after the canceller has adapted
        removed = level(np.clip(echo[settled] * 32767, -32768, 32767)) - level(out[settled])
        self.assertGreater(removed, 15, f"only {removed:.1f} dB of echo removed")

    def test_the_person_at_the_pc_still_comes_through(self):
        talk = np.zeros(8 * RATE)
        talk[5 * RATE:7 * RATE] = 1                                      # they speak while the phone's voice plays
        out, _, voice = self.run_room(near_voice=talk)
        window = slice(5 * RATE + RATE // 4, 7 * RATE)
        kept = level(out[window]) - level(np.clip(voice[window] * 32767, -32768, 32767))
        self.assertGreater(kept, -10, f"the near voice dropped {-kept:.1f} dB")

    def test_a_quiet_voice_is_made_louder_without_clipping(self):
        voice = babble(8, 7) * 0.01                                       # someone across the room; no speakers to listen to
        microphone = Source(voice)
        source, out = echo_cancel.EchoCancelled(microphone, None), []
        while microphone.at < len(voice):
            if (item := source.read()) is not None:
                out.append(item[0][:, 0])
        out = np.concatenate(out)
        window = slice(5 * RATE, 7 * RATE)
        raised = level(out[window]) - level(voice[window] * 32767)
        self.assertGreater(raised, 6, f"raised only {raised:.1f} dB")
        self.assertLess(np.abs(out.astype(int)).max(), 32700)

    def test_without_the_sdk_iris_keeps_the_plain_microphone(self):
        from unittest.mock import patch

        with patch.dict("sys.modules", {"livekit": None}):
            self.assertFalse(echo_cancel.available())


class _Interleaved:
    """The reference as the real worker sees it: what the speakers played up to the microphone's current packet."""

    def __init__(self, reference, microphone):
        self.reference, self.microphone = reference, microphone

    def read(self):
        if self.reference.at > self.microphone.at:
            return None
        return self.reference.read()


if __name__ == "__main__":
    unittest.main()
