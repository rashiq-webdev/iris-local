"""Jarvis Companion monitoring conditions: small declarative rules a user sets per device ("PC battery below 20%").

A rule is {id, name, metric, op, threshold, enabled}. `metric` and `op` come from the closed set METRICS below, `threshold` is a number
within that metric's bounds. No code, no expressions, no shell, no URLs. At most MAX_RULES per owner. They are evaluated by the server's
existing 30-second background tick (voice_call_server.gpu_loop -> companion_personal.tick) from values Jarvis already measures; an
unknown value (the probe could not tell) neither fires nor re-arms a rule. A rule fires once when its condition turns true (edge
triggered) and again only after it was seen false: one event per change, never one per tick.
"""
import math
import re
import secrets

from . import companion_prefs as prefs
from . import state
from .branding import ASSISTANT_NAME

MAX_RULES = 10
ID = re.compile(r"^[0-9a-f]{8}$")

# metric -> (label, unit, allowed ops, low, high, whole numbers only)
METRICS = {
    "pc_battery_percent": ("PC battery", "%", ("below", "above"), 1, 99, True),
    "pc_disk_free_gb": ("Free space on the PC's system drive", "GB", ("below",), 1, 5000, False),
    "pending_approvals": ("Requests waiting for your approval", "", ("above",), 0, 50, True),
    "failed_tasks_1h": (f"{ASSISTANT_NAME} tasks that failed in the last hour", "", ("above",), 0, 50, True),
    "claude_needs_you": ("Claude Code sessions waiting for you", "", ("above",), 0, 20, True),
    "codex_needs_you": ("Codex sessions waiting for you", "", ("above",), 0, 20, True),
}


def vocabulary():
    """What the screens may offer: {metric: {label, unit, ops, min, max}}."""
    return {name: {"label": label, "unit": unit, "ops": list(ops), "min": low, "max": high}
            for name, (label, unit, ops, low, high, _) in METRICS.items()}


class Invalid(ValueError):
    pass


def clean_rule(raw, *, rule_id=None):
    if not isinstance(raw, dict):
        raise Invalid("A rule must be an object.")
    metric = raw.get("metric")
    if not isinstance(metric, str) or metric not in METRICS:
        raise Invalid("metric must be one of: " + ", ".join(METRICS) + ".")
    label, unit, ops, low, high, whole = METRICS[metric]
    op = raw.get("op")
    if not isinstance(op, str) or op not in ops:
        raise Invalid(f"op for {metric} must be one of: {', '.join(ops)}.")
    threshold = raw.get("threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        raise Invalid("threshold must be a number.")
    if whole and float(threshold) != int(threshold):
        raise Invalid("threshold must be a whole number.")
    if not low <= threshold <= high:
        raise Invalid(f"threshold for {metric} must be between {low} and {high}.")
    name = raw.get("name", "")
    if not isinstance(name, str):
        raise Invalid("name must be text.")
    name = " ".join(re.sub(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]", " ", name).split())[:60]
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise Invalid("enabled must be true or false.")
    return {"id": rule_id or secrets.token_hex(4), "name": name or f"{label} {op} {threshold}{unit}", "metric": metric, "op": op,
            "threshold": int(threshold) if whole else float(threshold), "enabled": enabled}


def listing(owner):
    return [dict(item) for item in prefs.load(owner)["rules"] if isinstance(item, dict)]


def add(owner, raw):
    rule = clean_rule(raw)
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        if len(document["rules"]) >= MAX_RULES:
            raise Invalid(f"At most {MAX_RULES} monitoring rules per device.")
        document["rules"].append(rule)
        prefs.save(document)
    state.audit("companion_rules", "add", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20],
                                           "metric": rule["metric"]})
    return rule


def change(owner, rule_id, raw):
    if not isinstance(rule_id, str) or not ID.match(rule_id):
        raise Invalid("That rule id isn't valid.")
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        for index, item in enumerate(document["rules"]):
            if isinstance(item, dict) and item.get("id") == rule_id:
                rule = clean_rule({**item, **raw}, rule_id=rule_id)
                document["rules"][index] = rule
                document["state"].pop("rule:" + rule_id, None)  # a changed rule starts disarmed-unknown
                prefs.save(document)
                state.audit("companion_rules", "change", {"owner": prefs.owner_kind(owner),
                                                          "device": prefs.device_of(owner)[:20], "metric": rule["metric"]})
                return rule
    raise LookupError("No such rule.")


def remove(owner, rule_id):
    if not isinstance(rule_id, str) or not ID.match(rule_id):
        raise Invalid("That rule id isn't valid.")
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        kept = [item for item in document["rules"] if not (isinstance(item, dict) and item.get("id") == rule_id)]
        gone = len(document["rules"]) - len(kept)
        if gone:
            document["rules"] = kept
            document["state"].pop("rule:" + rule_id, None)
            prefs.save(document)
    state.audit("companion_rules", "remove", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20], "found": bool(gone)})
    return gone


def holds(rule, value):
    """Whether the rule's condition is true for this measured value (None when the value is unknown)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value < rule["threshold"] if rule["op"] == "below" else value > rule["threshold"]


def describe(rule, value):
    label, unit, *_ = METRICS[rule["metric"]]
    shown = f"{value:g}" if isinstance(value, float) else str(value)
    return f"{rule['name']}: {label} is {shown}{unit} ({rule['op']} {rule['threshold']}{unit})."


def evaluate(owner, probes, publish):
    """One tick for one owner: `probes` is {metric: number or None}; `publish(rule, text)` is called once for each rule whose
    condition just turned true. Returns the number published. Edge state is kept in the owner's document so a restart does not
    repeat an alert that already went out."""
    fired = 0
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        changed = False
        for rule in document["rules"]:
            if not isinstance(rule, dict) or not rule.get("enabled") or rule.get("metric") not in METRICS:
                continue
            truth = holds(rule, probes.get(rule["metric"]))
            if truth is None:
                continue  # unknown is not false: no alert and no re-arm
            key = "rule:" + rule["id"]
            was = document["state"].get(key) is True
            if truth and not was:
                try:
                    publish(rule, describe(rule, probes[rule["metric"]]))
                except Exception as error:  # noqa: BLE001 - not delivered: stay unarmed so the next tick tries again
                    state.audit("companion_rules", "publish_failed", {"error": str(error)[:120]})
                    continue
                document["state"][key] = True
                changed = True
                fired += 1
            elif not truth and was:
                document["state"][key] = False
                changed = True
        if changed:
            prefs.save(document)
    return fired
