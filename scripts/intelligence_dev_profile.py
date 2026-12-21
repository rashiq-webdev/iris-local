"""Opt-in development profile for Intelligence 2.x: show what this install is really using, turn the flags on, undo.

    python scripts/intelligence_dev_profile.py status          # effective flags, model, where the server runs from
    python scripts/intelligence_dev_profile.py apply           # turn the six flags on (saves the previous values first)
    python scripts/intelligence_dev_profile.py undo            # put the previous values back

Nothing here runs by default and nothing is installed: `apply` only changes settings, exactly as the settings screen
would. `tool_select_model` is accepted but does nothing until a model picker is wired (see docs/intelligence).
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FLAGS = ("tool_index", "agent_loop", "memory_v2", "brain_roles", "decision_model", "tool_select_model")
SHOW = ("everyday_ollama_model", "active_brain_profile", "deep_brain", "cloud_brain", "decision_model_name")


def backup_path():
    from jarvis_core import state

    return Path(state.ROOT) / "intelligence-dev-profile.backup.json"


def status():
    from jarvis_core import state

    settings = state.load_settings()
    return {"flags": {name: bool(settings.get(name)) for name in FLAGS},
            "settings": {name: settings.get(name) for name in SHOW},
            "code": str(ROOT), "has_backup": backup_path().is_file()}


def apply():
    from jarvis_core import state

    settings = state.load_settings()
    path = backup_path()
    if not path.is_file():  # keep the ORIGINAL values: applying twice must not lose them
        path.write_text(json.dumps({name: bool(settings.get(name)) for name in FLAGS}), encoding="utf-8")
    state.save_settings({name: True for name in FLAGS})
    return status()


def undo():
    from jarvis_core import state

    path = backup_path()
    if not path.is_file():
        return {"error": "no saved values: nothing to undo (the flags are untouched)"}
    saved = json.loads(path.read_text(encoding="utf-8"))
    state.save_settings({name: bool(saved.get(name)) for name in FLAGS})
    path.unlink()
    return status()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("status", "apply", "undo"))
    args = parser.parse_args(argv)
    print(json.dumps({"status": status, "apply": apply, "undo": undo}[args.action](), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
