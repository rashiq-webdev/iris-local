"""Stage the Jarvis server files that ship to users (D3), from an allowlist.

    python scripts/stage_payload.py OUT_DIR [--check PYTHON]

Copies only what the installed server needs (code, the call page, static files, skills, the user-facing scripts,
licences and notices) into OUT_DIR, from the files git tracks. Never shipped: the stored-PIN unlock helper and the
power-on sign-in (OPEN_SOURCE_READINESS: they stay in the owner's private build), the owner's machine setup
(backup/), tests, development and benchmark scripts, and the docs. With --check PYTHON, imports every staged module
and builds the app with that interpreter from the staged copy, with its data in a temporary folder: a file the server
needs but the allowlist left out fails here, not on a user's PC.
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
sys.path.insert(0, str(ROOT))
from jarvis_core import version  # noqa: E402  (standard library only)

INCLUDE = [
    "*.py", "voice_call.html", "jarvis_core/*.py", "jarvis_core/agent/*.py", "jarvis_core/desktop_platform/*.py", "jarvis_server/*.py", "jarvis_skills/*/SKILL.md",
    "jarvis_server/live_page_files/*", "jarvis_live/*.py",  # Jarvis Live: the phone's call page and the agent
    "skills/*/SKILL.md", "skills/*/README.md", "skills/*/scripts/*.py", "skills/*/*.example.json",
    "help/kb/*.json",  # the offline Help Center knowledge base (jarvis_core/help_kb.py loads it at run time)
    "static/*", "static/**/*", "config/config.example.toml", "config/model_catalog.json", "config/community_catalog.json",  # read at run time by model_catalog.py and community_catalog.py
    "VERSION", "PRERELEASE", "requirements/*.txt", "requirements/*.json", "requirements.lock",
    "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "PRIVACY.md", "SECURITY.md", "README.md",
    # The scripts a user runs after installing
    "scripts/install.ps1", "scripts/iris-settings.ps1", "scripts/iris.ps1", "scripts/jarvis-settings.ps1", "scripts/jarvis.ps1", "scripts/remote-call.ps1",
    "scripts/find-python.ps1",
    "scripts/serve-local-ollama.ps1", "scripts/uninstall.ps1", "scripts/voice.ps1", "scripts/model.ps1",
    "scripts/check_install.py", "scripts/check-signature.ps1",
    "scripts/iris-cert.ps1", "scripts/install-cert-renew-task.ps1",
]
EXCLUDE = [
    # The owner's private build only: a stored Windows PIN, and signing in at power-on (launch brief).
    "unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1",
    # Development, benchmarks and the owner's tools
    "benchmark_ollama.py", "claude_code_hook.py", "dashboard.py", "development.py",
]
# Must never be staged, whatever the patterns say (the check fails the build if they are).
FORBIDDEN = ["unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1", "backup/**", "tests/**",
             "scripts/secure_desktop_probe.py", "scripts/run-secure-desktop-probe.ps1", "scripts/trust-phone.ps1"]


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return [path for path in os.fsdecode(out).split("\0") if path]


def selected(files):
    def match(path, patterns):
        # A pattern matches only paths of its own depth ("*.py" is the top folder only): fnmatch's * crosses "/".
        return any(fnmatch.fnmatchcase(path, pattern) and (pattern.count("/") == path.count("/") or "**" in pattern)
                   for pattern in patterns)

    chosen = [path for path in files if match(path, INCLUDE) and not match(path, EXCLUDE)]
    bad = [path for path in chosen if match(path, FORBIDDEN)]
    if bad:
        raise SystemExit(f"Refusing to stage files that must never ship: {bad}")
    return chosen


def checked_source(path):
    source = ROOT / path
    if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
        raise SystemExit(f"Refusing to stage an unsafe path: {path}")
    return source


MARKER = ".jarvis-payload"
BUILD_FILE = "BUILD"  # the desktop app compares it with the installed server's copy to know the server needs updating


def build_stamp(out):
    """One SHA-256 over every staged file's path and bytes (BUILD and the marker excluded)."""
    import hashlib

    out = Path(out)
    digest = hashlib.sha256()
    for path in sorted(p for p in out.rglob("*") if p.is_file() and p.name not in (BUILD_FILE, MARKER)):
        digest.update(path.relative_to(out).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest() + "\n"


def stage(out, replace=False):
    """Copy the selected files into `out`. With replace, an earlier payload there (it has the marker file) is
    deleted first; any other non-empty folder is refused."""
    try:
        version.for_release()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    out = Path(out)
    files = selected(tracked())
    sources = [checked_source(path) for path in files]
    if out.exists() and any(out.iterdir()):
        if not (replace and (out / MARKER).is_file()):
            raise SystemExit(f"{out} isn't empty (and isn't an earlier payload).")
        try:
            shutil.rmtree(out)
        except PermissionError:
            # A folder under OneDrive can carry flags that make Python's rmdir fail; the shell's rmdir handles them.
            subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(out)], check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if out.exists():
                raise
    for path, source in zip(files, sources):
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    stage_native(out)
    (out / BUILD_FILE).write_text(build_stamp(out), encoding="ascii")
    (out / MARKER).write_text("Staged by scripts/stage_payload.py; safe to delete.\n", encoding="utf-8")
    return files


NATIVE_ENV = "JARVIS_STAGE_NATIVE"  # set only by scripts/build-release.ps1, which builds the exe with its paths remapped
NATIVE_EXE = "native/target/release/jarvis-video.exe"


def stage_native(out):
    """With JARVIS_STAGE_NATIVE=1, ship the native video worker at bin/jarvis-video.exe with its SHA-256 beside it
    (video_stream.native_capable refuses an exe that does not match). Without the variable nothing is added: a
    development build of the exe carries the builder's folder names and must never reach an installer."""
    if os.environ.get(NATIVE_ENV) != "1":
        return None
    import hashlib

    exe = ROOT / NATIVE_EXE
    if not exe.is_file() or exe.is_symlink():
        raise SystemExit(f"{NATIVE_ENV}=1 but {NATIVE_EXE} is missing: build it first (scripts/build-release.ps1).")
    target = Path(out) / "bin" / "jarvis-video.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe, target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (target.parent / "jarvis-video.exe.sha256").write_text(digest + "\n", encoding="ascii")
    return digest


CHECK = r"""
import importlib, pathlib, sys
sys.path.insert(0, ".")
mods = [p.stem for p in pathlib.Path(".").glob("*.py")]
mods += [".".join(p.with_suffix("").parts) for p in pathlib.Path("jarvis_core").rglob("*.py") if p.stem != "__init__"]
mods += ["jarvis_server." + p.stem for p in pathlib.Path("jarvis_server").glob("*.py") if p.stem != "__init__"]
failed = {}
for name in mods:
    try:
        importlib.import_module(name)
    except Exception as error:
        failed[name] = f"{type(error).__name__}: {error}"[:200]
import voice_call_server
app = voice_call_server.build_app()
print(f"{len(mods)} modules, {len(failed)} failed, {len(app.routes)} routes")
for name, error in sorted(failed.items()):
    print(" ", name, "->", error)
sys.exit(1 if failed else 0)
"""


def check(out, python):
    with tempfile.TemporaryDirectory() as data:
        env = {**os.environ, "LOCALAPPDATA": data}
        result = subprocess.run([python, "-I", "-c", CHECK], cwd=out, env=env, capture_output=True, text=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    print(result.stdout.strip() or result.stderr.strip()[-2000:])
    return result.returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out")
    parser.add_argument("--check", metavar="PYTHON", help="import the staged copy with this interpreter")
    parser.add_argument("--replace", action="store_true", help="replace an earlier payload in OUT_DIR")
    args = parser.parse_args(argv)
    files = stage(args.out, args.replace)
    print(f"Staged {len(files)} files in {args.out}")
    return check(args.out, args.check) if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
