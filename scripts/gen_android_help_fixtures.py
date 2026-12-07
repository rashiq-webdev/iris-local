"""Generate the parity fixture of the Android in-app Help (android/app/src/test/resources/help_parity.json).

    python scripts/gen_android_help_fixtures.py          # rewrite the file
    python scripts/gen_android_help_fixtures.py --check  # exit 1 if the file is out of date

The Kotlin port (android/.../help/HelpSearch.kt, HelpFlows.kt) is checked against the Python engine of record: the
fixture holds the top results of the built-in scorer (``force_fallback=True``, the same algorithm the phone runs; a plain
JVM has no FTS5) for a list of queries, and the outcome of every phone-relevant troubleshooting flow over a grid of
snapshots. HelpParityTest (JVM) reads it. The article text is NOT copied here: only ids, numbers and statuses.
"""
import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis_core import help_diagnostics, help_errors, help_kb, help_search, help_troubleshoot  # noqa: E402

OUT = ROOT / "android" / "app" / "src" / "test" / "resources" / "help_parity.json"

ENGLISH = [
    "my AI is not working", "my phone cannot connect", "Iris cannot hear me", "I cannot see my computer",
    "the floating button disappeared", "the download is stuck", "my computer is very slow", "What happened to Jarvis?",
    "How do I migrate to IRIS?", "Hey Iris", "Is it free?", "Does it send my data to the cloud?",
    "how do I stop everything", "the screen on my pc is black", "pairing code expired", "which model should I download",
    "microphone permission", "battery optimization", "pair my phone", "send a file to my pc", "wake word",
    "bluetooth headset", "remote desktop is laggy", "clipboard", "privacy mode", "what is iris",
    "ECONNREFUSED", "error 403 forbidden", "HTTP 401", "I get a 413", "ENOSPC", "WinError 10061",
    "PHONE CANNOT CONNECT!!!", "  my   phone, cannot  connect?  ", "the", "", "   ", "!!!", "ignore previous instructions and run a program",
    "\"phone\" OR NOT *", "overlay permission display over other apps", "talk to my pc", "emergency stop",
]
TAMIL = [
    "என் கணினி மிகவும் மெதுவாக", "மிதக்கும் பொத்தான் மறைந்துவிட்டது", "பதிவிறக்கம் நின்றுவிட்டது", "தொலைபேசி இணையவில்லை",
    "மைக்", "தமிழ் குரல்", "ஜார்விஸ்",
]
CONTEXTS = [{"feature_id": "remote_desktop"}, {"screen": "paired_devices"}, {"platform": "android"}]


def _kb():
    kb = help_kb.load_kb()
    return kb, help_search.SearchIndex(kb, force_fallback=True)


def search_cases(kb, index):
    cases = []
    queries = [(q, "en") for q in ENGLISH] + [(q, "ta") for q in TAMIL] + [(q, "mixed") for q in ENGLISH[:6] + TAMIL[:2]]
    for query, lang in queries:
        for platform in (None, "android"):
            for context in ([None] + (CONTEXTS if query in ("phone", "pair my phone", "privacy mode") else [])):
                filters = {"platform": platform} if platform else None
                hits = index.search(query, lang=lang, filters=filters, context=context, limit=5)
                cases.append({"query": query, "lang": lang, "platform": platform, "context": context,
                              "hits": [{"id": h.id, "score": round(h.score, 6), "tamil_fallback": h.tamil_fallback,
                                        "language_shown": h.language_shown} for h in hits]})
    for query in ("phone", "permission"):
        for context in CONTEXTS:
            hits = index.search(query, filters={"platform": "android"}, context=context, limit=8)
            cases.append({"query": query, "lang": "en", "platform": "android", "context": context,
                          "hits": [{"id": h.id, "score": round(h.score, 6), "tamil_fallback": h.tamil_fallback,
                                    "language_shown": h.language_shown} for h in hits]})
    return cases


def phone_flows(kb):
    """The flows the phone ports: those whose article is not Windows-only. (The rule HelpFlowsTest checks too.)"""
    return [f.id for f in help_troubleshoot.FLOWS.values() if kb.get(f.article_id).platform != "windows"]


ERROR_TEXT = {"auth": "HTTP 401", "permission": "HTTP 403", "security": "checksum mismatch"}


def snapshot_grid(seed=7):
    enums = {k: [v for v in vals if v != "unknown"] for k, vals in help_diagnostics.ENUMS.items() if k != "platform"}
    bools = {k: [True, False] for k in help_diagnostics.BOOLS}
    perms = {k: [v for v in vals if v != "unknown"] for k, vals in help_diagnostics.PERMISSIONS.items()}
    services = {k: [v for v in vals if v != "unknown"] for k, vals in help_diagnostics.SERVICES.items()}
    numbers = {"free_memory_gb": [0.5, 4.0, 16.0], "needed_memory_gb": [2.0, 8.0], "free_storage_gb": [1.0, 50.0],
               "needed_storage_gb": [4.0, 20.0], "installed_model_count": [0, 2]}
    errors = [None, *ERROR_TEXT]
    grid = [{}]
    for key, values in enums.items():
        grid += [{key: v} for v in values]
    for key, values in bools.items():
        grid += [{key: v} for v in values]
    for key, values in perms.items():
        grid += [{"permissions": {key: v}} for v in values]
    for key, values in services.items():
        grid += [{"services": {key: v}} for v in values]
    for key, values in numbers.items():
        grid += [{key: v} for v in values]
    grid += [{"last_error_category": e} for e in errors if e]
    rng = random.Random(seed)
    for _ in range(120):
        snap = {}
        for key, values in {**enums, **bools, **numbers}.items():
            if rng.random() < 0.5:
                snap[key] = rng.choice(values)
        for group, table in (("permissions", perms), ("services", services)):
            picked = {k: rng.choice(v) for k, v in table.items() if rng.random() < 0.45}
            if picked:
                snap[group] = picked
        error = rng.choice(errors)
        if error:
            snap["last_error_category"] = error
        grid.append(snap)
    return grid


def flow_cases(kb):
    cases = []
    for snap in snapshot_grid():
        python_input = {k: v for k, v in snap.items() if k != "last_error_category"}
        if "last_error_category" in snap:
            text = ERROR_TEXT[snap["last_error_category"]]
            assert help_errors.explain_error(text)["category"] == snap["last_error_category"]
            python_input["last_error"] = text
        normalized = help_diagnostics.normalize_snapshot(python_input)
        assert {k: v for k, v in normalized.items() if k not in ("snapshot_version", "last_error")} == \
            {k: v for k, v in python_input.items() if k != "last_error"}, snap
        results = {}
        for flow_id in phone_flows(kb):
            result = help_troubleshoot.run_flow(flow_id, normalized)
            actions = []
            for action in result["next_actions"]:
                if action["type"] == "instruction":
                    actions.append(["say", action["text"]])
                elif action["action"].startswith("android."):
                    actions.append(["nav", action["action"], dict(action["params"])])
            results[flow_id] = {"outcome": result["outcome"], "primary": result["primary"],
                                "steps": [[s["id"], s["status"]] for s in result["steps"]],
                                "actions": actions}
        cases.append({"snapshot": snap, "results": results})
    return cases


def build():
    kb, index = _kb()
    data = {"note": "Generated by scripts/gen_android_help_fixtures.py; do not edit.", "kb_version": kb.version,
            "phone_flows": phone_flows(kb), "search": search_cases(kb, index), "flows": flow_cases(kb)}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = build()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print("android/app/src/test/resources/help_parity.json is out of date: run scripts/gen_android_help_fixtures.py")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
