"""Inspect repositories inside the Jarvis workspace with fixed Git commands."""
import os
import re
import shutil
import subprocess

import workspace_files
from jarvis_core.branding import ASSISTANT_NAME


def requested_check(prompt):
    return re.fullmatch(r"git (status|diff summary) for ([A-Za-z0-9][A-Za-z0-9_-]{0,63})", prompt, re.I)


def inspect_repository(action, name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise ValueError(f"Choose a repository directly inside the {ASSISTANT_NAME} workspace.")
    root = workspace_files.ROOT
    repository = root / name
    for directory in (root, repository, repository / ".git"):
        workspace_files.check(directory, directory=True)
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Git is unavailable in this account.")
    command = [git, "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(repository)]
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    options = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                   errors="replace", timeout=10, check=False, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    filters = subprocess.run([*command, "config", "--name-only", "--get-regexp", r"^filter\."], **options)
    if filters.returncode != 1:
        raise RuntimeError("Git inspection requires readable configuration without configured worktree filters.")
    if action.casefold() == "status":
        args = ["status", "--short", "--branch", "--untracked-files=no", "--ignore-submodules=all"]
    else:
        args = ["diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", "--stat", "HEAD", "--"]
    result = subprocess.run([*command, *args], **options)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:4000] or "Git inspection failed.")
    return result.stdout.strip()[:12000] or "No tracked changes."
