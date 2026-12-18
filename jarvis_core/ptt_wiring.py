"""Hold-to-talk wiring (flag `ptt`, off by default): microphone capture, speech-to-text, submit and the HUD indicator.

`ptt.py` holds the state machine and the chord hook; this module connects them to the real parts, each injectable so
the tests use fakes and never open an audio device:

* `MicCapture`: 16 kHz mono 16-bit PCM from the default input, on the same `sounddevice` stack as `local_speech.py`
  (no new dependency). The device is opened in `start()` (chord down) and closed in `stop()` (chord up, Stop, pause,
  mute, error). Nothing listens between presses. There is NO pre-roll: a 300 ms ring would need the microphone open
  before the key goes down, which the "never listens otherwise" rule forbids (see docs/voice/HOLD_TO_TALK.md).
* `PttRuntime`: builds the controller, polls while holding (pause / mute / capture error / stuck key release the
  device within `POLL_S`), runs `ptt_early_stt` (only for local speech-to-text), hands the transcript to `submit` on its
  own thread, and publishes the mic indicator to the guide store (`guide.STORE.set_mic`).

Transcript text is never logged or audited here; only lengths and event names are.
"""
import threading

from . import ptt

RATE = 16_000
POLL_S = 0.1
MAX_BYTES = 31 * RATE * 2  # a little over the controller's 30 s max hold


def default_open_stream(rate, deliver):
    """A started-on-demand sounddevice stream (int16 mono). `deliver(bytes)` gets every block. Only called on a real press."""
    import sounddevice

    def callback(indata, frames, time_info, status):  # noqa: ARG001
        deliver(bytes(indata))

    return sounddevice.RawInputStream(samplerate=rate, channels=1, dtype="int16", callback=callback)


class MicCapture:
    """capture_start() / capture_stop() for `PttController`. The microphone is open only between the two."""

    def __init__(self, open_stream=default_open_stream, rate=RATE, max_bytes=MAX_BYTES, on_chunk=None):
        self.open_stream, self.rate, self.max_bytes, self.on_chunk = open_stream, rate, max_bytes, on_chunk
        self._stream = None
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self.failed = False

    @property
    def is_open(self):
        return self._stream is not None

    def _deliver(self, chunk):
        try:
            with self._lock:
                if self._stream is None:
                    return
                room = self.max_bytes - len(self._buffer)
                if room > 0:
                    self._buffer += chunk[:room]
            if self.on_chunk:
                self.on_chunk(chunk, self.snapshot)
        except Exception:  # noqa: BLE001 - never raise into the audio thread
            self.failed = True

    def snapshot(self):
        with self._lock:
            return bytes(self._buffer)

    def start(self):
        if self._stream is not None:
            return
        self._buffer = bytearray()
        self.failed = False
        stream = self.open_stream(self.rate, self._deliver)
        try:
            self._stream = stream
            stream.start()
        except Exception:
            self._release()
            raise

    def _release(self):
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is not None:
            for step in ("stop", "close"):
                try:
                    getattr(stream, step)()
                except Exception:  # noqa: BLE001 - keep closing
                    pass

    def stop(self):
        """Close the device at once and return everything recorded."""
        self._release()
        with self._lock:
            data, self._buffer = bytes(self._buffer), bytearray()
        return data


class PttRuntime:
    def __init__(self, stt, submit, *, store, capture=None, early=False, busy=lambda: False, paused=lambda: False,
                 muted=lambda: False, interrupt_speech=None, now=None, audit=None, spawn=None, early_executor=None, **controller_options):
        """stt(pcm) -> (text, language), always on this PC. submit(text, language) hands the request over (a request on
        the voice channel). `early`: ptt_early_stt already checked with `ptt.early_enabled`. `spawn(fn)` runs submit
        off the key worker (a thread by default)."""
        self.stt, self.submit_fn, self.store, self.audit = stt, submit, store, audit
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True, name="iris-ptt-submit").start())
        self._paused, self._muted = paused, muted
        self._language = "auto"
        self.early = ptt.EarlyTranscriber(lambda pcm: self._stt(pcm)[0], executor=early_executor) if early else None
        self.capture = capture or MicCapture()
        if self.early is not None:
            self.capture.on_chunk = self.early.feed
        options = dict(controller_options)
        if now is not None:
            options["now"] = now
        self.controller = ptt.PttController(
            self.capture.start, self._capture_stop, self._transcribe, self._submit, busy=busy, paused=paused,
            muted=muted, interrupt_speech=interrupt_speech, on_event=self._on_event, **options)
        self.sink = ptt.WorkerSink(self.controller)
        self._wake = threading.Event()
        self._closed = threading.Event()
        self._poller = None

    # ------------------------------------------------------------------------------------------ controller callbacks
    def _stt(self, pcm):
        text, language = self.stt(pcm)
        self._language = language or "auto"
        return text, language

    def _capture_stop(self):
        data = self.capture.stop()          # device closed here, before anything else
        self.store.set_mic("transcribing")  # "listening" ends now: the microphone is off
        return data

    def _transcribe(self, pcm):
        if self.early is not None:
            text = self.early.take()
            if text:
                return text
        return self._stt(pcm)[0]

    def _submit(self, text):
        language = self._language
        if self.audit:
            self.audit("ptt", "submitted", {"chars": len(text)})  # never the words
        self.spawn(lambda: self.submit_fn(text, language))

    def _on_event(self, name, detail=""):
        if name == "started":
            self.store.set_mic("listening")
            self._start_poller()
        elif name == "submitted":
            self.store.set_mic("done")
        elif name in ("discarded", "error", "stopped"):
            self.store.set_mic("off")
            if self.early is not None:
                self.early.cancel()
        if self.audit and name != "submitted":
            self.audit("ptt", name, {"reason": detail})

    # ----------------------------------------------------------------------------------------------- holding watch
    def poll(self):
        """One check while a press is held: pause, mute, a capture error or a stuck key release the microphone now."""
        if self.controller.state != ptt.HOLDING:
            return False
        if self._paused() or self._muted():
            self.controller.cancel("paused_or_muted")
        elif self.capture.failed:
            self.controller.cancel("capture_error")
        else:
            self.controller.tick()
        return self.controller.state == ptt.HOLDING

    def _start_poller(self):
        if self._poller is not None and self._poller.is_alive():
            return

        def loop():
            while not self._closed.is_set() and self.poll():
                self._closed.wait(POLL_S)

        self._poller = threading.Thread(target=loop, daemon=True, name="iris-ptt-poll")
        self._poller.start()

    def stop(self, reason="stop"):
        """Stop button / emergency stop: release the microphone and drop any transcript still being made."""
        self.controller.stop(reason)
        if self.capture.is_open:
            self.capture.stop()
        self.store.set_mic("off")

    def close(self):
        self._closed.set()
        self.sink.close()
        self.stop("closed")


_runtime = None


def stop(reason="stop"):
    """Called by the emergency stop; a no-op when hold-to-talk is off."""
    runtime = _runtime
    if runtime is not None:
        try:
            runtime.stop(reason)
        except Exception:  # noqa: BLE001
            pass


def start(settings, *, stt, submit, busy, store=None, audit=None, stt_is_local=True, input_watch_start=None,
          paused=None, muted=None, interrupt_speech=None):
    """Build the runtime and install the chord when the `ptt` flag is on; None (and nothing installed) otherwise.

    `input_watch_start(ptt_sink=...)` is `input_watch.start`; it returns the Watcher, or None when the hook failed."""
    global _runtime
    if not settings.get("ptt"):
        return None
    from . import guide, state

    runtime = PttRuntime(
        stt, submit, store=store or guide.STORE, early=ptt.early_enabled(settings, stt_is_local), busy=busy,
        paused=paused or state.paused, muted=muted or state.microphone_muted, interrupt_speech=interrupt_speech,
        audit=audit or state.audit)
    if input_watch_start is None:
        from . import input_watch

        input_watch_start = input_watch.start
    if input_watch_start(ptt_sink=runtime.sink) is None:
        runtime.close()
        return None
    _runtime = runtime
    return runtime
