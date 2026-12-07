"""Privacy Mode's watchdog (Jarvis Connect C4): a separate process that ends Privacy Mode (screens back, Windows
locked) when it must, even if the Jarvis server hangs or crashes.

Started by privacy_mode.turn_on with the server's process id; checks once a second and exits when Privacy Mode is
off. decide() is the whole policy, kept pure so it is tested directly.

    python -m jarvis_core.privacy_watchdog <server pid> [session id]
"""
import subprocess
import sys
import time
from .branding import ASSISTANT_NAME


def decide(on, heartbeat_age, server_alive, physical_active, limit, paused=False):
    """What to do now: None (keep watching), "exit" (Privacy Mode is off), or a reason to end it."""
    if not on:
        return "exit"
    if physical_active:
        return "a PC screen came back (Win+P, a monitor, or Windows)"
    if paused:  # any emergency stop (Jarvis Desktop's Ctrl+Alt+Shift+J, the tray, the phone) is a local way out
        return f"{ASSISTANT_NAME} was paused (emergency stop)"
    if not server_alive:
        return f"the {ASSISTANT_NAME} server stopped"
    if heartbeat_age > limit:
        return "the phone stopped watching"
    return None


def _alive(pid):
    try:
        import psutil

        return psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except Exception:  # noqa: BLE001
        return False


def main(argv):
    from . import display_topology, privacy_mode

    server = int(argv[1]) if len(argv) > 1 else 0
    session = argv[2] if len(argv) > 2 else None
    start_limit = time.monotonic() + privacy_mode.START_SECONDS
    retry_delay = 2
    while True:
        try:
            journal = privacy_mode._journal()
        except OSError:
            journal = {}
        if journal.get("on") is False:
            return 0
        observed = journal.get("session")
        if journal.get("on") is not True or not isinstance(observed, str) or not observed:
            time.sleep(1.0)
            continue
        if session is not None and session != observed:
            return 0
        session = observed
        if journal.get("ending"):
            action = journal.get("end_reason") or "Privacy Mode is ending"
        elif not _alive(server):
            action = f"the {ASSISTANT_NAME} server stopped"
        elif journal.get("starting"):
            deadline = journal.get("start_deadline", start_limit)
            if not isinstance(deadline, (float, int)):
                deadline = start_limit
            action = "Privacy Mode took too long to start" if time.monotonic() >= min(start_limit, deadline) else None
        else:
            try:
                physical = bool(display_topology.summary()["physical"])
            except OSError:
                physical = False
            from . import state

            action = decide(True, privacy_mode.heartbeat_age(), True, physical, privacy_mode.HEARTBEAT_SECONDS,
                            paused=state.paused())
        if action:
            try:
                privacy_mode.turn_off(action, lock=True, session=session)
            except (OSError, subprocess.SubprocessError):
                pass
            time.sleep(retry_delay)
            retry_delay = min(60, retry_delay * 2)
            continue
        retry_delay = 2
        time.sleep(1.0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
