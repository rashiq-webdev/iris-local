"""The PC's screen on the phone: snapshots, the live view and remote control

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import anyio
import json
import time
from collections import deque
from jarvis_core import state
from starlette.responses import StreamingResponse
from starlette.responses import JSONResponse
from starlette.responses import Response
from starlette.websockets import WebSocketDisconnect
import voice_call_server as srv
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME


def secure_view_ok(connection):
    """May this connection be shown the lock screen or a Windows permission prompt (UAC) in place of the normal screen?
    The same gates as GET /api/v1/screen/secure: the owner's setting and the installed SYSTEM helper, a paired device with
    BOTH its screen.view and screen.secure grants (or Jarvis on this PC), and Jarvis not paused. View only. Windows draws
    these on a protected desktop that normal capture cannot see: without this the live view just went blank (2026-12-18)."""
    if state.paused():
        return False
    who = web.caller(connection)
    if who.unpaired or not (who.device or who.this_pc):
        return False
    from jarvis_core import app_devices, secure_screen

    if who.device and not (app_devices.allowed(who.device, "screen.view") and app_devices.allowed(who.device, "screen.secure")):
        return False
    return secure_screen.enabled() and secure_screen.available()


def secure_jpeg():
    """One picture of the protected desktop from the SYSTEM helper, or None (busy, not locked any more, not answering)."""
    from jarvis_core import secure_screen

    result = secure_screen.request_shot(timeout=8.0)
    return result["jpeg"] if result.get("ok") else None


def picture_size(jpeg):
    """(width, height) of a JPEG, or (0, 0) when it cannot be read. The tile viewer needs the real size on its FIRST message to
    make its canvas: a view opened while a UAC prompt was already up got 0 x 0 and never drew anything (owner 2026-12-19)."""
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(jpeg)) as picture:
            return int(picture.width), int(picture.height)
    except Exception:  # noqa: BLE001 - an unreadable picture is sent as before
        return 0, 0


_SECURE_PAUSE = 0.8  # the helper answers about one picture a second (secure_screen.MIN_GAP)


async def screen(request):
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "screen.view")  # Jarvis Connect C1: device grants
    if refused:
        return refused
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused."}, status_code=409)
    from jarvis_core.tools_misc import capture_jpeg

    if srv.pc_locked():
        return JSONResponse({"error": "The PC is locked. Sign in on the PC (for example with AnyDesk) to see "
                                      "the screen again."}, status_code=423)
    live_view = request.query_params.get("live") == "1"
    quality = request.query_params.get("q", "")
    max_side = {"low": 960, "high": 1600}.get(quality, 1280) if live_view else 1600
    try:
        jpeg = await anyio.to_thread.run_sync(
            lambda: capture_jpeg(max_side, quality=55 if live_view else 82))
    except Exception as error:  # noqa: BLE001 - show the reason on the phone
        return JSONResponse({"error": f"Screen capture failed: {error}"}, status_code=500)
    now = time.monotonic()
    if not live_view or now - srv._screen_watch.get("audited", 0) > 60:
        # Live viewing is logged once a minute, not on every frame.
        srv._screen_watch["audited"] = now
        state.audit("voice_call", "screen_live" if live_view else "screen_viewed", {})
        srv.record_step("done", "live screen view on your phone" if live_view else "screen snapshot sent to your phone")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


async def screen_stream(request):
    """AnyDesk-style live view: one long response of JPEG frames (MJPEG), up to ~12 a second, with the mouse
    pointer drawn in; frames are only sent when the screen changed. Ends after 15 minutes, on pause or lock."""
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "screen.view")  # Jarvis Connect C1: device grants
    if refused:
        return refused
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused."}, status_code=409)
    if srv.pc_locked() and not secure_view_ok(request):
        return JSONResponse({"error": "The PC is locked. Sign in on the PC first."}, status_code=423)
    from jarvis_core import remote_screen, sessions

    from jarvis_core import app_devices

    who = web.caller(request)
    max_side = {"low": 960, "high": 1600}.get(request.query_params.get("q", ""), 1280)
    quality = {"low": 45, "high": 70}.get(request.query_params.get("q", ""), 58)
    state.audit("voice_call", "screen_stream", {"quality": request.query_params.get("q", "") or "balanced"})
    srv.record_step("done", "live screen view on your phone")

    def grab(changed_only):
        if sessions.delegate(sessions.SCREEN):  # the other Windows account is on screen: its helper captures
            return sessions.remote_frame(max_side, quality, changed_only)
        return remote_screen.frame(max_side, quality, changed_only)

    async def frames():
        started = last_check = time.monotonic()
        last_sent = 0.0
        while True:  # no time limit: it ends when the viewer leaves, the PC is paused or viewing is switched off
            if await request.is_disconnected() or state.paused():
                break
            if srv.pc_locked():  # the lock screen or a permission prompt: the helper's pictures, if allowed
                if not secure_view_ok(request):
                    break
                picture = await anyio.to_thread.run_sync(secure_jpeg)
                last_sent = 0.0   # the first normal frame afterwards is sent whole
                if picture:
                    yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(picture)).encode()
                           + b"\r\n\r\n" + picture + b"\r\n")
                await anyio.sleep(_SECURE_PAUSE)
                continue
            if time.monotonic() - last_check > 2:
                last_check = time.monotonic()
                if who.device and not app_devices.allowed(who.device, "screen.view"):
                    break  # revoked, or the grant taken away: stop at once
            tick = time.monotonic()
            try:
                # Always one frame every 2 s, so the picture never looks frozen; otherwise only changes.
                jpeg = await anyio.to_thread.run_sync(grab, tick - last_sent < 2.0)
            except Exception:  # noqa: BLE001 - a missed frame; try again shortly
                jpeg = None
                await anyio.sleep(0.5)
            if jpeg:
                last_sent = tick
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode()
                       + b"\r\n\r\n" + jpeg + b"\r\n")
            await anyio.sleep(max(0.0, 0.08 - (time.monotonic() - tick)))  # at most ~12 frames a second

    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


async def screen_ws(websocket):
    """The live view over a WebSocket (2026-11-26): changed tiles only, each message acknowledged by the phone
    (at most two in flight, so no backlog builds up on a slow link), size/quality adapted to how fast the acks
    come back. Ends after 15 minutes, on pause or lock (close code 4000 + reason)."""
    from starlette.websockets import WebSocketDisconnect

    from jarvis_core import remote_screen, sessions

    if not web.authorized(websocket):
        token = websocket.cookies.get("jarvis_call", "")
        state.audit("voice_call", "screen_ws_refused", {
            "cookie": bool(token), "cookie_valid": bool(token and srv._sessions.get(token, 0) > time.time()),
            "device": bool(websocket.headers.get("x-jarvis-device")),
            "login_header": bool(websocket.headers.get("tailscale-user-login"))})
        await websocket.close(code=4401)
        return
    if web.capability_refused(websocket, "screen.view") is not None:  # Jarvis Connect C1: device grants
        # Accept first, then close with the code: refused before accepting, the browser only sees a network error
        # and can't tell the person why (found on the phone, 2026-11-28).
        await websocket.accept()
        await websocket.close(code=4403, reason="This device isn't allowed to see the PC screen.")
        return
    await websocket.accept()
    if state.paused() or (srv.pc_locked() and not secure_view_ok(websocket)):
        await websocket.close(code=4000, reason=f"{ASSISTANT_NAME} is paused." if state.paused()
                              else "The PC is locked. Sign in on the PC first.")
        return
    from jarvis_core import app_devices

    who = web.caller(websocket)
    best = {"high": 0, "low": 4}.get(websocket.query_params.get("q", ""), 1)
    stream = remote_screen.TileStream(best)
    state.audit("voice_call", "screen_stream", {"quality": websocket.query_params.get("q", "") or "balanced",
                                                "kind": "tiles"})
    srv.record_step("done", "live screen view on your phone")
    inflight = deque()        # (send time, sharpening?) of unacknowledged messages
    lag = {"avg": 0.15, "good_since": time.monotonic()}
    closed = anyio.Event()

    async def receive():
        try:
            while True:
                message = await websocket.receive_text()
                if message == "ack" and inflight:
                    sent, sharp = inflight.popleft()
                    if not sharp:  # big sharpening pieces are slow by nature: only changes measure the link
                        lag["avg"] = lag["avg"] * 0.7 + (time.monotonic() - sent) * 0.3
                elif message == "full":
                    stream.previous = None
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            closed.set()

    mode = {"secure": False}

    def grab():
        if mode["secure"]:  # the lock screen or a permission prompt: the SYSTEM helper's whole pictures
            picture = secure_jpeg()
            stream.previous = None   # the first normal frame afterwards is sent whole
            if not picture:
                return None
            width, height = picture_size(picture)  # the phone sizes its canvas from this: 0 x 0 shows nothing on a fresh connection
            return {"w": width, "h": height, "full": True, "level": stream.level, "sharp": False, "secure": True,
                    "tiles": [[0, 0, width, height, len(picture)]]}, picture  # "secure": the phone sends taps the signed way
        if sessions.delegate(sessions.SCREEN):  # the other Windows account: its helper sends whole pictures
            side, quality = stream.LEVELS[stream.level]
            jpeg = sessions.remote_frame(side, quality, True)
            if not jpeg:
                return None
            return {"w": 0, "h": 0, "full": True, "level": stream.level, "sharp": False,
                    "tiles": [[0, 0, 0, 0, len(jpeg)]]}, jpeg
        return stream.encode(remote_screen.shot())

    async def send():
        started = time.monotonic()
        last_sent = 0.0
        reason = "Live view stopped."
        last_beat = 0.0
        while not closed.is_set():
            now = time.monotonic()
            locked = (not state.paused()) and srv.pc_locked()
            if state.paused() or (locked and not secure_view_ok(websocket)):
                reason = f"{ASSISTANT_NAME} is paused." if state.paused() else "The PC got locked."
                break
            mode["secure"] = bool(locked)
            if now - last_beat > 2:  # Privacy Mode lasts while someone watches (C4)
                last_beat = now
                if who.device and not app_devices.allowed(who.device, "screen.view"):
                    reason = "This device isn't allowed to see the PC screen any more."
                    break
                from jarvis_core import privacy_mode

                await anyio.to_thread.run_sync(privacy_mode.heartbeat)
            # Adapt: slow acks -> a smaller, rougher picture; quick for 4 s -> a step back up.
            if lag["avg"] > 0.6 and stream.level < len(stream.LEVELS) - 1:
                stream.set_level(stream.level + 1); lag["avg"] = 0.3; lag["good_since"] = now
            elif lag["avg"] > 0.25:
                lag["good_since"] = now
            elif now - lag["good_since"] > 4 and stream.level > stream.best:
                stream.set_level(stream.level - 1); lag["good_since"] = now
            if len(inflight) >= 2:
                if inflight and now - inflight[0][0] > 10:  # an ack got lost: don't stall forever
                    inflight.clear()
                await anyio.sleep(0.01)
                continue
            tick = time.monotonic()
            try:
                message = await anyio.to_thread.run_sync(grab)
            except Exception:  # noqa: BLE001 - a missed frame; try again shortly
                message = None
                await anyio.sleep(0.5)
            if message is None and tick - last_sent > 2.0:
                message = ({"w": 0, "h": 0, "full": False, "level": stream.level, "sharp": False, "tiles": []},
                           b"")  # alive
            if message is not None:
                header, payload = message
                header["lag"] = round(lag["avg"] * 1000)
                inflight.append((time.monotonic(), bool(header.get("sharp"))))
                last_sent = tick
                try:
                    await websocket.send_bytes(remote_screen.pack(header, payload))
                except (WebSocketDisconnect, RuntimeError):
                    break
            await anyio.sleep(_SECURE_PAUSE if mode["secure"] else max(0.0, 0.066 - (time.monotonic() - tick)))  # ~15 a second
        return reason

    async with anyio.create_task_group() as group:
        group.start_soon(receive)
        reason = await send()
        group.cancel_scope.cancel()
    try:
        await websocket.close(code=4000, reason=reason)
    except RuntimeError:
        pass


TILES = 4010  # close code: use the tile stream instead (the other Windows account, too many viewers, no encoder)
_VIDEO_STATS_INTERVAL = 2.0
# Unacknowledged frames this old count as lost: capture resumes with a keyframe. 10 s turned a viewer that dropped a
# frame without acking it into ~3 frames per 10 s (owner's phone: 17 frames in 41 s, 2026-12-01).
_LOST_ACK_SECONDS = 2.0
# A viewer that has not acknowledged ONE frame after this many resets (about 6 s of frames) cannot play the video:
# owner's phone 2026-12-08, frames out, no ack ever, a blank feed for good. It gets the tile stream instead.
_NEVER_ACKED_RESETS = 3
_VIDEO_WRITE_TIMEOUT = 5.0


def _video_ack_window(settings, requested, starting_profile="balanced"):
    configured = settings.get("video_ack_window")
    if type(configured) is not int or not 1 <= configured <= 12:
        configured = 6 if starting_profile == "smooth" else 3
    if requested is None or not requested.isdecimal():
        return configured
    try:
        override = int(requested)
    except ValueError:
        return configured
    return override if 1 <= override <= 12 else configured


def _video_ladder(requested):
    """Profiles this viewer can use, starting with the selected quality."""
    from jarvis_core.video_stream import LADDER, PROFILES

    chosen = "high" if requested == "sharp" else requested
    if chosen not in PROFILES:
        chosen = "balanced"
    if chosen == "smooth":
        return ("smooth", "low", "saver")
    return LADDER[LADDER.index(chosen):]


async def _close_quietly(websocket, code, reason):
    """Close a viewer's socket; it may already be gone (the phone's "Stop feed" left a traceback in the log, 2026-12-01)."""
    try:
        await websocket.close(code=code, reason=reason)
    except (WebSocketDisconnect, RuntimeError):
        pass


def _fallback(session):
    """Why a native worker was replaced by the Python one (empty when it was not); always a short string."""
    reason = getattr(session, "fallback_reason", "")
    return reason[:160] if isinstance(reason, str) else ""


def _backend(session):
    """Which video worker serves a session ("python" or "rust"); anything else (a test double) reads as "python"."""
    backend = getattr(session, "backend", "python")
    return backend if backend in ("python", "rust") else "python"


async def screen_video(websocket):
    """Remote desktop v2 (Jarvis Connect C3): the screen as H.264 video, decoded by the viewer with WebCodecs.

    Same rules as the tile stream (screen_ws): sign-in, the device's screen.view grant (checked again every two
    seconds: removing a device or its grant ends the stream at once), pause and lock end it, 15 minutes at most.
    The viewer acknowledges each frame when it reaches its decoder. Capture waits when the session's ACK window
    is full. The default is six frames for sessions starting on Smooth and three for all others. A slow link
    steps the profile down and a quick one steps back up to the viewer's choice. Capture and encoding run in a
    child process (video_stream.VideoSession). Closes with 4010 when the viewer should use the tile stream instead."""
    from starlette.websockets import WebSocketDisconnect

    from jarvis_core import app_devices, privacy_mode, remote_screen, sessions, video_stream

    if not web.authorized(websocket):
        await websocket.close(code=4401)
        return
    if web.capability_refused(websocket, "screen.view") is not None:
        # Accept first, then close with the code: refused before accepting, the browser only sees a network error
        # and can't tell the person why (found on the phone, 2026-11-28).
        await websocket.accept()
        await websocket.close(code=4403, reason="This device isn't allowed to see the PC screen.")
        return
    await websocket.accept()
    extended = "extended_session" in websocket.query_params
    if not state.paused() and srv.pc_locked() and not extended and secure_view_ok(websocket):
        await _close_quietly(websocket, TILES, "tiles")  # the tile stream shows the lock screen / permission prompt
        return
    if state.paused() or srv.pc_locked():
        await websocket.close(code=4000, reason=f"{ASSISTANT_NAME} is paused." if state.paused()
                              else "The PC is locked. Sign in on the PC first.")
        return

    async def close_video(code, reason):
        if extended and code == TILES:
            code, reason = 4000, "Extended display video is unavailable."
        await _close_quietly(websocket, code, reason)

    if sessions.delegate(sessions.SCREEN):  # the other Windows account's screen comes through its helper as pictures
        await close_video(TILES, "tiles")
        return
    settings = await anyio.to_thread.run_sync(state.load_settings)
    ladder = _video_ladder(websocket.query_params.get("q", ""))
    chosen = ladder[0]
    ack_window = _video_ack_window(settings, websocket.query_params.get("ack_window"), chosen)
    screens = await anyio.to_thread.run_sync(video_stream.monitors)

    async def bound_monitor(capture_target=None):
        from jarvis_server import extended_display

        try:
            return await extended_display.media_monitor(
                websocket, screens, watching=True, capture_target=capture_target)
        except (OSError, RuntimeError, ValueError, LookupError):
            return None

    if extended:
        monitor = await bound_monitor()
        if monitor is None:
            await close_video(4403, "Extended display is unavailable to this viewer.")
            return
    else:
        try:
            monitor = int(websocket.query_params.get("m", "0"))
        except ValueError:
            monitor = 0
        monitor = monitor if 0 <= monitor < len(screens) else 0
    level = {"index": 0, "lag": 0.1, "good_since": time.monotonic(), "key": True}
    inflight = deque()
    acked = 0
    closed = anyio.Event()
    window_since = None

    def finish_window_wait(now):
        nonlocal window_since
        if window_since is not None:
            session.timings.record(ack_window_wait=(now - window_since) * 1000)
            window_since = None

    measure = websocket.query_params.get("stats") == "1"  # opt-in: the viewer's own numbers (jarvis_core/client_stats.py)
    peer = getattr(getattr(websocket, "client", None), "host", "") or ""

    async def receive():
        nonlocal acked
        try:
            while True:
                message = await websocket.receive_text()
                if measure and message.startswith("cstats "):
                    from jarvis_core import client_stats

                    client_stats.add(id(websocket), message[7:], peer, engine=_backend(session), profile=ladder[level["index"]])
                elif measure and message.startswith("cping "):  # round-trip probe: the number back, nothing else
                    from jarvis_core import client_stats

                    reply = client_stats.pong(message[6:])
                    if reply:
                        with anyio.move_on_after(_VIDEO_WRITE_TIMEOUT):
                            await websocket.send_text(reply)
                elif message == "ack" and inflight:
                    acked += 1
                    now = time.monotonic()
                    elapsed = now - inflight.popleft()
                    finish_window_wait(now)
                    level["lag"] = level["lag"] * 0.7 + elapsed * 0.3
                    session.timings.record(ack_wait=elapsed * 1000)
                elif message == "key":
                    level["key"] = True
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if measure:
                from jarvis_core import client_stats

                client_stats.forget(id(websocket))
            closed.set()

    async def publish_stats():
        # Only one report can be pending. A slow text write never gates the capture loop.
        while not closed.is_set():
            await anyio.sleep(_VIDEO_STATS_INTERVAL)
            try:
                snapshot = await anyio.to_thread.run_sync(session.timings.snapshot)
                with anyio.move_on_after(_VIDEO_WRITE_TIMEOUT):
                    await websocket.send_text(json.dumps({"type": "stats", **snapshot, "ack_window": ack_window,
                                                                  "backend": _backend(session),
                                                                  "fallback": _fallback(session)}))
            except (OSError, RuntimeError, WebSocketDisconnect):
                return

    stats = {"why": "left during the handshake"}

    async def send():
        nonlocal window_since
        started = last_check = last_sent = time.monotonic()
        reason, code = "Live view stopped.", 4000
        while not closed.is_set():
            now = time.monotonic()
            if not state.paused() and not extended and srv.pc_locked() and secure_view_ok(websocket):
                reason, code, stats["why"] = "tiles", TILES, "locked: the tile stream shows the lock screen"
                break
            if state.paused() or srv.pc_locked():
                reason = f"{ASSISTANT_NAME} is paused." if state.paused() else "The PC got locked."
                stats["why"] = "paused" if state.paused() else "locked"
                break
            if now - last_check > 2:
                last_check = now
                if extended:
                    if await bound_monitor() != monitor:
                        stats["why"] = "extended display ended"
                        return "Extended display ended.", 4000
                else:
                    try:
                        await anyio.to_thread.run_sync(privacy_mode.heartbeat)
                    except OSError:  # a locked or full disk must not end the stream; Privacy Mode ends itself when the beat lapses
                        stats["heartbeat_errors"] = stats.get("heartbeat_errors", 0) + 1
                if who.device and not app_devices.allowed(who.device, "screen.view"):
                    reason = "This device isn't allowed to see the PC screen any more."
                    stats["why"] = "grant removed"
                    break
                if await anyio.to_thread.run_sync(sessions.delegate, sessions.SCREEN):
                    reason, code, stats["why"] = "tiles", TILES, "the other Windows account"
                    break
            # Adapt within the viewer's choice: slow acks step down, 6 quick seconds step back up.
            if level["lag"] > 0.5 and level["index"] < len(ladder) - 1:
                level.update(index=level["index"] + 1, lag=0.2, good_since=now, key=True)
                await anyio.to_thread.run_sync(session.set_profile, ladder[level["index"]])
            elif level["lag"] > 0.2:
                level["good_since"] = now
            elif now - level["good_since"] > 6 and level["index"] > 0:
                level.update(index=level["index"] - 1, good_since=now, key=True)
                await anyio.to_thread.run_sync(session.set_profile, ladder[level["index"]])
            if len(inflight) >= ack_window:
                if window_since is None:
                    window_since = time.monotonic()
                if now - inflight[0] > _LOST_ACK_SECONDS:  # a lost ack: don't stall
                    inflight.clear()
                    stats["lost_ack_resets"] = stats.get("lost_ack_resets", 0) + 1
                    finish_window_wait(time.monotonic())
                    level["key"] = True
                    if not acked and stats["lost_ack_resets"] >= _NEVER_ACKED_RESETS:
                        reason, code, stats["why"] = "tiles", TILES, "viewer never acknowledged a frame"
                        break
                await anyio.sleep(0.005)
                continue
            key, level["key"] = level["key"], False
            try:
                header, payload = await anyio.to_thread.run_sync(session.next, key)
            except Exception as error:  # noqa: BLE001 - the worker died or hung (killed): the viewer uses tiles
                reason, code, stats["why"] = "tiles", TILES, f"worker stopped: {error}"[:160]
                break
            if state.paused():  # an emergency stop during the capture: the frame just read is dropped, never sent
                reason, stats["why"] = f"{ASSISTANT_NAME} is paused.", "paused"
                break
            if header.get("type") == "error":
                reason, code, stats["why"] = "tiles", TILES, header.get("message", "worker error")[:160]
                break
            is_frame = header.get("type") == "frame"
            target = header.pop("capture_target", None)
            if extended and is_frame:
                if not isinstance(target, str) or not target:
                    stats["why"] = "unidentified capture target"
                    return "The encoder could not identify the virtual monitor.", 4000
                if await bound_monitor(target) != monitor:
                    stats["why"] = "extended display binding changed"
                    return "Extended display ended.", 4000
            if is_frame:
                header.update(profile=ladder[level["index"]], lag=round(level["lag"] * 1000))
                stats.update(frames=stats["frames"] + 1, encoder=header.get("encoder", ""),
                             capture=header.get("capture", ""))
            else:
                if header.get("reopen"):
                    level["key"] = True
                if now - last_sent <= 2:
                    continue
                header, payload = {"type": "alive", "lag": round(level["lag"] * 1000)}, b""
            try:
                packet = remote_screen.pack(header, payload)
                last_sent = time.monotonic() if is_frame else now
                if is_frame:
                    inflight.append(last_sent)  # an ACK may arrive while send_bytes is yielding
                with anyio.move_on_after(_VIDEO_WRITE_TIMEOUT) as write:
                    await websocket.send_bytes(packet)
                if write.cancel_called:
                    reason = "Video send timed out."
                    stats["why"] = "video write timed out"
                    break
            except (WebSocketDisconnect, RuntimeError):
                break
            if is_frame:
                session.timings.record(send=(time.monotonic() - last_sent) * 1000)
                session.timings.sent()
        finish_window_wait(time.monotonic())
        return reason, code

    try:
        options = {"identify": True} if extended else {}
        session = await anyio.to_thread.run_sync(lambda: video_stream.VideoSession(monitor, chosen, **options))
    except Exception as error:  # noqa: BLE001 - too many viewers, or the worker can't start: use tiles
        state.audit("voice_call", "screen_video_end", {"why": "no worker", "error": str(error)[:160]})
        await close_video(TILES, str(error)[:120] or "tiles")
        return
    try:
        who = web.caller(websocket)
        state.audit("voice_call", "screen_stream", {"quality": chosen, "kind": "video", "monitor": monitor})
        srv.record_step("done", "live screen view on your phone (video)")
        try:
            with anyio.fail_after(_VIDEO_WRITE_TIMEOUT):
                await websocket.send_bytes(remote_screen.pack({"type": "hello", "monitors": [
                    {"index": m["index"], "w": m["w"], "h": m["h"], "primary": m["primary"]} for m in screens],
                    "monitor": monitor, "profile": chosen}, b""))
        except TimeoutError:
            stats["why"] = "hello write timed out"
            reason, code = "Video connection timed out.", 4000
        except Exception:  # noqa: BLE001 - the viewer left during the handshake
            return
        else:
            stats.update(frames=0, encoder="", capture="", why="viewer left")
            async with anyio.create_task_group() as group:
                group.start_soon(receive)
                group.start_soon(publish_stats)
                reason, code = await send()
                group.cancel_scope.cancel()
    finally:
        with anyio.CancelScope(shield=True):  # even when the connection is torn down: free the viewer slot, stop the worker
            await anyio.to_thread.run_sync(session.close)
        try:  # how the session went (frame rate, link): slow feeds were invisible in the log (2026-12-01)
            snapshot = session.timings.snapshot()
            link = (snapshot.get("stages_ms") or {}).get("ack_wait") or {}
            stats.update(fps=snapshot.get("fps"), ack_p50_ms=link.get("p50"), ack_p95_ms=link.get("p95"),
                         backend=_backend(session), fallback=_fallback(session))
        except Exception:  # noqa: BLE001 - the audit line must still be written
            pass
        state.audit("voice_call", "screen_video_end", stats)
    try:
        with anyio.move_on_after(_VIDEO_WRITE_TIMEOUT):
            await close_video(code, reason)
    except RuntimeError:
        pass


def monitor_point(x, y, monitor, screens, virtual):
    """A position inside one monitor (0..1 each way) as a position on the whole desktop (0..1), which do_input uses."""
    m = screens[monitor]
    left, top, width, height = virtual
    px = m["x"] + min(max(float(x), 0.0), 1.0) * (m["w"] - 1)
    py = m["y"] + min(max(float(y), 0.0), 1.0) * (m["h"] - 1)
    return (px - left) / max(1, width - 1), (py - top) / max(1, height - 1)


async def screen_input(request):
    """screen_input_inner, with how long the PC took in the X-Handled-Ms header (so a slow tap on the phone can be split into network
    time and PC time; no content is recorded)."""
    began = time.monotonic()
    response = await _screen_input_inner(request)
    try:
        response.headers["X-Handled-Ms"] = str(int((time.monotonic() - began) * 1000))
    except Exception:  # noqa: BLE001 - a header is a nicety, never a failure
        pass
    return response


async def _screen_input_inner(request):
    """A tap, scroll, key or typed text from the phone's live view, played on the PC (Control mode)."""
    if not web.authorized(request):
        return web.denied()
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused."}, status_code=409)
    if srv.pc_locked():
        return JSONResponse({"error": "The PC is locked."}, status_code=423)
    from jarvis_core import remote_screen, sessions

    if "json" not in request.headers.get("content-type", ""):
        # The permission check (web.check) reads JSON bodies only: anything else would let it see {} while the
        # input itself ran with real arguments (security review 2026-11-28). The phone page always sends JSON.
        return JSONResponse({"error": "Send JSON."}, status_code=415)
    try:  # one gesture or up to 2000 typed characters: never more than a few KB
        data = json.loads(await web.read_limited(request, 16_384) or b"{}")
    except web.BodyTooLarge:
        return JSONResponse({"error": "That input is too large."}, status_code=413)
    except ValueError:
        return JSONResponse({"error": "Send JSON."}, status_code=400)
    if not isinstance(data, dict):
        return JSONResponse({"error": "Send a JSON object."}, status_code=400)
    refused = await web.check(request, "screen.input")
    if refused:
        return refused
    try:
        amount = max(-15, min(15, int(data.get("amount", 0) or 0)))
        dx = max(-1.0, min(1.0, float(data.get("dx", 0) or 0)))
        dy = max(-1.0, min(1.0, float(data.get("dy", 0) or 0)))
    except (TypeError, ValueError):
        return JSONResponse({"error": "Bad amount."}, status_code=400)
    payload = {"action": str(data.get("action", "")), "x": data.get("x"), "y": data.get("y"),
               "text": str(data.get("text", ""))[:2000], "key": str(data.get("key", "")), "amount": amount,
               "dx": dx, "dy": dy}
    if data.get("monitor") is not None and payload["x"] is not None and payload["y"] is not None:
        # The video view shows one monitor (Connect C3): its position becomes a position on the whole desktop.
        from jarvis_core import video_stream

        screens = await anyio.to_thread.run_sync(video_stream.monitors)
        try:
            monitor = int(data["monitor"])
            if not 0 <= monitor < len(screens):
                raise ValueError
            payload["x"], payload["y"] = monitor_point(payload["x"], payload["y"], monitor, screens,
                                                       remote_screen.virtual_screen())
        except (TypeError, ValueError):
            return JSONResponse({"error": "No such monitor."}, status_code=400)

    def play():
        if sessions.delegate(sessions.SCREEN):
            return sessions.remote_input(payload)
        return remote_screen.do_input(**payload)

    from jarvis_core.screen_lock import ScreenBusy

    def refused(status, error):
        # A refused input used to leave no trace (owner 2026-12-08: Enter landed, the typed text did not, and nothing
        # said why). Kind and status only: never the text; pointer movement stays unlogged.
        if payload["action"] not in ("move", "move_by"):
            state.audit("remote_control", "refused", {"action": payload["action"], "status": status})
        return JSONResponse({"error": error}, status_code=status)

    try:
        result = await anyio.to_thread.run_sync(play)
    except ValueError as error:
        return refused(400, str(error))
    except ScreenBusy as error:  # Jarvis is typing an answer or a retry right now: try again in a moment
        return refused(409, str(error))
    except Exception as error:  # noqa: BLE001 - show the reason on the phone
        return refused(500, f"Control failed: {error}")
    # Logged by kind only: typed text is not written to the log; pointer movement isn't logged at all (dozens a
    # second in trackpad mode).
    if payload["action"] not in ("move", "move_by"):
        state.audit("remote_control", payload["action"], {"key": payload["key"]} if payload["key"] else {})
    return JSONResponse(result)
