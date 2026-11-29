"""Export the public repository with a fresh history (launch milestone D6). Local only: nothing is pushed.

    python scripts/export_public_repo.py OUT_DIR [--test PYTHON] [--author "Name <email>"]

Copies the files git tracks, minus what stays private (below), into OUT_DIR as a NEW git repository with one commit,
so the old history (which still holds the owner's values) never becomes public. Then:
  - scripts/check_release_privacy.py checks every exported file against the owner's private list (exit 1 on any
    finding; the export is left in place for a look, but must not be published);
  - with --test PYTHON, the test suite runs inside the export.
Publishing (creating the public GitHub repository and pushing) needs the owner's approval and is done by hand.
"""
import argparse
import fnmatch
import os
import shutil
import subprocess
import sys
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
]


def git(*args, cwd=ROOT, env=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env,
                          creationflags=NO_WINDOW).stdout


def public_files():
    files = [line for line in git("ls-files").splitlines() if line]
    return [path for path in files if not any(fnmatch.fnmatchcase(path, pattern) for pattern in PRIVATE)]


def export(out, author=None):
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} isn't empty.")
    files = public_files()
    for path in files:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / path, target)
    git("init", "-q", "-b", "main", cwd=out)
    git("add", "-A", cwd=out)
    env = dict(os.environ)
    if author:
        name, _, email = author.partition("<")
        name, email = name.strip(), email.rstrip(">").strip()
    else:  # the identity this repository commits with (it may be set only here, not globally)
        name, email = git("config", "user.name").strip(), git("config", "user.email").strip()
    env.update(GIT_AUTHOR_NAME=name, GIT_COMMITTER_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email)
    git("commit", "-q", "-m", "Jarvis: first public release", cwd=out, env=env)
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out")
    parser.add_argument("--test", metavar="PYTHON", help="run the test suite inside the export with this Python")
    parser.add_argument("--author", help='commit author, "Name <email>" (default: your git config)')
    args = parser.parse_args(argv)
    files = export(args.out, args.author)
    print(f"Exported {len(files)} files to {args.out} as a new repository (1 commit).")
    check = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_release_privacy.py"), args.out],
                           capture_output=True, text=True, creationflags=NO_WINDOW)
    print(check.stdout.strip())
    if check.returncode:
        print("The export holds private values: do not publish it.")
        return 1
    if args.test:
        tests = subprocess.run([args.test, "-m", "unittest", "discover", "-s", "tests"], cwd=args.out,
                               capture_output=True, text=True, creationflags=NO_WINDOW)
        summary = [line for line in tests.stderr.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
        print("Tests in the export:", " ".join(summary) or tests.stderr[-2000:])
        if tests.returncode:
            print("The tests fail inside the export.")
            return 1
    print("Export ready to review. Not published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
