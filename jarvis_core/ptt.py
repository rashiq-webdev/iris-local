"""PC hold-to-talk (flag `ptt`, off by default): hold a chord to talk, let go to send.

Three pieces, none of which touches an operating system API or a microphone itself:

* `parse_hotkey` / `ChordTracker`: turn physical key events (virtual-key codes, down/up, injected or not) into
  chord down / up / cancel callbacks, and say whether the event must be swallowed. Only the exact chord is ever
  swallowed; injected keys (Iris's own typing, the phone's remote control) are ignored completely.
* `PttController`: the hold-to-talk state machine. Driven by chord_down / chord_up / cancel / tick with injectable
  capture, transcribe and submit callables and a clock. Short taps, over-long holds and too-short clips are
  discarded; a cooldown follows every press; a busy request, the paused or muted flags and Stop are respected.
* `EarlyTranscriber`: the 250 ms pause rule (idea from Freefall's audio/early.py, MIT, github.com/walidboulanouar/freefall,
  rewritten): 30 ms windows, loudness against a running noise floor, transcribe a snapshot once the speaker has
  paused, throw it away if any sound follows, use it at release only if still valid.

The Windows hotkey source is in `input_watch.py`. Nothing here records or stores audio.
"""
import array
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

# --------------------------------------------------------------------------------------------------- hotkey parsing

DEFAULT_HOTKEY = "ctrl+space"

# Generic modifier -> the virtual-key codes (left, right and the generic one) that mean it.
MODIFIER_VKS = {
    "ctrl": (0x11, 0xA2, 0xA3),
    "alt": (0x12, 0xA4, 0xA5),
    "shift": (0x10, 0xA0, 0xA1),
    "win": (0x5B, 0x5C),
}
VK_TO_MODIFIER = {vk: name for name, vks in MODIFIER_VKS.items() for vk in vks}
KEY_NAMES = {"space": 0x20, "tab": 0x09, "enter": 0x0D, "backspace": 0x08, "capslock": 0x14}
ALIASES = {"control": "ctrl", "windows": "win", "super": "win", "meta": "win", "option": "alt", "spacebar": "space"}


def parse_hotkey(text):
    """"ctrl+space" -> (frozenset({"ctrl"}), 0x20). ValueError when it is not a usable chord.

    A chord needs at least one modifier unless it is a function key, so the setting can never turn a plain letter into
    a swallowed key."""
    parts = [ALIASES.get(p.strip().lower(), p.strip().lower()) for p in str(text or "").split("+") if p.strip()]
    if len(parts) < 1 or len(set(parts)) != len(parts):
        raise ValueError("hotkey is empty or repeats a key")
    *mods, key = parts
    for name in mods:
        if name not in MODIFIER_VKS:
            raise ValueError(f"{name!r} is not a modifier (ctrl, alt, shift, win)")
    if key in MODIFIER_VKS:
        raise ValueError("a hotkey needs a key besides modifiers")
    if key in KEY_NAMES:
        vk = KEY_NAMES[key]
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    elif key[:1] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unknown key {key!r}")
    if not mods and not (0x70 <= vk <= 0x87):
        raise ValueError("a hotkey needs a modifier (or be a function key)")
    return frozenset(mods), vk


def hotkey_or_default(text):
    """The parsed chord, or the default one when the setting is not a valid chord."""
    try:
        return parse_hotkey(text)
    except ValueError:
        return parse_hotkey(DEFAULT_HOTKEY)


class ChordTracker:
    """Follows physical key events; `key()` returns True when the event must be swallowed (not passed on).

    `sink` receives "down", "up" or "cancel". `is_down(vk)` (optional) double-checks a modifier at the moment the
    chord key goes down, so a modifier whose key-up the hook missed (Ctrl+Alt+Del, a locked screen) is not held forever.
    Never raises: a hook calls it.
    """

    def __init__(self, hotkey, sink, is_down=None):
        self.modifiers, self.vk = hotkey if isinstance(hotkey, tuple) else hotkey_or_default(hotkey)
        self.sink = sink
        self.is_down = is_down
        self._held = set()          # modifier virtual keys currently down (physical, not injected)
        self.active = False         # the chord is held and a press is in progress
        self._swallow_main = False  # keep eating the chord key (repeats and its release) until it comes up

    def _modifiers_now(self):
        held = {VK_TO_MODIFIER[vk] for vk in self._held}
        if self.is_down is not None:
            held = {name for name in held if any(self._safe_down(vk) for vk in MODIFIER_VKS[name])}
        return held

    def _safe_down(self, vk):
        try:
            return bool(self.is_down(vk))
        except Exception:  # noqa: BLE001
            return True

    def _emit(self, what):
        try:
            self.sink(what)
        except Exception:  # noqa: BLE001 - never raise into the hook
            pass

    def key(self, vk, down, injected=False):
        try:
            return self._key(vk, down, injected)
        except Exception:  # noqa: BLE001
            return False

    def _key(self, vk, down, injected):
        if injected:
            return False
        if vk in VK_TO_MODIFIER:
            if down:
                self._held.add(vk)
            else:
                self._held.discard(vk)
                if self.active and VK_TO_MODIFIER[vk] in self.modifiers and VK_TO_MODIFIER[vk] not in self._modifiers_now():
                    self.active = False  # a modifier let go first: that ends the press
                    self._emit("up")
            return False  # modifiers are never swallowed
        if vk == self.vk:
            if down:
                if self.active or self._swallow_main:
                    return True  # auto-repeat of the held chord
                if self._modifiers_now() == set(self.modifiers):
                    self.active = self._swallow_main = True
                    self._emit("down")
                    return True
                return False  # not exactly the chord: an ordinary key press
            if self.active:
                self.active = self._swallow_main = False
                self._emit("up")
                return True
            if self._swallow_main:
                self._swallow_main = False
                return True
            return False
        if down and self.active:
            self.active = False  # another key joined the chord: this is some other shortcut, not a talk press
            self._emit("cancel")
        return False


# ---------------------------------------------------------------------------------------------------- state machine

IDLE, HOLDING, WORKING = "idle", "holding", "working"


class PttController:
    """One hold-to-talk press at a time. Thread-safe; chord_up blocks for the transcription, so run it off the hook.

    capture_start()  begin recording (open the microphone only now)
    capture_stop()   end recording and return mono 16-bit PCM bytes at `rate` (a 300 ms pre-roll belongs in the capture)
    transcribe(pcm)  text ("" when nothing was said)
    submit(text)     hand the text to Iris as a request
    busy()           a request is running; paused()/muted() the matching flags; interrupt_speech() barge-in (optional)
    on_event(name, detail) is told what happened, never any audio or text.
    """

    def __init__(self, capture_start, capture_stop, transcribe, submit, busy=lambda: False, paused=lambda: False,
                 muted=lambda: False, interrupt_speech=None, on_event=None, now=time.monotonic, rate=16_000,
                 min_hold_s=0.2, max_hold_s=30.0, min_clip_s=0.3, cooldown_s=0.4):
        self.capture_start, self.capture_stop = capture_start, capture_stop
        self.transcribe, self.submit = transcribe, submit
        self.busy, self.paused, self.muted = busy, paused, muted
        self.interrupt_speech, self.on_event, self.now = interrupt_speech, on_event, now
        self.rate = rate
        self.min_hold_s, self.max_hold_s, self.min_clip_s, self.cooldown_s = min_hold_s, max_hold_s, min_clip_s, cooldown_s
        self.state = IDLE
        self._since = 0.0
        self._cooldown_until = float("-inf")
        self._generation = 0   # bumped by stop(): a transcript that finishes afterwards is dropped
        self._lock = threading.Lock()

    def _event(self, name, detail=""):
        if self.on_event:
            try:
                self.on_event(name, detail)
            except Exception:  # noqa: BLE001
                pass
        return name if not detail else f"{name}:{detail}"

    def _end(self):
        self.state = IDLE
        self._cooldown_until = self.now() + self.cooldown_s

    def chord_down(self):
        with self._lock:
            if self.state != IDLE:
                return self._event("ignored", "already " + self.state)
            if self.paused():
                return self._event("ignored", "paused")
            if self.muted():
                return self._event("ignored", "muted")
            if self.busy():
                return self._event("ignored", "busy")
            if self.now() < self._cooldown_until:
                return self._event("ignored", "cooldown")
            generation = self._generation
        if self.interrupt_speech:
            try:
                self.interrupt_speech()  # barge-in: talking over Iris stops the reply first
            except Exception:  # noqa: BLE001
                pass
        try:
            self.capture_start()
        except Exception:  # noqa: BLE001
            return self._event("error", "capture_start")
        with self._lock:
            if generation != self._generation:  # Stop arrived while the microphone was opening
                self._discard_capture()
                return self._event("stopped")
            self.state, self._since = HOLDING, self.now()
        return self._event("started")

    def _discard_capture(self):
        try:
            self.capture_stop()
        except Exception:  # noqa: BLE001
            pass

    def chord_up(self):
        with self._lock:
            if self.state != HOLDING:
                return self._event("ignored", "not holding")
            held = self.now() - self._since
            self.state = WORKING
            generation = self._generation
        try:
            pcm = self.capture_stop()
        except Exception:  # noqa: BLE001
            with self._lock:
                self._end()
            return self._event("error", "capture_stop")
        reason = None
        if held > self.max_hold_s:
            reason = "too_long"
        elif held < self.min_hold_s:
            reason = "tap"
        elif len(pcm or b"") / 2 / self.rate < self.min_clip_s:
            reason = "clip_too_short"
        elif self.paused() or self.muted():
            reason = "paused_or_muted"
        if reason is None:
            try:
                text = (self.transcribe(pcm) or "").strip()
            except Exception:  # noqa: BLE001
                text = None
            if text is None:
                reason = "transcribe_failed"
            elif not text:
                reason = "nothing_heard"
            else:
                with self._lock:
                    if generation != self._generation:
                        reason = "stopped"
                if reason is None:
                    try:
                        self.submit(text)
                    except Exception:  # noqa: BLE001
                        with self._lock:
                            self._end()
                        return self._event("error", "submit")
        with self._lock:
            self._end()
        return self._event("discarded", reason) if reason else self._event("submitted")

    def tick(self):
        """Call about once a second while holding: a press longer than max_hold_s (a stuck key) is dropped."""
        with self._lock:
            if self.state != HOLDING or self.now() - self._since <= self.max_hold_s:
                return None
            self.state = WORKING
        self._discard_capture()
        with self._lock:
            self._end()
        return self._event("discarded", "too_long")

    def cancel(self, reason="cancelled"):
        """Drop the press in progress without transcribing (another key joined the chord)."""
        with self._lock:
            if self.state != HOLDING:
                return self._event("ignored", "not holding")
            self.state = WORKING
        self._discard_capture()
        with self._lock:
            self._end()
        return self._event("discarded", reason)

    def stop(self, reason="stop"):
        """Emergency stop / Stop button: drop a press in progress and any transcript still being made."""
        with self._lock:
            self._generation += 1
            holding = self.state == HOLDING
            if holding:
                self.state = WORKING
        if holding:
            self._discard_capture()
            with self._lock:
                self._end()
        return self._event("stopped", reason)

    def sink(self, what):
        """The ChordTracker sink: "down" / "up" / "cancel"."""
        if what == "down":
            self.chord_down()
        elif what == "up":
            self.chord_up()
        elif what == "cancel":
            self.cancel("other key")


class WorkerSink:
    """Moves chord events off the keyboard hook onto one worker thread, so the hook returns at once."""

    def __init__(self, controller):
        self.controller = controller
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="iris-ptt")

    def __call__(self, what):
        self._pool.submit(self.controller.sink, what)

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)


# ----------------------------------------------------------------------------------------------- early endpointing

WINDOW_MS = 30


def rms_dbfs(window):
    """Level of 16-bit little-endian mono PCM in dB below full scale (-100 for silence or nothing)."""
    samples = array.array("h")
    samples.frombytes(bytes(window[: len(window) // 2 * 2]))
    if not samples:
        return -100.0
    mean_square = sum(s * s for s in samples) / len(samples)
    if mean_square <= 0:
        return -100.0
    return max(-100.0, 20 * math.log10(math.sqrt(mean_square) / 32768))


def early_enabled(settings, stt_is_local):
    """ptt_early_stt only counts for speech-to-text that stays on this PC (a discarded early run is free there)."""
    return bool(settings.get("ptt") and settings.get("ptt_early_stt") and stt_is_local)


class EarlyTranscriber:
    """Watches one recording as it arrives and transcribes it early, after a pause.

    feed(chunk, audio): after appending `chunk` to `audio` (the recording so far, or a function returning it: it is
    copied only when an early run starts). take(): at release, the early text when only quiet followed the snapshot,
    else None (the caller transcribes the whole clip as usual). cancel(): the recording was thrown away.
    `transcribe(pcm) -> str` runs on `executor` (a one-thread pool by default); tests pass a synchronous fake.
    """

    def __init__(self, transcribe, rate=16_000, pause_ms=250, margin_db=12.0, min_db=-45.0, after_margin_db=6.0,
                 after_min_db=-50.0, noise_db=-60.0, executor=None, wait_s=10.0):
        self.transcribe, self.rate, self.pause_ms = transcribe, rate, pause_ms
        self.margin_db, self.min_db = margin_db, min_db
        self.after_margin_db, self.after_min_db = after_margin_db, after_min_db
        self.noise_db, self.wait_s = noise_db, wait_s
        self._executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="iris-early-stt")
        self.started = self.used = self.discarded = 0
        self._reset()

    def _reset(self):
        self._heard = False
        self._silent = 0      # samples of quiet since the last voiced window
        self._future = None
        self._valid = False   # only quiet audio arrived after the snapshot
        self._rest = b""

    @property
    def _window_bytes(self):
        return max(2, int(self.rate * WINDOW_MS / 1000) * 2)

    def _level(self, window):
        """"voice", "sound" (under the voice threshold but above the room) or "quiet"."""
        db = rms_dbfs(window)
        if db > max(self.min_db, self.noise_db + self.margin_db):
            return "voice"
        sound = db > max(self.after_min_db, self.noise_db + self.after_margin_db)
        # Before any voice the floor follows the room freely; after it only quiet moves it, so a soft last word
        # cannot lift the floor over itself.
        if not self._heard or not sound:
            self.noise_db = 0.95 * self.noise_db + 0.05 * db
        return "sound" if sound else "quiet"

    def feed(self, chunk, audio):
        data = self._rest + bytes(chunk)
        step = self._window_bytes
        whole = len(data) - len(data) % step
        self._rest = data[whole:]
        for i in range(0, whole, step):
            level = self._level(data[i:i + step])
            if level == "quiet" or (level == "sound" and not self._heard):
                self._silent += step // 2
                continue
            if level == "voice":
                self._heard = True
            self._silent = 0
            if self._future is not None and self._valid:
                self._valid = False  # they went on talking, maybe softly: the early text is incomplete
                self.discarded += 1
        if (self._heard and self._silent * 1000 >= self.pause_ms * self.rate and not self._valid
                and (self._future is None or self._future.done())):
            self._start(audio() if callable(audio) else bytes(audio))

    def _start(self, pcm):
        self._valid = True
        self.started += 1
        self._future = self._executor.submit(self.transcribe, pcm)

    def take(self):
        """The early text when it covers everything that was said, else None (also when the early run failed)."""
        future, valid = self._future, self._valid
        self._future, self._valid = None, False
        if future is None:
            return None
        if not valid:
            future.cancel()
            return None
        try:
            text = future.result(timeout=self.wait_s)
        except Exception:  # noqa: BLE001
            return None
        if not (text or "").strip():
            return None
        self.used += 1
        return text

    def cancel(self):
        if self._future is not None:
            self._future.cancel()
        self._future, self._valid = None, False
