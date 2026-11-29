"""Read the official Claude status summary."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

SOURCE = "https://status.claude.com/api/v2/summary.json"
IST = timezone(timedelta(hours=5, minutes=30), "IST")
SERVICES = {
    "Claude.ai": {"claudeai", "claudewebsite"},
    "Claude API": {"claudeapi", "anthropicapi", "claudeapiapianthropiccom"},
    "Claude Code": {"claudecode"},
}
STATES = {
    "operational": "Operational",
    "degraded_performance": "Degraded Performance",
    "partial_outage": "Partial Outage",
    "major_outage": "Major Outage",
    "under_maintenance": "Under Maintenance",
}


def rows(payload, field):
    items = payload.get(field, [])
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"Invalid {field} list")
    return items


def parse_summary(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("status"), dict):
        raise ValueError("Missing status object")
    overall = payload["status"]
    if not isinstance(overall.get("description"), str) or not overall["description"]:
        raise ValueError("Missing overall status description")
    services = dict.fromkeys(SERVICES, "Unknown")
    components = []
    for item in rows(payload, "components"):
        name, state = item.get("name"), item.get("status")
        if not isinstance(name, str):
            continue
        state = state if isinstance(state, str) else "unknown"
        components.append({"name": name, "status": state})
        key = "".join(char for char in name.casefold() if char.isalnum())
        for service, aliases in SERVICES.items():
            if key in aliases:
                services[service] = STATES.get(state, "Unknown")
    incidents = []
    for item in rows(payload, "incidents"):
        if item.get("status") in ("resolved", "postmortem"):
            continue
        updates = rows(item, "incident_updates")
        latest = max(updates, key=lambda row: str(row.get("created_at", "")), default={})
        incident = {key: item.get(key) for key in ("id", "name", "impact", "status")}
        incident["latest_update"] = {key: latest.get(key) for key in ("body", "created_at", "status")}
        incidents.append(incident)
    maintenance = [
        {key: item.get(key) for key in ("id", "name", "status", "scheduled_for", "scheduled_until")}
        for item in rows(payload, "scheduled_maintenances")
    ]
    return {"overall": overall["description"], "indicator": overall.get("indicator", "unknown"),
            "services": services, "components": components, "incidents": incidents, "maintenance": maintenance}


def check(fixture=None):
    result = {"checked": datetime.now(IST).isoformat(), "source": "fixture" if fixture else SOURCE}
    try:
        if fixture:
            payload = json.loads(Path(fixture).read_text(encoding="utf-8"))
        else:
            with urlopen(SOURCE, timeout=10) as response:
                data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError("Summary exceeds 2 MB")
            payload = json.loads(data)
        return {**result, "ok": True, **parse_summary(payload)}
    except HTTPError as error:
        reason = f"HTTP {error.code}"
    except URLError as error:
        reason = str(error.reason)
    except (OSError, ValueError) as error:
        reason = str(error)
    return {**result, "ok": False, "error": reason}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fixture", type=Path)
    args = parser.parse_args()
    result = check(args.fixture)
    if args.json:
        print(json.dumps(result))
    elif result["ok"]:
        print(f"CLAUDE SERVICE STATUS\nOverall: {result['overall']}")
        for name, status in result["services"].items():
            print(f"{name}: {status}")
        for field in ("incidents", "maintenance"):
            for item in result[field]:
                print(f"{field}: {item['name']} ({item['status']})")
        print(f"Checked: {result['checked']}\nSource: {result['source']}")
    else:
        print(f"Status check unavailable: {result['error']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
