"""Read what the phone's live view measured about itself and summarise it per route / engine / profile.

    python scripts/read_client_stats.py [--port 8765] [--json FILE] [--clear-wait]

Needs the phone's live view open with `?stats=1` (add `&probe=1` and run scripts/latency_probe_window.py for input latency).
Reads GET /api/v1/diag/client-stats on this PC with this Windows account's own sign-in token. Numbers only; nothing is
changed on the server. Reports with fps 0 (the page just opened or the video stalled) are counted but not averaged.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import urllib.request


def pct(values, q):
    values = sorted(values)
    return round(values[max(0, math.ceil(len(values) * q) - 1)], 1) if values else None


def summarise(reports):
    """Group by (route, engine, profile). Counters in a report are cumulative, so the last one of a run is the total."""
    groups = {}
    for report in reports:
        key = (report.get("route", "?"), report.get("engine", "?"), report.get("profile", "?"))
        groups.setdefault(key, []).append(report)
    out = []
    for (route, engine, profile), items in sorted(groups.items()):
        live = [r for r in items if r.get("fps", 0) > 0]
        probes = [value for r in items for value in r.get("probe_ms", [])]

        def column(name, source=live):
            return [r[name] for r in source if name in r]

        fps = column("fps")
        out.append({
            "route": route, "engine": engine, "profile": profile, "reports": len(items), "live_reports": len(live),
            "fps_median": pct(fps, 0.5), "fps_p5": pct(fps, 0.05),
            "decode_p50_ms": pct(column("decode_p50"), 0.5), "decode_p95_ms": pct(column("decode_p95"), 0.95),
            "rtt_p50_ms": pct(column("rtt_p50", items), 0.5), "rtt_p95_ms": pct(column("rtt_p95", items), 0.95),
            "rtt_lost_last": items[-1].get("rtt_lost"), "rtt_sent_last": items[-1].get("rtt_sent"),
            "kbps_median": pct(column("kbps"), 0.5), "queue_max": max(column("queue") or [0]),
            "resolution": f"{int(live[-1].get('width', 0))}x{int(live[-1].get('height', 0))}" if live else None,
            "input_to_pixel_ms": {"samples": len(probes), "p50": pct(probes, 0.5), "p95": pct(probes, 0.95),
                                  "min": min(probes) if probes else None, "max": max(probes) if probes else None},
        })
    return out


def fetch(port):
    token_path = Path(os.environ.get("LOCALAPPDATA", "")) / "OpenJarvisLocal" / "local-hud-token"
    token = token_path.read_text(encoding="utf-8").strip()
    base = f"http://127.0.0.1:{port}"
    request = urllib.request.Request(base + "/api/v1/session", data=json.dumps({"token": token}).encode(),
                                     headers={"Content-Type": "application/json"})
    session = json.load(urllib.request.urlopen(request, timeout=10))["session"]
    request = urllib.request.Request(base + "/api/v1/diag/client-stats", headers={"Authorization": f"Bearer {session}"})
    return json.load(urllib.request.urlopen(request, timeout=10))["reports"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--json", help="also write the summary here")
    args = parser.parse_args(argv)
    try:
        reports = fetch(args.port)
    except Exception as error:  # noqa: BLE001 - say what is wrong in plain words
        print(f"Could not read the measurements: {type(error).__name__}: {error}")
        return 1
    if not reports:
        print("No reports yet. Open the phone's live view with ?stats=1 and let it run for a minute.")
        return 0
    summary = summarise(reports)
    for row in summary:
        print(json.dumps(row))
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": summary, "reports": len(reports)}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
