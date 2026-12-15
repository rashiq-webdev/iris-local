"""Which network routes can the phone reach this PC on, and how do they compare from the PC's side?

    python scripts/measure_routes.py [--phone-wireguard 10.77.0.3] [--phone-tailscale 100.64.0.10] [--phone-lan IP] [--count 10]

Lists this PC's own addresses by route kind (home network, Tailscale, WireGuard, other), then pings each phone address that
was given (packet loss and round trip, 10 pings by default). That is the network only. The video's frame rate, decode time and
input-to-pixel latency per route come from the phone itself: open its live view with ?stats=1 once per route and run
scripts/read_client_stats.py (docs/connect/NETWORK_ROUTES.md). Nothing is changed on this PC; an unreachable address is
reported as unreachable, never guessed.
"""
import argparse
import json
import re
import socket
import subprocess
import sys

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from jarvis_core.client_stats import route_of  # noqa: E402


def local_addresses():
    found = {}
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        found[info[4][0]] = route_of(info[4][0])
    try:  # the hostname lookup misses some adapters; ipconfig lists them all
        text = subprocess.run(["ipconfig"], capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        for address in re.findall(r"IPv4 Address[ .]*: ([0-9.]+)", text):
            found[address] = route_of(address)
    except (OSError, subprocess.SubprocessError):
        pass
    return found


def parse_ping(text):
    """(sent, received, min, avg, max) from Windows `ping` output; None where it printed nothing usable."""
    sent = re.search(r"Sent = (\d+), Received = (\d+)", text)
    times = re.search(r"Minimum = (\d+)ms, Maximum = (\d+)ms, Average = (\d+)ms", text)
    if not sent:
        return None
    result = {"sent": int(sent.group(1)), "received": int(sent.group(2))}
    result["loss_percent"] = round(100 * (result["sent"] - result["received"]) / result["sent"], 1) if result["sent"] else None
    if times:
        result.update(min_ms=int(times.group(1)), max_ms=int(times.group(2)), avg_ms=int(times.group(3)))
    return result


def ping(address, count):
    try:
        done = subprocess.run(["ping", "-n", str(count), "-w", "1500", address], capture_output=True, text=True,
                              timeout=count * 2 + 10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as error:
        return {"reachable": False, "error": type(error).__name__}
    result = parse_ping(done.stdout) or {}
    result["reachable"] = bool(result.get("received"))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--phone-wireguard")
    parser.add_argument("--phone-tailscale")
    parser.add_argument("--phone-lan")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--json")
    args = parser.parse_args(argv)
    out = {"pc_addresses": local_addresses(), "pings": {}}
    for label, address in (("wireguard", args.phone_wireguard), ("tailscale", args.phone_tailscale), ("lan", args.phone_lan)):
        if address:
            out["pings"][label] = {"address": address, **ping(address, max(1, min(args.count, 100)))}
    print(json.dumps(out, indent=2))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(out, handle, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
