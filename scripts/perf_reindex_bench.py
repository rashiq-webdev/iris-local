"""Cost of the 10-minute memory reindex: first index of N text files, then the no-change pass that runs every 10 minutes.
<venv python> scripts/perf_reindex_bench.py [--files 3000]   (temp data folder; embeddings off)"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMP = Path(tempfile.mkdtemp(prefix="jarvis-reindex-"))
os.environ["LOCALAPPDATA"] = str(TEMP / "local")
(TEMP / "local" / "OpenJarvisLocal").mkdir(parents=True)
sys.path.insert(0, str(ROOT))
from jarvis_core import memory  # noqa: E402


def timed(function):
    wall, cpu = time.perf_counter(), time.process_time()
    result = function()
    return result, round((time.perf_counter() - wall) * 1000, 1), round((time.process_time() - cpu) * 1000, 1)


parser = argparse.ArgumentParser()
parser.add_argument("--files", type=int, default=3000)
count = parser.parse_args().files
docs = TEMP / "docs"
for index in range(count):
    folder = docs / f"d{index % 30}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"note{index}.txt").write_text(("line of text about topic %d. " % index) * 60, encoding="utf-8")
memory.add_folder(str(docs))
first, wall1, cpu1 = timed(lambda: memory.reindex(embed_now=False))
again = [timed(lambda: memory.reindex(embed_now=False)) for _ in range(5)]
print(json.dumps({"files": count, "first_index": {"counts": first, "wall_ms": wall1, "cpu_ms": cpu1},
                  "no_change_pass_wall_ms": sorted(a[1] for a in again)[2], "no_change_pass_cpu_ms": sorted(a[2] for a in again)[2]}, indent=1))
