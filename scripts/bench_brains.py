"""Measure the INSTALLED Ollama models one at a time, within safety rails (jarvis_core/agent/brainbench.py).

    python scripts/bench_brains.py --list            # what would be measured; loads nothing
    python scripts/bench_brains.py                   # run, write eval/results/brainbench-<date>.json and the docs table
    python scripts/bench_brains.py --only qwen3.5:2b
    python scripts/bench_brains.py --render eval/results/brainbench-2026-12-18.json   # rebuild docs from a real result

Never pulls or downloads a model, never touches Iris's settings, never starts or restarts a server. If Ollama is not
reachable it says so and exits with status 2. A resource rail that trips records "skipped: resources" and stops the run.
"""
import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis_core.agent import brainbench  # noqa: E402

DEFAULT_URL = "http://127.0.0.1:11436"  # the Ollama listener the Iris server uses (jarvis_core/models.py ENDPOINT)


def _git(*args):
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def machine(engine, monitor, limits, url):
    import platform

    cpu = platform.processor()
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except Exception:  # noqa: BLE001
        pass
    row = monitor._smi("name")
    return {"date": date.today().isoformat(), "commit": _git("rev-parse", "--short", "HEAD"),
            "branch": _git("rev-parse", "--abbrev-ref", "HEAD"), "ollama_version": engine.version(),
            "ollama_url": url, "gpu": row[0] if row else None, "gpu_total_mb": monitor.gpu_total_mb(),
            "driver": monitor.driver(), "cpu": cpu,
            "ram_total_mb": round(monitor.ram_total_mb() or 0), "ram_free_at_start_mb": round(monitor.ram_free_mb() or 0),
            "num_ctx": limits.num_ctx, "real_run": True,
            "limits": {"min_free_ram_mb": limits.min_free_ram_mb, "max_other_gpu_mb": limits.max_other_gpu_mb,
                       "abort_free_ram_mb": limits.abort_free_ram_mb, "global_limit_s": limits.global_limit_s,
                       "runs": limits.runs}}


def write_docs(result):
    path = ROOT / "docs" / "intelligence" / "BRAIN_BENCH.md"
    path.write_text(brainbench.render_markdown(result), encoding="utf-8", newline="\n")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--only", action="append", help="measure only this installed tag (repeatable)")
    parser.add_argument("--list", action="store_true", help="list installed models and exit")
    parser.add_argument("--render", metavar="RESULT.json", help="rebuild docs/intelligence/BRAIN_BENCH.md from a real result")
    parser.add_argument("--no-docs", action="store_true")
    args = parser.parse_args()

    if args.render:
        result = json.loads(Path(args.render).read_text(encoding="utf-8"))
        if not result.get("meta", {}).get("real_run"):
            sys.exit("Refusing: that file is not marked as a real run.")
        print(write_docs(result))
        return 0
    engine = brainbench.OllamaEngine(args.url)
    try:
        engine.version()
    except Exception as error:  # noqa: BLE001
        print(f"Ollama is not reachable at {args.url} ({type(error).__name__}); nothing was measured.")
        return 2
    if args.list:
        for row in sorted(engine.list_models(), key=lambda r: r.get("size", 0)):
            print(row["name"], round(row.get("size", 0) / 1e9, 2), "GB")
        return 0
    monitor, limits = brainbench.SystemMonitor(), brainbench.Limits()
    meta = machine(engine, monitor, limits, args.url)
    result = brainbench.Runner(engine, monitor, limits=limits).run(only=set(args.only or []))
    result["meta"] = meta
    path = brainbench.write_results(result, ROOT / "eval" / "results", date=meta["date"])
    print("wrote", path)
    for entry in result["models"]:
        speed = entry.get("speed") or {}
        print(f"{entry['tag']}: {entry['status']} gen {speed.get('gen_tps_median')} tok/s "
              f"quality {brainbench.summarise(entry)['overall']}")
    if result.get("stopped"):
        print("stopped:", result["stopped"])
    if not args.no_docs:
        print("docs:", write_docs(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
