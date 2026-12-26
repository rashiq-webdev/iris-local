"""Download the AI model that suits this Mac, so the first chat works (install.sh asks before it runs this).

    python get_model.py --show    print the model's name and size, download nothing
    python get_model.py           download it with Ollama

The model is the one Iris picks for this Mac by itself, from its own list (config/model_catalog.json).
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def choice():
    """(Ollama name, download size in GB) of the model a chat uses on this Mac."""
    from jarvis_core import brain_profiles, model_catalog

    name = brain_profiles.default_model("balanced" if brain_profiles.pc_fits_balanced() else "lite")
    entry = model_catalog.by_tag(name) or {}
    return name, ((entry.get("engines") or {}).get("ollama") or {}).get("download_gb")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args(argv)
    name, size = choice()
    if args.show:
        print(f"{name} ({size:g} GB)" if size else name)
        return 0
    import ollama_runtime

    started = ollama_runtime.ensure_running()
    try:
        return subprocess.call([ollama_runtime.command()[0], "pull", name],
                               env={**os.environ, "OLLAMA_HOST": f"{ollama_runtime.HOST}:{ollama_runtime.PORT}"},
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    finally:
        if started is not None:
            started.terminate()   # only our own copy: the server starts Ollama itself when it needs it


if __name__ == "__main__":
    raise SystemExit(main())
