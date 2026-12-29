"""What Iris is doing right now (/live), tap approvals and the emergency stop

Moved out of voice_call_server.build_app() unchanged (Iris 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import anyio
import assistant
import hmac
import time
from jarvis_core import state
from pathlib import Path
from starlette.responses import JSONResponse
import voice_call_server as srv
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME


def _secure_screen_status():
    try:
        from jarvis_core import secure_screen

        return secure_screen.status()
    except Exception:  # noqa: BLE001 - a status field must never break the snapshot
        return {"on": False, "installed": False, "control": False}


def sendable(value):
    """The same data without half characters: one of them in a session's text made the whole status fail (HTTP 500), and
    the phone then said Iris must be restarted (2026-12-28)."""
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, dict):
        return {sendable(key): sendable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [sendable(item) for item in value]
    return value


MAX_SESSIONS = 12  # needs-you and working ones come first, leftovers last (4 hid open sessions, 2026-12-27)


def snapshot():
    """Everything the HUD, the phone and the desktop app show (also streamed by /api/v1/events)."""
    # Everything here can block (claude agents --json up to 15 s, Win32 session calls, Credential Manager,
    # SQLite): it runs on a worker thread so one slow poll never stalls other clients (v2 3.4, B2).
    import reminders

    with srv._live_lock:
        pending = srv.LIVE["pending"]
        snapshot = {"busy": srv.LIVE["busy"], "request": srv.LIVE["request"], "steps": list(srv.LIVE["steps"])[-15:],
                    "stage": srv.LIVE["stage"], "heard": srv.LIVE["heard"], "turns": list(srv.LIVE["turns"]),
                    "last_reply": srv.LIVE["last_reply"],
                    "pending": {"id": pending["id"], "summary": pending["summary"]} if pending else None}
    snapshot["agent_task"] = srv.active_agent_task()
    try:
        notices = reminders.history(state.ROOT, 5)
    except Exception:  # noqa: BLE001
        notices = []
    from jarvis_core.tools_misc import claude_code_sessions, folder_trusted, session_home

    try:
        claude_code = [row for row in claude_code_sessions() if row["state"] != "closed"][:MAX_SESSIONS]
        for row in claude_code:  # can an idle session be continued in the background? (not from the home folder)
            home = Path(session_home(row["session_id"], row["folder"]) or row["folder"] or ".")
            row["can_continue"] = home.resolve() != Path.home().resolve() and folder_trusted(home)
    except Exception:  # noqa: BLE001
        claude_code = []
    settings_now = state.load_settings()
    return sendable({**snapshot, "paused": state.paused(), "mode": settings_now["mode"], "build": srv.page_build(),
                         "microphone_muted": state.microphone_muted(), "notifications": notices,
                         "claude_code": claude_code, "claude_approvals": srv.claude_approvals(), "codex": srv.CODEX["rows"], "locked": srv.pc_locked(), "unlock_ready": srv._unlock_ready(), "secure_screen": _secure_screen_status(), "auto_sign_in": srv.AUTO_SIGN_IN.exists(), "switch": srv._switch_info(), "screen_account": srv.screen_account(), "wake_word": bool(settings_now.get("wake_word")), "keep_awake": srv.keep_awake().status(),
                         "cloud": srv._cloud_status(settings_now), "local_only_mode": bool(settings_now.get("local_only_mode")),
                         "pc": srv._metrics["data"],
                         "pc_age_seconds": round(time.monotonic() - srv._metrics["time"]) if srv._metrics["time"] else None})


async def live(request):
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "assistant")  # Iris Connect C1: device grants
    if refused:
        return refused
    srv._metrics["wanted"] = time.monotonic()
    if (request.headers.get("tailscale-user-login") or request.headers.get("x-forwarded-for")
            or web.transport(request) == "vpn"):
        # The phone has the call page open: Claude Code's permission hook may wait for a tap here.
        try:
            (srv.APPROVALS.parent / "phone-active").touch()
        except OSError:
            pass
    payload = await anyio.to_thread.run_sync(snapshot)
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


async def approve(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "approval.answer")
    if refused:
        return refused
    data = await web.json_body(request)
    with srv._live_lock:
        pending = srv.LIVE["pending"]
        # The first answer wins: an approval that was already answered (by a tap or by voice) isn't waiting any more.
        if not pending or pending["event"].is_set() or not web.same_id(data.get("id", ""), pending["id"]):
            return JSONResponse({"error": "That approval is no longer waiting."}, status_code=409)
        pending["answer"] = data.get("allow") is True
        pending["event"].set()
    return JSONResponse({"ok": True, "approved": data.get("allow") is True})


MAX_ANSWER_BYTES = 8 * 32000  # 8 s of 16 kHz 16-bit audio: "yes" or "no", not a speech


async def approve_voice(request):
    """A spoken answer to the approval that is waiting, from Iris Desktop's Live call (this PC only).

    POST /api/v1/approve/voice?id=<pending id>&lang=en|ta|auto, body: 16 kHz 16-bit PCM. It answers only when all of
    these hold, otherwise the approval stays waiting (the Allow / Deny buttons always work):
      - the id is the approval still waiting (the question that was spoken),
      - close, clear speech (the voice gate),
      - with the voice lock on: the owner's voice (a real score at the threshold). Without it (the owner's choice,
        2026-11-28) any voice is taken, so someone nearby or a video saying "yes" could approve; audited "unverified",
      - the whole utterance is a clear yes or no (jarvis_core/voice_answer.py).
    Does not take the turn lock: the request waiting for this approval holds it."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "approval.answer", raw=True)
    if refused:
        return refused
    who = web.caller(request)
    if not who.this_pc or who.channel != "desktop":
        return JSONResponse({"error": f"Spoken approvals are only for {ASSISTANT_NAME} Desktop on this PC."}, status_code=403)
    approval_id = str(request.query_params.get("id", ""))
    language = request.query_params.get("lang", "en")
    if language not in {"en", "ta", "auto"}:
        language = "en"
    try:
        pcm = await web.read_limited(request, MAX_ANSWER_BYTES)
    except web.BodyTooLarge:
        return JSONResponse({"error": "Send between 0.1 and 8 seconds of 16 kHz audio."}, status_code=413)
    if len(pcm) < 3200 or len(pcm) > MAX_ANSWER_BYTES or len(pcm) % 2:
        return JSONResponse({"error": "Send between 0.1 and 8 seconds of 16 kHz audio."}, status_code=400)

    def waiting():
        pending = srv.LIVE["pending"]
        # Still waiting (not answered yet by a tap or another spoken answer) and the question that was asked.
        if pending and not pending["event"].is_set() and web.same_id(approval_id, pending["id"]):
            return pending
        return None

    with srv._live_lock:
        if waiting() is None:
            return JSONResponse({"error": "That approval is no longer waiting."}, status_code=409)

    def work():
        import numpy

        from jarvis_core import voice_answer, voiceprint

        audio = numpy.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
        gate = voiceprint.gate(audio, "desktop")
        if not gate["ok"]:
            return {"answer": None, "why": "unclear", "note": "I didn't catch that."}
        score = None
        if voiceprint.lock_on():
            speaker = voiceprint.verify(audio, gate["speech"], "desktop")
            if speaker.get("score") is None or not speaker.get("ok"):
                return {"answer": None, "why": "not_your_voice", "score": speaker.get("score"),
                        "note": "That didn't sound like your voice, so nothing was approved."}
            score = speaker["score"]
        heard, _language = srv.transcribe(pcm, language)
        return {"answer": voice_answer.classify(heard), "heard": heard, "score": score,
                "verified": score is not None, "why": "" if voice_answer.classify(heard) else "unclear"}

    result = await anyio.to_thread.run_sync(work)
    decided = False
    if result.get("answer") in ("yes", "no"):
        with srv._live_lock:
            pending = waiting()
            if pending is not None:
                pending["answer"] = result["answer"] == "yes"
                pending["event"].set()
                decided = True
        if not decided:
            result.update(answer=None, why="gone", note="That approval is no longer waiting.")
    state.audit("approval_voice", result.get("answer") if decided else "not_answered",
                {"why": result.get("why", ""), "speaker_score": result.get("score"),
                 "voice": "verified" if result.get("verified") else "unverified"})
    return JSONResponse({"answer": result.get("answer") if decided else None, "why": result.get("why", ""),
                         "heard": result.get("heard", ""), "note": result.get("note", "")})


async def stop(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "request.stop")
    if refused:
        return refused
    stopped = await anyio.to_thread.run_sync(assistant.emergency_stop)
    with srv._live_lock:
        if srv.LIVE["pending"]:
            srv.LIVE["pending"]["event"].set()
    state.audit("voice_call", "emergency_stop", {"stopped": stopped})
    return JSONResponse({"ok": True, "paused": True, "stopped": stopped})
