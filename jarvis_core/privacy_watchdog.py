"""Privacy Mode's watchdog (Jarvis Connect C4): a separate process that ends Privacy Mode (screens back, Windows
locked) when it must, even if the Jarvis server hangs or crashes.

Started by privacy_mode.turn_on with the server's process id; checks once a second and exits when Privacy Mode is
off. decide() is the whole policy, kept pure so it is tested directly.

    python -m jarvis_core.privacy_watchdog <server pid>
"""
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
    while True:
        try:
            physical = bool(display_topology.summary()["physical"])
        except OSError:
            physical = False
        journal = privacy_mode._journal()  # noqa: SLF001
        on = journal.get("on") and not journal.get("ending")  # being ended by the server: nothing for us to do
        action = decide(on, privacy_mode.heartbeat_age(), _alive(server), physical, privacy_mode.HEARTBEAT_SECONDS)
        if action == "exit":
            return 0
        if action:
            privacy_mode.turn_off(action, lock=True)
            return 0
        time.sleep(1.0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
