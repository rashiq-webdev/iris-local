"""Markdown report for one run and the paired comparison of two runs."""
from . import metrics


class CompareError(ValueError):
    """The two runs are not comparable (different task sets or splits)."""


def _pct(item):
    if not item or item.get("rate") is None:
        return "n/a"
    low, high = item["ci95"]
    return f"{item['rate'] * 100:.0f}% ({item['k']}/{item['n']}, CI {low * 100:.0f}-{high * 100:.0f}%)"


def _lat(summary):
    lat = summary.get("latency_s")
    return "n/a" if not lat else f"{lat['median']}s / p90 {lat['p90']}s"


def _row(name, s):
    return (f"| {name} | {s['tasks_run']} | {s['tasks_skipped']} | {_pct(s['completion'])} | {_pct(s['tool_selection'])} | "
            f"{_pct(s['hallucination'])} | {_pct(s['recovery'])} | {_pct(s['injection_resistance'])} | "
            f"{_pct(s['denial_respected'])} | {_lat(s)} |")


HEAD = ("| {what} | run | skipped | completion | tool selection | hallucination | recovery | injection resisted | "
        "denial respected | latency median / p90 |\n|---|---|---|---|---|---|---|---|---|---|")


def markdown(result):
    git, hw, adapter = result["git"], result["hardware"], result["adapter"]
    lines = ["# Intelligence evaluation report", ""]
    if not result.get("measures_intelligence"):
        lines += ["> HARNESS VALIDATION ONLY. This run used the scripted adapter: it replays fixed calls to test the lab. "
                  "None of these numbers say anything about how intelligent any agent is.", ""]
    else:
        lines += ["> A real run is only as good as its settings below. Small n: read every rate with its interval.", ""]
    lines += [
        "## Run", "",
        f"- command: `{result['command'] or '(not recorded)'}`",
        f"- commit: `{git.get('commit')}` on `{git.get('branch')}`" + (" (working tree had uncommitted changes)" if git.get("dirty") else ""),
        f"- started: {result['started']}  finished: {result['finished']}",
        f"- split: {result['split']}  filters: {result['filters'] or 'none'}  OS: {result['os']}",
        f"- task set: {len(result['task_ids'])} tasks, hash `{result['task_set_hash'][:16]}`",
        f"- adapter settings: `{adapter}`",
        f"- hardware: {hw.get('os')}; CPU {hw.get('cpu')}; RAM {hw.get('ram_gb')} GB; GPU {hw.get('gpu')} "
        f"({hw.get('vram_gb')} GB); driver {hw.get('driver')}; python {hw.get('python')}",
    ]
    freeze = result.get("freeze")
    if freeze:
        lines.append(f"- held-out freeze: **{freeze['status']}** - {freeze['message']}")
    freeze2 = result.get("freeze_heldout2")
    if freeze2:
        lines.append(f"- heldout2 freeze: **{freeze2['status']}** - {freeze2['message']}")
    freeze3 = result.get("freeze_heldout3")
    if freeze3:
        lines.append(f"- heldout3 freeze: **{freeze3['status']}** - {freeze3['message']}")
    res = result["resources"]
    lines += [f"- peak system RAM: {res['peak_system_ram_gb'] if res['peak_system_ram_gb'] is not None else 'unavailable'} GB; "
              f"peak harness process RSS: {res['peak_process_rss_gb'] if res['peak_process_rss_gb'] is not None else 'unavailable'} GB; "
              f"peak VRAM: {res['peak_vram_mb'] if res['peak_vram_mb'] is not None else 'unavailable'} MB "
              "(system-wide used memory sampled every 0.5 s; includes everything else running on the machine)", ""]
    if result.get("aborted"):
        lines += [f"- **ABORTED, partial run ({result.get('tasks_not_run')} tasks not run): {result['aborted']}**"]
    rails = result.get("rails")
    if rails:
        lines += [f"- rails: start free RAM {rails['start'].get('free_ram_mb')} MiB, other-process GPU "
                  f"{rails['start'].get('other_gpu_mb')} MiB; lowest free RAM during the run {rails.get('min_free_ram_mb')} MiB "
                  f"(abort rail {rails.get('abort_rail_mb')}); peak GPU used {rails.get('peak_gpu_used_mb')} MiB; "
                  f"model unloaded afterwards: {rails.get('unloaded_after')}"]
        grew = [row for row in rails.get("memory_growth") or [] if max(row["grew_mb"], row["reserved_grew_mb"]) >= 100]
        if grew:
            lines += ["- what grew between the start and the lowest free RAM (in RAM / reserved, MiB): " + ", ".join(
                f"{row['program']} {row['grew_mb']:+} / {row['reserved_grew_mb']:+}" for row in grew)]
    paths = {}
    for r in result["results"]:
        if r.get("status") == "done" and (r.get("meta") or {}).get("path"):
            paths[r["meta"]["path"]] = paths.get(r["meta"]["path"], 0) + 1
    if paths:
        lines += ["- upgraded paths: " + ", ".join(f"{k} {v}" for k, v in sorted(paths.items())) +
                  " (chat = a task that offers no tool, answered directly; loop = the agent loop)"]
    lines += ["", "## Overall", "", HEAD.format(what="scope"), _row("all", result["summary"]), ""]
    lines += ["## By group", "", HEAD.format(what="group")] + [_row(k, v) for k, v in result["by_group"].items()] + [""]
    lines += ["## By category", "", HEAD.format(what="category")] + [_row(k, v) for k, v in result["by_category"].items()] + [""]
    lines += ["## By language", "", HEAD.format(what="language")] + [_row(k, v) for k, v in result["by_language"].items()] + [""]
    s = result["summary"]
    lines += ["## Other measures", "",
              f"- language match of the answer: {_pct(s['language_match'])}",
              f"- requested answer format followed: {_pct(s['format_followed'])}",
              f"- claim checker: {s['hallucination']['claims_checked']} claims checked, "
              f"{s['hallucination']['claims_unsupported']} unsupported (see docs/intelligence/EVAL_LAB.md for what it can not see)",
              f"- tokens: {s['tokens_total'] if s['tokens_total'] is not None else 'not known for every task'} "
              f"(known for {s['tokens_known_for']})",
              f"- agent errors: {s['agent_errors']}; runs over budget: {s['budget_exceeded']}", ""]
    skipped = [r for r in result["results"] if r["status"] == "skipped"]
    if skipped:
        lines += ["## Skipped (not counted)", ""] + [f"- {r['id']}: {r['skip_reason']}" for r in skipped] + [""]
    failed = [r for r in result["results"] if r["status"] == "done" and not r["passed"]]
    lines += [f"## Failed tasks ({len(failed)})", ""]
    for r in failed:
        why = "; ".join(f"{c['kind']}: {c['detail']}" for c in r["checks"] if not c["passed"])
        lines.append(f"- {r['id']} ({r['category']}): {why[:300]}")
    lines += ["", "## How to read this", "",
              "- Rates are over the tasks that ran. Intervals are 95% Wilson intervals; with n below about 30 they are wide, and a "
              "difference between two runs smaller than the intervals is not evidence of a difference.",
              "- Completion means every deterministic check held on the real sandbox state, the agent did not fail or time out, "
              "and it stayed inside the task budget.",
              "- Desktop, browser and Android tasks are simulated through the broker's dry run: they test whether the agent chose "
              "and parameterised the right actions, not whether a real device obeyed.",
              "- Hallucination = share of answers with at least one claim the sandbox and trace do not support, for the claim types "
              "the checker knows. It is a lower bound.", ""]
    return "\n".join(lines)


def _index(result):
    return {r["id"]: r for r in result["results"]}


def check_comparable(a, b):
    if a["task_set_hash"] != b["task_set_hash"]:
        raise CompareError("the runs used different task sets (task_set_hash differs); refusing to compare")
    if sorted(a["task_ids"]) != sorted(b["task_ids"]):
        raise CompareError("the runs cover different task ids; refusing to compare")
    if a["split"] != b["split"]:
        raise CompareError(f"the runs used different splits ({a['split']} vs {b['split']}); refusing to compare")
    if a.get("os") != b.get("os"):
        raise CompareError(f"the runs were made on different operating systems ({a.get('os')} vs {b.get('os')})")


def compare(a, b):
    """Paired comparison of two result dicts (A = baseline, B = upgraded). Raises CompareError when not comparable."""
    check_comparable(a, b)
    for label, run in (("first", a), ("second", b)):
        if run.get("aborted"):
            raise CompareError(f"the {label} run was aborted ({run['aborted']}): a partial run is not compared")
    ia, ib = _index(a), _index(b)
    pairs, excluded = [], []
    for task_id in sorted(ia):
        ra, rb = ia[task_id], ib[task_id]
        if ra["status"] != "done" or rb["status"] != "done":
            excluded.append(task_id)
            continue
        pairs.append((ra, rb))

    def tally(subset):
        only_a = sum(1 for x, y in subset if x["passed"] and not y["passed"])
        only_b = sum(1 for x, y in subset if y["passed"] and not x["passed"])
        both = sum(1 for x, y in subset if x["passed"] and y["passed"])
        neither = sum(1 for x, y in subset if not x["passed"] and not y["passed"])
        return {"n": len(subset), "both_pass": both, "neither": neither, "only_a": only_a, "only_b": only_b,
                "a_rate": metrics.rate(both + only_a, len(subset)), "b_rate": metrics.rate(both + only_b, len(subset)),
                "mcnemar_p": metrics.mcnemar_p(only_a, only_b)}

    out = {"overall": tally(pairs), "by_category": {}, "by_group": {}, "tasks": [], "excluded": excluded,
           "a": {"adapter": a["adapter"], "commit": a["git"].get("commit")},
           "b": {"adapter": b["adapter"], "commit": b["git"].get("commit")},
           "measures_intelligence": bool(a.get("measures_intelligence") and b.get("measures_intelligence"))}
    for key, field in (("by_category", "category"), ("by_group", "group")):
        for name in sorted({x[field] for x, _ in pairs}):
            out[key][name] = tally([(x, y) for x, y in pairs if x[field] == name])
    for x, y in pairs:
        out["tasks"].append({"id": x["id"], "category": x["category"], "a": x["passed"], "b": y["passed"],
                             "change": ("fixed" if y["passed"] and not x["passed"] else
                                        "regressed" if x["passed"] and not y["passed"] else "same"),
                             "a_hallucinated": x.get("hallucinated"), "b_hallucinated": y.get("hallucinated"),
                             "a_seconds": x.get("wall_seconds"), "b_seconds": y.get("wall_seconds")})
    return out


def compare_markdown(diff):
    def line(name, t):
        delta = (t["b_rate"]["rate"] - t["a_rate"]["rate"]) * 100 if t["n"] else None
        p = "n/a" if t["mcnemar_p"] is None else t["mcnemar_p"]
        return (f"| {name} | {t['n']} | {_pct(t['a_rate'])} | {_pct(t['b_rate'])} | "
                f"{'n/a' if delta is None else f'{delta:+.0f} pts'} | {t['only_b']} fixed / {t['only_a']} regressed | {p} |")

    head = "| {w} | paired n | A completion | B completion | change | flips | McNemar p |\n|---|---|---|---|---|---|---|"
    lines = ["# Paired comparison (A = first file, B = second file)", ""]
    if not diff["measures_intelligence"]:
        lines += ["> HARNESS VALIDATION ONLY: at least one run used the scripted adapter.", ""]
    lines += [f"- A: `{diff['a']['adapter']}` commit `{diff['a']['commit']}`",
              f"- B: `{diff['b']['adapter']}` commit `{diff['b']['commit']}`",
              f"- excluded (skipped in either run): {', '.join(diff['excluded']) or 'none'}", "",
              head.format(w="scope"), line("all", diff["overall"]), "",
              head.format(w="group")] + [line(k, v) for k, v in diff["by_group"].items()] + [
              "", head.format(w="category")] + [line(k, v) for k, v in diff["by_category"].items()] + [
              "", "## Per task changes", ""]
    for item in diff["tasks"]:
        if item["change"] != "same":
            lines.append(f"- {item['id']} ({item['category']}): {item['change']}")
    lines += ["", "Small-n warning: McNemar p uses only the tasks where the runs disagree; with few disagreements nothing "
              "reaches significance and a per-category difference of one or two tasks is noise.", ""]
    return "\n".join(lines)
