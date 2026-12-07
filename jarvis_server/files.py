"""Routes for shared folders and transfers (Jarvis Connect C5); the rules are in jarvis_core/connect_files.py.

- Only a paired device (with its files.read / files.write grant) or this PC: a PIN browser session has no device
  and so no grants, and gets nothing here.
- Downloads are always attachments (application/octet-stream, nosniff), so a file never renders in the app's window
  (which has the JarvisApp/JarvisPhone bridges). Previews are JSON text or a re-encoded JPEG.
- A download streams in pieces and checks every two seconds that Jarvis isn't paused and the device still has its
  grant; uploads are bound to the device that started them and checked on every chunk.
"""
import time
from urllib.parse import quote

import anyio
from starlette.responses import JSONResponse, Response, StreamingResponse

from jarvis_core import state
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME


def _error(message, status=400):
    return JSONResponse({"error": str(message)}, status_code=status)


def _failure(error):
    from jarvis_core import connect_files  # noqa: F401

    if isinstance(error, LookupError):
        return _error(error, 404)
    if isinstance(error, (FileNotFoundError, NotADirectoryError, IsADirectoryError)):
        return _error(error if str(error) else "Not found.", 404)
    if isinstance(error, PermissionError):
        return _error(error, 403)
    if isinstance(error, FileExistsError):
        return _error(error, 409)
    if isinstance(error, ValueError):
        return _error(error, 400)
    if isinstance(error, OSError):
        return _error(error, 507 if "space" in str(error) else 409)
    return _error(error, 500)


async def _run(fn, *args):
    try:
        return await anyio.to_thread.run_sync(lambda: fn(*args)), None
    except (LookupError, OSError, ValueError) as error:
        return None, _failure(error)


def _who(request):
    who = web.caller(request)
    return who.device or ("this-pc" if who.this_pc else "")


async def files_home(request):
    """The shared folders a device may see (names, read-only or writable; never their paths)."""
    from jarvis_core import connect_files

    return JSONResponse({"shares": connect_files.public_shares()})


async def files_list(request):
    from jarvis_core import connect_files

    result, refused = await _run(connect_files.listing, request.query_params.get("share", ""),
                                 request.query_params.get("path", ""))
    return refused or JSONResponse(result)


async def files_search(request):
    from jarvis_core import connect_files

    q = request.query_params
    result, refused = await _run(connect_files.search, q.get("share", ""), q.get("path", ""), q.get("q", ""))
    return refused or JSONResponse(result)


async def files_preview(request):
    from jarvis_core import connect_files

    result, refused = await _run(connect_files.preview, request.query_params.get("share", ""),
                                 request.query_params.get("path", ""))
    if refused:
        return refused
    if result["kind"] == "image":
        return Response(result["jpeg"], media_type="image/jpeg",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
    return JSONResponse(result)


async def files_hash(request):
    from jarvis_core import connect_files

    def digest(share_id, rel):
        _, path = connect_files.resolve(share_id, rel)
        if not path.is_file():
            raise IsADirectoryError("That's a folder.")
        return {"sha256": connect_files.sha256(path), "size": path.stat().st_size}

    result, refused = await _run(digest, request.query_params.get("share", ""), request.query_params.get("path", ""))
    return refused or JSONResponse(result)


def _range(header, size):
    """(start, end) inclusive from a single "bytes=a-b" range, or None for the whole file; ValueError if invalid."""
    if not header:
        return None
    if not header.startswith("bytes=") or "," in header:
        raise ValueError("Only one byte range is supported.")
    first, _, last = header[6:].partition("-")
    if first == "":
        length = int(last)
        return max(0, size - length), size - 1
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise ValueError("Range not satisfiable.")
    return start, end


async def files_download(request):
    """The file as an attachment, resumable (Range). Stops if Jarvis is paused or the device loses its grant."""
    from jarvis_core import app_devices, connect_files

    share_id, rel = request.query_params.get("share", ""), request.query_params.get("path", "")
    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused.", 409)
    found, refused = await _run(connect_files.resolve, share_id, rel)
    if refused:
        return refused
    _, path = found
    if not path.is_file():
        return _error("That's a folder.", 404)
    size = path.stat().st_size
    try:
        span = _range(request.headers.get("range", ""), size)
    except ValueError as error:
        return Response(str(error), status_code=416, headers={"Content-Range": f"bytes */{size}"})
    start, end = span or (0, size - 1)
    who, device = web.caller(request), _who(request)

    async def body():
        position, checked, outcome = start, 0.0, "done"  # checked at the first piece, then every 2 s
        handle = await anyio.to_thread.run_sync(lambda: open(path, "rb"))  # noqa: SIM115
        try:
            await anyio.to_thread.run_sync(handle.seek, start)
            while position <= end:
                if time.monotonic() - checked > 2:
                    checked = time.monotonic()
                    if state.paused() or (who.device and not app_devices.allowed(who.device, "files.read")):
                        outcome = "stopped (paused or permission removed)"
                        return
                    try:  # the folder may have been unshared since the download started
                        await anyio.to_thread.run_sync(connect_files.resolve, share_id, rel)
                    except Exception:  # noqa: BLE001 - not shared any more (or gone): stop sending
                        outcome = "stopped (no longer shared)"
                        return
                block = await anyio.to_thread.run_sync(handle.read, min(256 * 1024, end - position + 1))
                if not block:
                    break
                position += len(block)
                yield block
        finally:
            with anyio.CancelScope(shield=True):  # also when the phone goes away mid-download
                await anyio.to_thread.run_sync(handle.close)
                if position <= end and outcome == "done":
                    outcome = "interrupted"
                await anyio.to_thread.run_sync(lambda: connect_files.record(
                    "download", share_id, rel, position - start, device, outcome))

    plain = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in path.name)  # older clients
    headers = {"Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(path.name)}",
               "X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes", "Cache-Control": "no-store",
               "Content-Length": str(end - start + 1)}
    status = 200
    if span:
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(body(), status_code=status, media_type="application/octet-stream", headers=headers)


async def upload_start(request):
    from jarvis_core import connect_files

    refused = await web.check(request, "files.write")
    if refused:
        return refused
    data = await web.json_body(request)
    if not isinstance(data, dict):
        return _error("Send JSON.")
    try:
        size = int(data.get("size", -1))
    except (TypeError, ValueError):
        return _error("The size must be a number.")
    result, refused = await _run(connect_files.start_upload, str(data.get("share", "")), str(data.get("dir", "")),
                                 str(data.get("name", "")), size, str(data.get("sha256", "") or ""), _who(request))
    return refused or JSONResponse({"ok": True, **result})


async def upload_status(request):
    from jarvis_core import connect_files

    result, refused = await _run(connect_files.upload_state, request.path_params["upload_id"], _who(request))
    if refused:
        return refused
    meta, offset = result
    return JSONResponse({"id": meta["id"], "offset": offset, "size": meta["size"], "name": meta["name"]})


async def upload_chunk(request):
    """POST raw bytes at ?offset=N (N must be where the upload is: a 409 says where, to resume)."""
    from jarvis_core import connect_files

    refused = await web.check(request, "files.write", raw=True)  # the body is file bytes, not a request
    if refused:
        return refused
    try:
        offset = int(request.query_params.get("offset", "-1"))
    except ValueError:
        return _error("offset must be a number.")
    data = bytearray()
    async for piece in request.stream():
        data.extend(piece)
        if len(data) > connect_files.CHUNK_MAX:
            return _error("Chunks are at most 8 MB.", 413)
    try:
        new = await anyio.to_thread.run_sync(lambda: connect_files.write_chunk(
            request.path_params["upload_id"], _who(request), offset, bytes(data)))
    except ValueError as error:
        if str(error).startswith("offset:"):
            return JSONResponse({"error": "Resume from the offset given.", "offset": int(str(error)[7:])},
                                status_code=409)
        return _failure(error)
    except (LookupError, OSError) as error:
        return _failure(error)
    return JSONResponse({"ok": True, "offset": new})


async def upload_finish(request):
    from jarvis_core import connect_files

    refused = await web.check(request, "files.write")
    if refused:
        return refused
    data = await web.json_body(request)
    conflict = str((data or {}).get("conflict", "rename"))
    if conflict not in ("rename", "replace", "skip"):
        return _error("conflict must be rename, replace or skip.")
    result, refused = await _run(connect_files.finish_upload, request.path_params["upload_id"], _who(request), conflict)
    return refused or JSONResponse({"ok": True, **result})


async def upload_cancel(request):
    from jarvis_core import connect_files

    refused = await web.check(request, "files.write")
    if refused:
        return refused
    _, refused = await _run(connect_files.cancel_upload, request.path_params["upload_id"], _who(request))
    return refused or JSONResponse({"ok": True})


async def files_change(request):
    """{"op": "mkdir" | "rename" | "delete", "share", "path", "name"}: deleting is confirmed and goes to the
    Recycle Bin."""
    from jarvis_core import connect_files

    refused = await web.check(request, "files.write")
    if refused:
        return refused
    data = await web.json_body(request)
    op, share_id, rel = data.get("op"), str(data.get("share", "")), str(data.get("path", ""))
    if op == "mkdir":
        result, refused = await _run(connect_files.make_folder, share_id, rel, str(data.get("name", "")))
    elif op == "rename":
        result, refused = await _run(connect_files.rename, share_id, rel, str(data.get("name", "")))
    elif op == "delete":
        result, refused = await _run(connect_files.delete, share_id, rel)
    else:
        return _error("op must be mkdir, rename or delete.")
    if not refused:
        connect_files.record(op, share_id, rel, 0, _who(request), "done")
    return refused or JSONResponse({"ok": True, **result})


async def shares_owner(request):
    """The owner's view at the PC: every shared folder with its path, and the transfer history."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} Desktop on this PC manages shared folders.", 403)
    from jarvis_core import connect_files

    return JSONResponse({"shares": connect_files.owner_shares(), "history": connect_files.history()[:100]})


async def shares_change(request):
    """Share a folder, change one (writable, inbox, name) or stop sharing it: only at the PC; while paused only
    stop sharing."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "files.share")
    if refused:
        return refused
    from jarvis_core import connect_files

    data = await web.json_body(request)
    op = data.get("op")
    if op == "add":
        result, refused = await _run(lambda: connect_files.add_share(data.get("path", ""), data.get("name", ""),
                                                                     data.get("write") is True, data.get("inbox") is True))
    elif op == "update":
        result, refused = await _run(lambda: connect_files.update_share(
            str(data.get("id", "")), write=data.get("write"), inbox=data.get("inbox"), name=data.get("name")))
    elif op == "remove":
        result, refused = await _run(connect_files.remove_share, str(data.get("id", "")))
    else:
        return _error("op must be add, update or remove.")
    return refused or JSONResponse({"ok": True, "shares": connect_files.owner_shares()})


def routes():
    from starlette.routing import Route

    read, write = "files.read", "files.write"
    return [
        Route("/api/v1/connect/files", web.needs_device(read, files_home)),
        Route("/api/v1/connect/files/list", web.needs_device(read, files_list)),
        Route("/api/v1/connect/files/search", web.needs_device(read, files_search)),
        Route("/api/v1/connect/files/preview", web.needs_device(read, files_preview)),
        Route("/api/v1/connect/files/hash", web.needs_device(read, files_hash)),
        Route("/api/v1/connect/files/download", web.needs_device(read, files_download)),
        Route("/api/v1/connect/files/upload", web.needs_device(write, upload_start, gate_only=True), methods=["POST"]),
        Route("/api/v1/connect/files/upload/{upload_id}", web.needs_device(write, upload_status)),
        Route("/api/v1/connect/files/upload/{upload_id}/chunk", web.needs_device(write, upload_chunk, gate_only=True),
              methods=["POST"]),
        Route("/api/v1/connect/files/upload/{upload_id}/finish", web.needs_device(write, upload_finish, gate_only=True),
              methods=["POST"]),
        Route("/api/v1/connect/files/upload/{upload_id}/cancel", web.needs_device(write, upload_cancel, gate_only=True),
              methods=["POST"]),
        Route("/api/v1/connect/files/change", web.needs_device(write, files_change, gate_only=True), methods=["POST"]),
        Route("/api/v1/connect/files/shares", shares_owner),
        Route("/api/v1/connect/files/shares", shares_change, methods=["POST"]),
    ]
