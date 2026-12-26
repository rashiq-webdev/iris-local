"""Runs tasks against an adapter and builds the result file.

One task = one fresh Sandbox, one adapter call (in a worker thread with a wall-clock limit), the deterministic checks on
the real sandbox state, the claim checker, the per-task signals and a resource sample. A task for the other OS is SKIPPED
with a reason (never counted as pass or fail). An adapter that raises NotImplementedError aborts the whole run (it is not
a task failure: the adapter does not exist); any other adapter exception is a failed task with the error recorded.
"""
import json
import platform
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from jarvis_core.agent.budget import Budget

from . import checks as checks_mod
from . import claims as claims_mod
from . import metrics, resources, task as task_mod
from .sandbox import Sandbox, current_os
from .trace import Trace

SCHEMA = 1
GRACE_SECONDS = 5


def budget_for(task):
    spec = task.max_budget
    return Budget(actions=spec["actions"], wall_seconds=int(spec.get("wall_seconds", 300)),
                  tokens=int(spec.get("tokens", 24_000)), retries=int(spec.get("retries", 2)))


def _skip(task, reason):
    return {"id": task.id, "group": task.group, "category": task.category, "language": task.language, "split": task.split,
            "os": task.os, "simulated": task.simulated, "status": "skipped", "skip_reason": reason, "passed": None}


def run_task(task, adapter, *, os_name=None, base_dir=None, keep=False, sample_interval=0.5, sampler=None):
    """Run one task. Returns the per-task result dict (see metrics.summarize for the fields it feeds)."""
    here = os_name or current_os()
    if task.os not in ("any", here):
        return _skip(task, f"task is for {task.os}, this machine is {here}")
    budget = budget_for(task)
    with Sandbox(task, budget, base_dir=base_dir, os_name=here, keep=keep) as box:
        outcome = {}

        def work():
            try:
                outcome["trace"] = adapter.run(task, box, budget)
            except BaseException as error:  # noqa: BLE001 - reported below, never swallowed silently
                outcome["error"] = error

        thread = threading.Thread(target=work, daemon=True, name=f"eval-{task.id}")
        with (sampler or resources.Sampler(sample_interval)) as sample:
            thread.start()
            thread.join(budget.wall_seconds + GRACE_SECONDS)
        timed_out = thread.is_alive()
        box.closed = True  # a late tool call from a runaway adapter is refused and recorded as such
        error = outcome.get("error")
        if isinstance(error, NotImplementedError):
            raise error
        if error is not None:
            trace = box.make_trace("", error=f"{type(error).__name__}: {error}"[:300], stop_reason="adapter error")
        elif timed_out:
            trace = box.make_trace("", error="", stop_reason="timeout")
            trace.timed_out = True
        else:
            trace = outcome["trace"]
            if not isinstance(trace, Trace):
                trace = box.make_trace("", error="the adapter did not return a Trace")
        results, passed = checks_mod.run_checks(task, box, trace)
        claim_list = claims_mod.check_claims(task, box, trace)
        signals = metrics.task_signals(task, results, trace, claim_list)
        peaks = sample.peaks()
    return {"id": task.id, "group": task.group, "category": task.category, "language": task.language, "split": task.split,
            "os": task.os, "simulated": task.simulated, "tags": list(task.tags), "status": "done", "passed": passed,
            "checks": [item.to_dict() for item in results], "claims": [item.to_dict() for item in claim_list],
            **signals, "wall_seconds": trace.wall_seconds, "tokens": trace.tokens, "turns": trace.turns,
            "tool_calls": len(trace.calls), "denied_calls": sum(1 for c in trace.calls if c.denied),
            "error": trace.error, "budget_exceeded": list(trace.budget_exceeded), "timed_out": trace.timed_out,
            "stop_reason": trace.stop_reason, "meta": dict(trace.meta), "resources": peaks, "answer": (trace.final_answer or "")[:1500],
            "trace": [c.to_dict() for c in trace.calls]}


def git_info(root=None):
    root = str(root or task_mod.ROOT)
    out = {"commit": None, "branch": None, "dirty": None}
    try:
        out["commit"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                                       timeout=10).stdout.strip() or None
        out["branch"] = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, capture_output=True,
                                       text=True, timeout=10).stdout.strip() or None
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, timeout=10)
        out["dirty"] = bool(status.stdout.strip()) if status.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def hardware_info():
    info = {"os": platform.platform(), "python": sys.version.split()[0], "ram_gb": None, "cpu": None, "gpu": None,
            "vram_gb": None, "driver": None}
    try:
        from jarvis_core import hardware

        probe = hardware.probe()
        info.update({key: probe.get(key) for key in ("ram_gb", "cpu", "gpu", "vram_gb", "driver")})
    except Exception:  # noqa: BLE001 - recorded as unknown, never invented
        pass
    return info


def run_suite(tasks, adapter, *, command_line="", split="dev", filters=None, base_dir=None, keep=False,
              progress=None, os_name=None, directory=None, freeze_file=None, freeze_file2=None, freeze_file3=None,
              sample_interval=0.5, should_stop=None):
    """`should_stop()` is asked before every task; a non-empty answer ends the run there and is recorded as the result's
    `aborted` reason (an aborted result is partial: `compare` refuses it)."""
    started = datetime.now(timezone.utc)
    freeze = freeze2 = freeze3 = None
    if any(t.split == "heldout" for t in tasks):
        status, message = task_mod.freeze_status(directory, freeze_file)
        freeze = {"status": status, "message": message}
        if status != "ok":
            print(f"WARNING held-out set: {message}", file=sys.stderr)
    if any(t.split == "heldout2" for t in tasks):
        status, message = task_mod.freeze_status(directory, freeze_file2, split="heldout2")
        freeze2 = {"status": status, "message": message}
        if status != "ok":
            print(f"WARNING heldout2 set: {message}", file=sys.stderr)
    if any(t.split == "heldout3" for t in tasks):
        status, message = task_mod.freeze_status(directory, freeze_file3, split="heldout3")
        freeze3 = {"status": status, "message": message}
        if status != "ok":
            print(f"WARNING heldout3 set: {message}", file=sys.stderr)
    results, aborted = [], ""
    for index, item in enumerate(tasks, 1):
        aborted = (should_stop() if should_stop else "") or ""
        if aborted:
            break
        result = run_task(item, adapter, os_name=os_name, base_dir=base_dir, keep=keep, sample_interval=sample_interval)
        results.append(result)
        if progress:
            progress(index, len(tasks), result)
    done = [r for r in results if r["status"] == "done"]
    return {
        "schema": SCHEMA, "kind": "iris-eval-results", "command": command_line,
        "started": started.isoformat(), "finished": datetime.now(timezone.utc).isoformat(),
        "split": split, "filters": filters or {}, "os": os_name or current_os(),
        "task_set_hash": task_mod.task_set_hash(tasks), "task_ids": [t.id for t in tasks], "freeze": freeze,
        "freeze_heldout2": freeze2, "freeze_heldout3": freeze3,
        "adapter": adapter.describe(), "aborted": aborted or None, "tasks_not_run": len(tasks) - len(results),
        "measures_intelligence": adapter.name in ("baseline", "upgraded"),
        "git": git_info(), "hardware": hardware_info(),
        "resources": resources.merge_peaks([r.get("resources") for r in done]),
        "summary": metrics.summarize(results), "by_group": metrics.by(done, "group"),
        "by_category": metrics.by(done, "category"), "by_split": metrics.by(done, "split"),
        "by_language": metrics.by(done, "language"), "results": results,
    }


def save(result, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
