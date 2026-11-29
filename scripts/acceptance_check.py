"""Run local acceptance checks for a Jarvis release candidate."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"


def run_command(command, cwd):
    try:
        result = subprocess.run(
            command, cwd=cwd, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        return "skipped (command unavailable)"
    except OSError:
        return "failed (could not start command)"
    if result.returncode:
        return f"failed (exit code {result.returncode})"
    return "passed"


def desktop_check(tool, *arguments):
    npm = shutil.which("npm.cmd" if WINDOWS else "npm")
    if npm is None:
        return "skipped (npm is missing from PATH)"
    if shutil.which("node") is None:
        return "skipped (Node.js is missing from PATH)"
    desktop = ROOT / "desktop"
    binary = desktop / "node_modules" / ".bin" / (f"{tool}.cmd" if WINDOWS else tool)
    if not binary.is_file():
        return f"skipped ({tool} is missing from desktop/node_modules)"
    return run_command([npm, "exec", "--offline", "--no", "--", tool, *arguments], desktop)


def android_check():
    java_home = os.environ.get("JAVA_HOME")
    android_home = os.environ.get("ANDROID_HOME")
    java = "java.exe" if WINDOWS else "java"
    if not java_home or not (Path(java_home) / "bin" / java).is_file():
        return "skipped (JAVA_HOME must point to a JDK)"
    if not android_home or not Path(android_home).is_dir():
        return "skipped (ANDROID_HOME must point to the Android SDK)"
    android = ROOT / "android"
    wrapper = android / ("gradlew.bat" if WINDOWS else "gradlew")
    if not wrapper.is_file():
        return "skipped (Gradle wrapper is missing)"
    return run_command(
        [str(wrapper), "testDebugUnitTest", "-Pandroid.builder.sdkDownload=false"], android,
    )


def privacy_check(artifacts, private_list):
    scanner = ROOT / "scripts" / "check_release_privacy.py"
    if not scanner.is_file():
        return "skipped (release privacy scanner is missing)"
    options = ["--list", str(private_list)] if private_list is not None else []
    return run_command([sys.executable, str(scanner), *options, "--", *map(str, artifacts)], ROOT)


def version_check():
    try:
        expected = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        desktop = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
        android = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return "failed (could not read the version files)"
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", expected):
        return "failed (VERSION must contain a major.minor.patch version)"
    if not isinstance(desktop, dict) or desktop.get("version") != expected:
        return "failed (Tauri version does not match VERSION)"
    version_names = re.findall(r"(?m)^[ \t]*versionName[ \t]*=[ \t]*(.+?)[ \t]*$", android)
    if version_names == ["release"] and re.search(
        r'(?m)^[ \t]*val release[ \t]*=[ \t]*rootProject\.file\("\.\./VERSION"\)\.readText\(\)\.trim\(\)[ \t]*$',
        android,
    ):
        return "passed"
    if version_names == [f'"{expected}"']:
        return "passed"
    return "failed (Android versionName does not match VERSION or cannot be resolved)"


def steps(artifacts, private_list):
    return (
        ("Python suite", lambda: run_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"], ROOT,
        )),
        ("Desktop Vitest", lambda: desktop_check("vitest", "run")),
        ("Desktop TypeScript", lambda: desktop_check("tsc", "--noEmit")),
        ("Android unit tests", android_check),
        ("Release privacy scan", lambda: privacy_check(artifacts, private_list)),
        ("Version alignment", version_check),
    )


def render_table(rows):
    lines = ["| Check | Result |", "| --- | --- |"]
    lines.extend(f"| {name} | {result} |" for name, result in rows)
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", nargs="+", type=Path, help="files or folders to scan for private values")
    parser.add_argument("--report", required=True, type=Path, help="output Markdown report")
    parser.add_argument("--list", type=Path, help="override the privacy scanner's private list")
    args = parser.parse_args(argv)

    artifacts = [path.absolute() for path in args.artifacts]
    private_list = args.list.absolute() if args.list is not None else None
    rows = [(name, check()) for name, check in steps(artifacts, private_list)]
    table = render_table(rows)
    print(table, end="")
    try:
        args.report.write_text("# Release candidate acceptance\n\n" + table, encoding="utf-8")
    except OSError as error:
        parser.exit(1, f"Could not write the acceptance report: {error}\n")
    return int(any(result != "passed" for _, result in rows))


if __name__ == "__main__":
    raise SystemExit(main())
