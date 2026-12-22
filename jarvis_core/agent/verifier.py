"""Completion verification: a plan is complete only when observed evidence meets every step's criteria.

The model saying "done" is a claim, never evidence. Observations are what the broker and the tools actually returned:
    {"step": "s1", "tool": "write_file", "args": {...}, "ok": True, "result": "...", "error": "", "denied": False}
Criteria kinds (deterministic, no model):
    tool_ok       {"tool": name}                       a call to that tool succeeded and was not denied
    file_exists   {"path": p}                          the file exists now
    file_contains {"path": p, "text": t}               the file holds the text now
    output_matches{"regex": r, "tool": name (optional)} a successful result matches
    command_ran   {}                                   a command of the step ran to its end, whatever its exit code (set by the
                                                       loop on a step that only looks at what fails; never on the last step)
    not_denied    {}                                   no call for the step was denied
    judge         {"question": q}                      a criterion no rule can decide: only a caller-supplied `judge` hook
                                                       may meet it (orchestrator.verify_output with a model behind it);
                                                       without a hook, or when the hook cannot decide, it is NOT met
A step with no criteria needs at least one successful observation tagged with its id.
"""
import os
import re
from dataclasses import dataclass, field


@dataclass
class Verdict:
    complete: bool
    unmet: list = field(default_factory=list)       # step ids whose criteria are not met
    denied: list = field(default_factory=list)      # step ids where the broker denied a call (never worked around)
    evidence: dict = field(default_factory=dict)    # step id -> short list of what satisfied it
    contradiction: bool = False                     # the model claimed done but the evidence says otherwise
    reason: str = ""


def _good(obs):
    return bool(obs.get("ok")) and not obs.get("denied")


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read(2_000_000)


def check(criterion, observations, step_id, exists=os.path.exists, read=_read, judge=None):
    """(met, evidence text) for one criterion."""
    kind = criterion.get("kind")
    mine = [o for o in observations if o.get("step") in (step_id, None, "")] or observations
    if kind == "judge":
        if judge is None:
            return False, "needs a judge and none is available"
        try:
            verdict = judge(criterion, step_id, [o for o in observations if o.get("step") == step_id])
        except Exception as error:  # noqa: BLE001 - a broken judge never counts as a yes
            return False, f"the judge failed ({type(error).__name__})"
        return verdict is True, "the judge agreed" if verdict is True else (
            "the judge said no" if verdict is False else "the judge could not decide")
    if kind == "tool_ok":
        hit = next((o for o in mine if o.get("tool") == criterion.get("tool") and _good(o)), None)
        return bool(hit), f"{criterion.get('tool')} succeeded" if hit else f"no successful {criterion.get('tool')} call"
    if kind == "file_exists":
        path = str(criterion.get("path", ""))
        return bool(path) and exists(path), f"{path} exists" if path and exists(path) else f"{path} is missing"
    if kind == "file_contains":
        path, text = str(criterion.get("path", "")), str(criterion.get("text", ""))
        try:
            ok = bool(path) and exists(path) and text in read(path)
        except OSError:
            ok = False
        return ok, f"{path} contains the text" if ok else f"{path} lacks the text"
    if kind == "output_matches":
        try:
            pattern = re.compile(str(criterion.get("regex", "")))
        except re.error:
            return False, "bad regex"
        tool = criterion.get("tool")
        hit = next((o for o in mine if _good(o) and (not tool or o.get("tool") == tool)
                    and pattern.search(str(o.get("result", "")))), None)
        return bool(hit), "output matched" if hit else "no output matched"
    if kind == "command_ran":
        hit = any(o.get("ran") and not o.get("denied") for o in observations if o.get("step") == step_id)
        return hit, "the command ran" if hit else "no command ran"
    if kind == "not_denied":
        denied = any(o.get("denied") for o in mine)
        return not denied, "a call was denied" if denied else "nothing denied"
    return False, f"unknown criterion {kind}"   # an unknown kind never counts as met


def verify(plan, observations, claimed_done=False, exists=os.path.exists, read=_read, judge=None):
    unmet, denied, evidence = [], [], {}
    for step in plan.steps:
        if step.status == "skipped":
            continue
        mine = [o for o in observations if o.get("step") == step.id]
        if any(o.get("denied") for o in mine):
            denied.append(step.id)
        proofs = []
        if step.criteria:
            met = True
            for criterion in step.criteria:
                ok, why = check(criterion, observations, step.id, exists, read, judge)
                proofs.append(why)
                met = met and ok
        else:
            met = any(_good(o) for o in mine)
            proofs.append("a tool call succeeded" if met else "no successful call recorded")
        evidence[step.id] = proofs
        if not met or step.id in denied:
            unmet.append(step.id)
    complete = not unmet
    reason = "all steps have evidence" if complete else "not met: " + ", ".join(unmet)
    return Verdict(complete=complete, unmet=unmet, denied=denied, evidence=evidence,
                   contradiction=bool(claimed_done and not complete), reason=reason)
