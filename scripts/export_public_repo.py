"""Export the public repository with a fresh history (launch milestone D6). Local only: nothing is pushed.

    python scripts/export_public_repo.py OUT_DIR [--test PYTHON] [--author "Name <email>"]
    python scripts/export_public_repo.py --update CLONE_DIR [--test PYTHON] [--author "Name <email>"]

Copies the files git tracks, minus what stays private (below), into OUT_DIR as a NEW git repository with one commit,
so the old history (which still holds the owner's values) never becomes public. Then:
  - scripts/check_release_privacy.py checks every exported file against the owner's private list (exit 1 on any
    finding; the export is left in place for a look, but must not be published);
  - with --test PYTHON, the test suite runs inside the export.
Update mode runs the same checks in a temporary export before changing the public clone.
Publishing (creating the public GitHub repository and pushing) needs the owner's approval and is done by hand.
"""
import argparse
import fnmatch
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Never in the public repository.
PRIVATE = [
    "backup/**",                          # the owner's machine setup (Claude Code, hooks, scheduled tasks)
    "unlock_agent.py",                    # remote unlock with a stored Windows PIN (launch brief: never distributed)
    "scripts/setup-unlock.ps1",
    "scripts/setup-boot-start.ps1",       # power-on sign-in with the owner's password
    "docs/v2/MORNING_REPORT_*.md",        # dated working notes about the owner's PC
    "scripts/secure_desktop_probe.py",    # experiment: SYSTEM capture of the lock screen / UAC (owner's PC only)
    "scripts/run-secure-desktop-probe.ps1",
    "scripts/trust-phone.ps1",            # enrols a phone for lock-screen control in the SYSTEM helper's trust list (owner's PC only)
    "eval/results/**",                    # raw evaluation outputs from the owner's PC (tracebacks and tool output hold local user-folder paths); the write-up in docs/intelligence/EVAL_LAB.md is public
]


def git(*args, cwd=ROOT, env=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env,
                          creationflags=NO_WINDOW).stdout


def public_files():
    files = [line for line in git("ls-files").splitlines() if line]
    return [path for path in files if not any(fnmatch.fnmatchcase(path, pattern) for pattern in PRIVATE)]


def copy_files(files, source, destination):
    for path in files:
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        shutil.copy2(source / path, target)


def export(out, author=None):
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} isn't empty.")
    files = public_files()
    copy_files(files, ROOT, out)
    git("init", "-q", "-b", "main", cwd=out)
    git("add", "-A", cwd=out)
    git("commit", "-q", "-m", "Iris: first public release", cwd=out, env=commit_env(author))
    return files


def commit_env(author):
    env = dict(os.environ)
    if author:
        name, _, email = author.partition("<")
        name, email = name.strip(), email.rstrip(">").strip()
    else:  # the identity this repository commits with (it may be set only here, not globally)
        name, email = git("config", "user.name", cwd=ROOT).strip(), git("config", "user.email", cwd=ROOT).strip()
    env.update(GIT_AUTHOR_NAME=name, GIT_COMMITTER_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email)
    return env


def check_export(out, python=None):
    check = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_release_privacy.py"), out],
                           capture_output=True, text=True, creationflags=NO_WINDOW)
    print(check.stdout.strip())
    if check.returncode:
        print("The export holds private values: do not publish it.")
        return 1
    if python:
        tests = subprocess.run([python, "-m", "unittest", "discover", "-s", "tests"], cwd=out,
                               capture_output=True, text=True, creationflags=NO_WINDOW)
        summary = [line for line in tests.stderr.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
        print("Tests in the export:", " ".join(summary) or tests.stderr[-2000:])
        if tests.returncode:
            print("The tests fail inside the export.")
            # Which tests, and the end of each traceback: enough to fix without re-running the export by hand.
            blocks = tests.stderr.split("=" * 70)
            for block in blocks:
                if block.lstrip().startswith(("ERROR:", "FAIL:")):
                    lines = block.strip().splitlines()
                    print("\n".join([lines[0], *lines[-6:]]))
            return 1
    return 0


def update(clone, author=None, python=None):
    clone = Path(clone).resolve()
    try:
        root = Path(git("rev-parse", "--show-toplevel", cwd=clone).strip()).resolve()
        origin = git("config", "--get", "remote.origin.url", cwd=clone).rstrip("\r\n")
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"{clone} must be a Git working tree with an origin.") from exc
    if root != clone:
        raise SystemExit(f"{clone} must be the root of the Git working tree.")
    if not origin.endswith("/rashiq-webdev/iris-local.git"):
        raise SystemExit(f"{clone} must have an origin ending in /rashiq-webdev/iris-local.git.")
    if git("branch", "--show-current", cwd=clone).strip() != "main":
        raise SystemExit(f"{clone} must be on branch main.")
    if git("status", "--porcelain", "--untracked-files=all", cwd=clone):
        raise SystemExit(f"{clone} must have a clean working tree.")

    with tempfile.TemporaryDirectory() as out:
        files = export(out, author)
        if check_export(out, python):
            return 1
        public = set(files)
        tracked = set(git("ls-files", "-z", cwd=clone).split("\0")) - {""}
        for path in sorted(tracked - public):
            git("--literal-pathspecs", "rm", "--", path, cwd=clone)
        copy_files(files, Path(out), clone)
        git("add", "-A", cwd=clone)
        staged = set(git("ls-files", "-z", cwd=clone).split("\0"))
        for path in sorted(public - staged):
            git("--literal-pathspecs", "add", "-f", "--", path, cwd=clone)

    changed = git("diff", "--cached", "--name-only", "--no-renames", "-z", cwd=clone).split("\0")[:-1]
    if not changed:
        print("No changes.")
        return 0
    paths = changed[:50]
    if len(changed) > 50:
        paths.append(f"... and {len(changed) - 50} more")
    message = "Iris update\n\n" + "\n".join(paths)
    git("commit", "-q", "--cleanup=verbatim", "-m", message, cwd=clone, env=commit_env(author))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", nargs="?")
    parser.add_argument("--update", metavar="CLONE_DIR")
    parser.add_argument("--test", metavar="PYTHON", help="run the test suite inside the export with this Python")
    parser.add_argument("--author", help='commit author, "Name <email>" (default: your git config)')
    args = parser.parse_args(argv)
    if (args.out is None) == (args.update is None):
        parser.error("provide exactly one of OUT or --update CLONE_DIR")
    if args.update is not None:
        return update(args.update, args.author, args.test)
    files = export(args.out, args.author)
    print(f"Exported {len(files)} files to {args.out} as a new repository (1 commit).")
    if check_export(args.out, args.test):
        return 1
    print("Export ready to review. Not published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
