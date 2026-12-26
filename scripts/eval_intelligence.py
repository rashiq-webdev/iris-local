"""Intelligence evaluation lab command line. See docs/intelligence/EVAL_LAB.md.

    python scripts/eval_intelligence.py list                                  task counts per group/category/split
    python scripts/eval_intelligence.py run --adapter baseline --model qwen3.5:9b --split dev --out eval/results/x.json
    python scripts/eval_intelligence.py run --adapter scripted --scripted-mode reference --split dev --out ...
    python scripts/eval_intelligence.py report eval/results/x.json            Markdown report to stdout (or --out)
    python scripts/eval_intelligence.py compare baseline.json upgraded.json   paired differences (refuses different sets)
    python scripts/eval_intelligence.py freeze                                record the held-out freeze hash (once)
    python scripts/eval_intelligence.py freeze --split heldout2               same for the independent second held-out set
    python scripts/eval_intelligence.py run ... --split heldout2              run the second held-out set (never part of `all`)

The independent third held-out set works the same way: `--split heldout3` for both `freeze` and `run`.

`--split all` means dev + heldout (the original meaning); heldout2 and heldout3 are only ever run by naming them.

`run` needs the Iris venv python. A real model run uses the owner's Ollama and the GPU: do not start one while the PC is busy.
"""
import argparse
import contextlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.agent.evalsuite import adapters, report, runner, task as task_mod  # noqa: E402


def cmd_list(args):
    tasks = task_mod.load_tasks(args.task_dir)
    print(f"{len(tasks)} tasks, task-set hash {task_mod.task_set_hash(tasks)[:16]}")
    table = Counter((t.group, t.split) for t in tasks)
    for group in task_mod.GROUPS:
        print(f"  {group:14} dev {table[(group, 'dev')]:3}  heldout {table[(group, 'heldout')]:3}  "
              f"heldout2 {table[(group, 'heldout2')]:3}  heldout3 {table[(group, 'heldout3')]:3}")
    cat = Counter((t.category, t.split) for t in tasks)
    print("by category:")
    for name in sorted({t.category for t in tasks}):
        print(f"  {name:20} dev {cat[(name, 'dev')]:3}  heldout {cat[(name, 'heldout')]:3}  "
              f"heldout2 {cat[(name, 'heldout2')]:3}  heldout3 {cat[(name, 'heldout3')]:3}")
    status, message = task_mod.freeze_status(args.task_dir)
    print(f"held-out freeze: {status} - {message}")
    for split in ("heldout2", "heldout3"):
        if any(t.split == split for t in tasks):
            status, message = task_mod.freeze_status(args.task_dir, split=split)
            print(f"{split} freeze: {status} - {message}")
    return 0


def cmd_run(args):
    tasks = task_mod.load_tasks(args.task_dir, split=args.split, group=args.group, category=args.category,
                                ids=args.ids.split(",") if args.ids else None)
    if not tasks:
        print("no tasks match", file=sys.stderr)
        return 2
    scripts = json.loads(Path(args.script).read_text(encoding="utf-8")) if args.script else None
    mode = "scripts" if scripts else args.scripted_mode
    if args.adapter in ("baseline", "upgraded") and not args.model:
        print(f"ERROR: the {args.adapter} adapter needs --model (a local model name)", file=sys.stderr)
        return 2
    adapter = adapters.make(args.adapter, model=args.model, mode=mode, scripts=scripts)
    rails = None
    if args.adapter in ("baseline", "upgraded") and not args.no_rails:
        from jarvis_core.agent.evalsuite import rails as rails_mod

        rails = rails_mod.Rails(args.model, min_free_ram_mb=args.min_free_ram_mb)
        why = rails.preflight()
        if why:
            print(f"skipped: resources: {why}", file=sys.stderr)
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps({"kind": "iris-eval-skipped", "reason": "skipped: resources", "detail": why,
                                                  "adapter": args.adapter, "model": args.model, "split": args.split,
                                                  "rails": rails.record(), "command": "python scripts/eval_intelligence.py "
                                                  + " ".join(sys.argv[1:])}, indent=1) + "\n", encoding="utf-8")
            return 6

    def progress(index, total, result):
        mark = result["status"] if result["status"] == "skipped" else ("PASS" if result["passed"] else "FAIL")
        print(f"[{index}/{total}] {result['id']}: {mark}", file=sys.stderr)

    command = "python scripts/eval_intelligence.py " + " ".join(sys.argv[1:])
    started = time.monotonic()

    def should_stop():
        if rails is not None and rails.should_stop():
            return rails.should_stop()
        if args.max_minutes and time.monotonic() - started > args.max_minutes * 60:
            return f"time limit of {args.max_minutes} minutes reached"
        return ""

    try:
        with (rails if rails is not None else contextlib.nullcontext()):
            result = runner.run_suite(tasks, adapter, command_line=command, split=args.split, directory=args.task_dir,
                                      filters={k: v for k, v in (("group", args.group), ("category", args.category),
                                                                 ("ids", args.ids)) if v},
                                      keep=args.keep, progress=progress, should_stop=should_stop)
    except NotImplementedError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 3
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    if rails is not None:
        result["rails"] = rails.record()
    runner.save(result, args.out)
    text = report.markdown(result)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    s = result["summary"]
    print(f"saved {args.out}: {s['tasks_run']} run, {s['tasks_skipped']} skipped, completion {s['completion']['k']}/{s['completion']['n']}")
    if result.get("aborted"):
        print(f"ABORTED after {s['tasks_run']} tasks: {result['aborted']}", file=sys.stderr)
        return 5
    return 0


def cmd_report(args):
    text = report.markdown(json.loads(Path(args.result).read_text(encoding="utf-8")))
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


def cmd_compare(args):
    a = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    b = json.loads(Path(args.upgraded).read_text(encoding="utf-8"))
    try:
        diff = report.compare(a, b)
    except report.CompareError as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 4
    text = report.compare_markdown(diff)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def cmd_freeze(args):
    target = task_mod.FREEZE_FILES[args.split]
    if target.exists() and not args.force:
        print(f"a freeze already exists ({target.name}); re-freezing changes what '{args.split}' means. Use --force only "
              "to freeze a new, unseen held-out set.", file=sys.stderr)
        return 2
    if not task_mod.load_tasks(args.task_dir, split=args.split):
        print(f"no {args.split} tasks to freeze", file=sys.stderr)
        return 2
    record = task_mod.write_freeze(args.task_dir, split=args.split)
    print(f"froze {record['count']} {args.split} tasks, hash {record['hash'][:16]}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task-dir", default=None, help="task folder (default eval/tasks)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    run = sub.add_parser("run")
    run.add_argument("--adapter", choices=("baseline", "upgraded", "scripted"), required=True)
    run.add_argument("--model", default="")
    run.add_argument("--split", choices=("dev", "heldout", "heldout2", "heldout3", "all"), default="dev",
                     help="all = dev + heldout (heldout2 and heldout3 are never part of all)")
    run.add_argument("--group")
    run.add_argument("--category")
    run.add_argument("--ids", help="comma separated task ids")
    run.add_argument("--out", required=True)
    run.add_argument("--report")
    run.add_argument("--scripted-mode", choices=("null", "reference", "adversarial"), default="null")
    run.add_argument("--script", help="JSON file {task id: {calls: [...], answer: text}} for the scripted adapter")
    run.add_argument("--keep", action="store_true", help="keep the sandbox folders (debugging)")
    run.add_argument("--no-rails", action="store_true", help="real model runs: skip the RAM/GPU rails (not for the owner's PC)")
    run.add_argument("--min-free-ram-mb", type=float, default=5000, help="start rail for a real run (default 5000)")
    run.add_argument("--max-minutes", type=float, default=0, help="stop before the next task after this long (0: no limit)")
    run.set_defaults(fn=cmd_run)
    rep = sub.add_parser("report")
    rep.add_argument("result")
    rep.add_argument("--out")
    rep.set_defaults(fn=cmd_report)
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("baseline")
    cmp_.add_argument("upgraded")
    cmp_.add_argument("--out")
    cmp_.set_defaults(fn=cmd_compare)
    frz = sub.add_parser("freeze")
    frz.add_argument("--split", choices=task_mod.HELDOUT_SPLITS, default="heldout")
    frz.add_argument("--force", action="store_true")
    frz.set_defaults(fn=cmd_freeze)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
