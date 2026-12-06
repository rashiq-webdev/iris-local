"""What the phone's live view measured about itself, kept in memory for the PC's owner (opt-in, this PC reads it).

The installed Android build has no WebView inspection, so the phone page cannot be read with the debug tools. Instead, when the
page is opened with `?stats=1`, it sends one small text message a second over its own video WebSocket (the one that is already
signed in, authorised for screen.view and closed when the grant goes): `cstats <json>`. The server keeps the last few minutes
here, labelled with the route the connection arrived on, and `GET /api/v1/diag/client-stats` (this PC only) returns them.

Safety: only a socket opened with `stats=1` is listened to; a report is at most 2 KB; only the numeric fields below are kept (everything
else is dropped, strings never survive); numbers are clamped; one report a second per socket; 300 reports at most; nothing is written
to disk; the data is numbers about frames and timing, never pixels, text or names.
"""
from collections import deque
import ipaddress
import json
import threading
import time

MAX_BYTES = 2048
MAX_REPORTS = 300
MIN_GAP = 0.9  # seconds between reports from one socket
# field -> (lowest, highest); anything not listed is dropped
FIELDS = {
    "fps": (0, 240), "decode_p50": (0, 5000), "decode_p95": (0, 5000), "submitted": (0, 10**9), "decoded": (0, 10**9),
    "queue": (0, 10_000), "width": (0, 16_384), "height": (0, 16_384), "rtt_p50": (0, 60_000), "rtt_p95": (0, 60_000),
    "rtt_lost": (0, 10**6), "rtt_sent": (0, 10**6), "kbps": (0, 10**7), "key_requests": (0, 10**6),
}
PROBE_MAX = 20  # input-to-pixel latencies (ms) from the automatic probe, per report
_lock = threading.Lock()
_reports = deque(maxlen=MAX_REPORTS)
_last_by_socket = {}


def route_of(host):
    """Which kind of path a connection came in on, from the address the PC saw: this PC, the home network, Tailscale (100.64.0.0/10),
    the owner's WireGuard (10.77.0.0/16), another private network, or other."""
    try:
        address = ipaddress.ip_address((host or "").split("%")[0])
    except ValueError:
        return "unknown"
    if address.is_loopback:
        return "this-pc"
    if address in ipaddress.ip_network("100.64.0.0/10"):
        return "tailscale"
    if address in ipaddress.ip_network("10.77.0.0/16"):
        return "wireguard"
    if address.is_private:
        return "lan" if address in ipaddress.ip_network("192.168.0.0/16") else "private"
    return "other"


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        return None
    return round(min(high, max(low, float(value))), 2)


def clean(raw):
    """The report reduced to the allowed numeric fields, or None when it is not acceptable."""
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8", "replace")
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_BYTES:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    out = {}
    for name, (low, high) in FIELDS.items():
        value = _number(data.get(name), low, high)
        if value is not None:
            out[name] = value
    probe = data.get("probe")
    if isinstance(probe, list):
        out["probe_ms"] = [value for value in (_number(item, 0, 60_000) for item in probe[:PROBE_MAX]) if value is not None]
    return out or None


def add(socket_id, raw, host, engine="", profile="", now=None):
    """Keep one report from a socket that asked for stats. False when it was refused (too big, malformed, too soon)."""
    now = time.monotonic() if now is None else now
    report = clean(raw)
    if report is None:
        return False
    with _lock:
        if now - _last_by_socket.get(socket_id, -10.0) < MIN_GAP:
            return False
        _last_by_socket[socket_id] = now
        if len(_last_by_socket) > 64:
            for stale in sorted(_last_by_socket, key=_last_by_socket.get)[:32]:
                _last_by_socket.pop(stale, None)
        report.update(route=route_of(host), engine=str(engine)[:12], profile=str(profile)[:12], at=round(time.time(), 1))
        _reports.append(report)
    return True


def forget(socket_id):
    with _lock:
        _last_by_socket.pop(socket_id, None)


def snapshot():
    with _lock:
        return list(_reports)


def clear():
    with _lock:
        _reports.clear()
        _last_by_socket.clear()


def pong(raw):
    """The reply to a `cping <number>` (the page's round-trip probe): the same number back, nothing else."""
    try:
        value = float(str(raw).strip())
    except ValueError:
        return None
    if value != value or abs(value) > 1e12:
        return None
    return json.dumps({"type": "pong", "t": value})
