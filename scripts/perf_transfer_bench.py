"""Upload throughput and CPU per MB through jarvis_core.connect_files (start -> chunks -> finish with SHA-256), on disk in a
temp folder with the share rules of the tests. The phone's chunk size decides how many per-chunk checks run, so a few sizes
are measured. Prints JSON.   <venv python> scripts/perf_transfer_bench.py [--mb 128] [--out FILE]"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEMP = Path(tempfile.mkdtemp(prefix="jarvis-xfer-"))
os.environ["LOCALAPPDATA"] = str(TEMP / "local")
(TEMP / "local" / "OpenJarvisLocal").mkdir(parents=True)

from jarvis_core import connect_files, state, tools_files  # noqa: E402


def run(mb, chunk):
    shared = TEMP / f"share{chunk}"
    shared.mkdir()
    data_root = TEMP / f"data{chunk}"
    data_root.mkdir()
    block = os.urandom(1024 * 1024)
    total = mb * 1024 * 1024
    piece = (block * (chunk // len(block) or 1))[:chunk]
    parts = [piece[:min(len(piece), total - at)] for at in range(0, total, len(piece))]
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part)
    with mock.patch.object(state, "ROOT", data_root), \
            mock.patch.object(connect_files, "UPLOADS", data_root / "connect" / "uploads"), \
            mock.patch.object(connect_files, "HISTORY", data_root / "connect" / "transfers.json"), \
            mock.patch.object(tools_files, "protected_dirs", return_value=[]), \
            mock.patch.object(connect_files, "_private_places", lambda: []):
        sid = connect_files.add_share(str(shared), "Bench", write=True)["id"]
        wall, cpu = time.perf_counter(), time.process_time()
        started = connect_files.start_upload(sid, "", "big.bin", total, digest.hexdigest(), "dev")
        offset, chunks = 0, 0
        for part in parts:
            offset = connect_files.write_chunk(started["id"], "dev", offset, part)
            chunks += 1
        write_wall, write_cpu = time.perf_counter() - wall, time.process_time() - cpu
        connect_files.finish_upload(started["id"], "dev")
        wall_all, cpu_all = time.perf_counter() - wall, time.process_time() - cpu
    return {"chunk_kb": chunk // 1024, "chunks": chunks, "mb": mb, "write_s": round(write_wall, 3),
            "write_mb_per_s": round(mb / write_wall, 1), "write_cpu_ms_per_mb": round(write_cpu * 1000 / mb, 2),
            "total_s": round(wall_all, 3), "total_mb_per_s": round(mb / wall_all, 1),
            "total_cpu_ms_per_mb": round(cpu_all * 1000 / mb, 2), "verify_s": round(wall_all - write_wall, 3)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mb", type=int, default=128)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    results = [run(args.mb, chunk) for chunk in (256 * 1024, 1024 * 1024, 8 * 1024 * 1024)]
    text = json.dumps({"when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "results": results}, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
