"""Phone screen on the PC (Jarvis Connect C8): the server only relays.

- The phone starts it (Android asks for screen-capture consent every session) and sends H.264 frames over its own
  WebSocket; Jarvis Desktop on this PC is the only viewer. Nothing is stored.
- One stream per phone, one viewer. A viewer that joins, or falls behind (its queue of QUEUE_MAX frames is full),
  gets nothing until the phone's next keyframe, which is asked for at once: a stale keyframe followed by current
  frames would decode as garbage.
- Control (taps, swipes, Back/Home from the PC) needs the device's "phone.control" grant AND the phone's own switch
  (sent in its hello), only from Jarvis Desktop on this PC, never while Jarvis is paused; it ends with the stream.
- Whatever is on the phone's screen is shown (including notification contents C6 would redact); windows an app
  marks secure arrive black, and nothing works around that.
"""
import asyncio
import time

FRAME_MAX = 2 * 1024 * 1024
QUEUE_MAX = 30
INPUT_KINDS = {"tap", "swipe", "back", "home", "recents"}


class Stream:
    def __init__(self, device_id, phone_send, control_allowed):
        self.device_id = device_id
        self.phone_send = phone_send          # async callable(dict): a command to the phone
        self.control_allowed = control_allowed  # the phone's own switch (from its hello)
        self.viewer = None                    # asyncio.Queue of (header, payload)
        self.waiting_key = True
        self.started = time.time()
        self.frames = 0
        self.size = (0, 0)
        self.codec = ""


_streams = {}


def streams():
    return {d: {"since": s.started, "frames": s.frames, "width": s.size[0], "height": s.size[1], "codec": s.codec,
                "control": s.control_allowed, "watched": s.viewer is not None} for d, s in _streams.items()}


def get(device_id):
    return _streams.get(device_id)


def open_stream(device_id, phone_send, control_allowed):
    """A phone starts mirroring (replacing an older stream of the same phone)."""
    stream = Stream(device_id, phone_send, bool(control_allowed))
    _streams[device_id] = stream
    return stream


def close_stream(stream):
    if _streams.get(stream.device_id) is stream:
        del _streams[stream.device_id]
    if stream.viewer is not None:
        try:
            stream.viewer.put_nowait(None)  # tells the viewer the stream ended
        except asyncio.QueueFull:
            pass


async def frame_from_phone(stream, header, payload):
    """Pass a frame on to the viewer, keeping the decoder consistent (keyframe first after a gap)."""
    if len(payload) > FRAME_MAX:
        return
    stream.frames += 1
    if header.get("key"):
        stream.size = (int(header.get("w", 0)), int(header.get("h", 0)))
        stream.codec = str(header.get("codec", ""))[:20]
    queue = stream.viewer
    if queue is None:
        return
    if stream.waiting_key and not header.get("key"):
        return
    try:
        queue.put_nowait((header, payload))
        stream.waiting_key = False
    except asyncio.QueueFull:
        # The PC's viewer fell behind: drop until a fresh keyframe, and ask for one now.
        stream.waiting_key = True
        while not queue.empty():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        await stream.phone_send({"type": "key"})


async def attach_viewer(stream):
    """Jarvis Desktop starts watching: a fresh keyframe is asked for, nothing is shown until it arrives."""
    queue = asyncio.Queue(maxsize=QUEUE_MAX)
    stream.viewer = queue
    stream.waiting_key = True
    await stream.phone_send({"type": "key"})
    return queue


def detach_viewer(stream, queue):
    if stream.viewer is queue:
        stream.viewer = None


def clean_input(message):
    """A control message from the viewer, checked: positions 0..1, known kinds only. None if invalid."""
    if not isinstance(message, dict) or message.get("type") not in INPUT_KINDS:
        return None
    kind = message["type"]
    out = {"type": kind}
    try:
        if kind == "tap":
            out.update(x=min(max(float(message["x"]), 0.0), 1.0), y=min(max(float(message["y"]), 0.0), 1.0))
        elif kind == "swipe":
            for key in ("x1", "y1", "x2", "y2"):
                out[key] = min(max(float(message[key]), 0.0), 1.0)
            out["ms"] = int(min(max(int(message.get("ms", 300)), 50), 2000))
    except (KeyError, TypeError, ValueError):
        return None
    return out
