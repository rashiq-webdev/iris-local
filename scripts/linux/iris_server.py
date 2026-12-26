"""Start the Iris server on Linux (what the systemd user unit runs).

voice_call_server.main() is Windows-only today (msvcrt lock, privacy mode, session helper), and the installer may not
edit it, so this launcher does the Linux subset of main(): one instance per data folder (flock), migrations, the
background loops, then the same uvicorn app on 127.0.0.1:8765. IRIS_PORT overrides the port (tests, side-by-side runs);
the server only ever binds 127.0.0.1. When voice_call_server.main() gets a Linux path, this file can go.
"""
import fcntl
import os
import sys
import threading
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(APP))
os.chdir(APP)


def main(mode="linux", toast=None):
    """`mode` is the audit name. `toast` shows a desktop notification (default: notify-send). scripts/macos/iris_server.py
    starts the same server with its own."""
    import uvicorn

    import voice_call_server as vcs
    from jarvis_core import state

    port = os.environ.get("IRIS_PORT")
    if port:
        if not port.isdigit() or not 1024 <= int(port) <= 65535:
            print("IRIS_PORT must be a number from 1024 to 65535", file=sys.stderr)
            return 2
        vcs.PORT = int(port)
    vcs.HOST = "127.0.0.1"
    state.ROOT.mkdir(parents=True, exist_ok=True)
    with (state.ROOT / "voice-call.lock").open("a+b") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("The Iris server is already running for this data folder.", file=sys.stderr)
            return 2
        state.audit("voice_call", "server_started", {"mode": mode})
        try:
            from jarvis_core import migrations

            result = migrations.run()
            if result["status"] not in ("nothing-to-do",):
                state.audit("migrations", result["status"], {"applied": result.get("applied", []), "failed": result.get("failed")})
        except Exception as error:  # noqa: BLE001 - the server starts whatever migrations say
            state.audit("migrations", "start_failed", {"error": str(error)[:200]})
        try:
            from jarvis_core import livekit_server

            livekit_server.supervisor.start()  # does nothing unless the owner turned Iris Live on
        except Exception as error:  # noqa: BLE001
            state.audit("jarvis_live", "start_failed", {"error": str(error)[:200]})
        vcs.settings()
        vcs.ensure_local_token()
        try:
            vcs.make_icons()
        except Exception as error:  # noqa: BLE001
            state.audit("voice_call", "icons_failed", {"error": str(error)[:200]})
        import jarvis_push

        jarvis_push.public_key()
        watcher = jarvis_push.Watcher()
        try:
            watcher.prime()  # before the reminder loop: what it delivers from now on also goes to the phone
        except Exception as error:  # noqa: BLE001
            state.audit_best_effort("push", "prime_failed", {"error": str(error)[:200]})
        from jarvis_core import linux_reminders

        loops = [(vcs.metrics_loop, "jarvis-metrics"), (vcs.codex_loop, "jarvis-codex"),
                 (vcs.claude_retry_loop, "jarvis-claude-retry"), (watcher.run_forever, "jarvis-push-watch"),
                 (linux_reminders.ReminderLoop(toast=toast or linux_reminders.toast).run_forever, "jarvis-reminders")]
        for target, name in loops:
            threading.Thread(target=target, daemon=True, name=name).start()
        server = uvicorn.Server(uvicorn.Config(vcs.build_app(manage_displays=False), host=vcs.HOST, port=vcs.PORT,
                                               log_level="warning", proxy_headers=False, server_header=False,
                                               log_config=None, timeout_graceful_shutdown=3))
        vcs.serve_with_lan(server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
