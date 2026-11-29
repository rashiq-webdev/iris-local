"""Privacy Mode's watchdog (Jarvis Connect C4): a separate process that ends Privacy Mode (screens back, Windows
locked) when it must, even if the Jarvis server hangs or crashes.

Started by privacy_mode.turn_on with the server's process id; checks once a second and exits when Privacy Mode is
off. decide() is the whole policy, kept pure so it is tested directly.

    python -m jarvis_core.privacy_watchdog <server pid> [session id]
"""
import subprocess
import sys
import time


def decide(on, heartbeat_age, server_alive, physical_active, limit):
    """What to do now: None (keep watching), "exit" (Privacy Mode is off), or a reason to end it."""
    if not on:
        return "exit"
    if physical_active:
        return "a PC screen came back (Win+P, a monitor, or Windows), so the PC was locked"
    if not server_alive:
        return "the Jarvis server stopped"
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
    while True:
        journal = privacy_mode._journal()  # noqa: SLF001
        if not journal.get("on") or (session is not None and journal.get("session") != session):
            return 0
        alive = _alive(server)
        if alive and journal.get("starting"):
            time.sleep(1.0)
            continue
        try:
            physical = bool(display_topology.summary()["physical"])
        except OSError:
            physical = False
        action = decide(True, privacy_mode.heartbeat_age(), alive, physical, privacy_mode.HEARTBEAT_SECONDS)
        if journal.get("ending"):
            action = journal.get("end_reason") or action
        if action:
            try:
                privacy_mode.turn_off(action, lock=True, session=journal.get("session"))
            except (OSError, subprocess.CalledProcessError):
                pass  # The journal is still open. Try again on the next poll.
            else:
                return 0
        time.sleep(1.0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
