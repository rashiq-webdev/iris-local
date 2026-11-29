"""Compare a Python environment with requirements.lock (Jarvis 2.0 milestone 3.1).

    python scripts/check_lock.py            # the running interpreter's environment
Exit 0 when every locked package is installed at exactly the locked version and nothing else is installed; otherwise
lists the differences and exits 1. Uses only the standard library.
"""
from importlib import metadata
from pathlib import Path
import re
import sys

LOCK = Path(__file__).resolve().parents[1] / "requirements.lock"


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def locked():
    wanted = {}
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and "==" in line:
            name, version = line.split("==", 1)
            wanted[canonical(name)] = version.strip()
    return wanted


def installed():
    return {canonical(dist.metadata["Name"]): dist.version for dist in metadata.distributions()
            if dist.metadata["Name"]}


def main():
    wanted, have = locked(), installed()
    problems = []
    for name, version in sorted(wanted.items()):
        if name not in have:
            problems.append(f"missing   {name}=={version}")
        elif have[name] != version:
            problems.append(f"different {name}: installed {have[name]}, locked {version}")
    for name in sorted(set(have) - set(wanted) - {"pip", "setuptools", "wheel"}):
        problems.append(f"extra     {name}=={have[name]}")
    if "onnxruntime" in have:
        problems.append("DANGER    plain onnxruntime is installed: it overwrites onnxruntime-gpu (see AGENTS.md)")
    print("\n".join(problems) if problems else f"OK: {len(wanted)} packages match requirements.lock")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
