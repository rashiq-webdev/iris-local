"""Prepare local release metadata for the Desktop installer and signed Android builds."""

import argparse
import hashlib
import io
import json
import re
import subprocess
import zipfile
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))  # check_release_privacy sits next to this script
import check_release_privacy as privacy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jarvis_core.version import for_release  # noqa: E402  (standard library only)


def read_varint(stream):
    value = 0
    for shift in range(0, 70, 7):
        byte = stream.read(1)
        if not byte:
            raise ValueError("Truncated Android bundle manifest.")
        value |= (byte[0] & 0x7F) << shift
        if byte[0] < 128:
            return value
    raise ValueError("Invalid integer in Android bundle manifest.")


def fields(message):
    stream = io.BytesIO(message)
    while stream.tell() < len(message):
        tag = read_varint(stream)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            read_varint(stream)
            continue
        size = read_varint(stream) if wire == 2 else {1: 8, 5: 4}.get(wire)
        if size is None or size > len(message) - stream.tell() or not number:
            raise ValueError("Invalid field in Android bundle manifest.")
        value = stream.read(size)
        if wire == 2:
            yield number, value


def aab_version(path):
    # AAPT2 Resources.proto: XmlNode.element, XmlElement.attribute and XmlAttribute.
    with zipfile.ZipFile(path) as bundle:
        manifest = bundle.read("base/manifest/AndroidManifest.xml")
    for number, element in fields(manifest):
        if number != 1:
            continue
        for number, attribute in fields(element):
            if number != 4:
                continue
            parts = dict(fields(attribute))
            if parts.get(1) == b"http://schemas.android.com/apk/res/android" and parts.get(2) == b"versionName":
                return parts.get(3, b"").decode("utf-8")
    raise ValueError("The AAB manifest has no Android versionName.")


def apk_version(path, aapt):
    result = subprocess.run(
        [aapt, "dump", "badging", str(path)], capture_output=True, text=True,
        encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    match = re.search(r"^package: .*\bversionName='([^']*)'", result.stdout, re.MULTILINE)
    if result.returncode or match is None:
        raise ValueError("The Android SDK's aapt could not read the APK versionName.")
    return match[1]


def release_notes(changelog):
    headings = list(re.finditer(r"^##[ \t]+\S.*$", changelog, re.MULTILINE))
    if not headings:
        raise ValueError("CHANGELOG.md has no release section.")
    end = headings[1].start() if len(headings) > 1 else len(changelog)
    return changelog[headings[0].start():end].rstrip() + "\n"


def prepare(installer, apk, aab, output, *, root=ROOT, aapt="aapt.exe", private_list=privacy.DEFAULT_LIST):
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not version or any(char.isspace() for char in version):
        raise ValueError("VERSION must contain one nonempty version.")
    full = for_release(root)  # the Android builds carry the beta number; the Windows installer only the number
    paths = (installer, apk, aab)
    if output.exists():
        raise ValueError("Choose a new release folder.")
    if not all(path.is_file() for path in paths):
        raise ValueError("Provide three existing build files.")
    if apk.suffix.lower() != ".apk" or aab.suffix.lower() != ".aab":
        raise ValueError("Provide an APK and an AAB.")
    if privacy.main(["--list", str(private_list), *map(str, paths)]):
        raise ValueError("The build files did not pass the release privacy check.")
    installer_name = re.fullmatch(r".+_(.+)_x64-setup\.exe", installer.name, re.IGNORECASE)
    if installer_name is None or installer_name[1] != version:
        raise ValueError("The Desktop NSIS installer filename must match VERSION.")
    if apk_version(apk, aapt) != full:
        raise ValueError("The APK versionName must match VERSION and PRERELEASE.")
    if aab_version(aab) != full:
        raise ValueError("The AAB versionName must match VERSION and PRERELEASE.")
    notes = release_notes((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    files = []
    for path in paths:
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
            size = source.tell()
        files.append({"name": path.name, "size_bytes": size, "sha256": digest})
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        staged = Path(temporary) / "metadata"
        staged.mkdir()
        sums = "".join(f"{item['sha256']}  {item['name']}\n" for item in files)
        (staged / "SHA256SUMS.txt").write_text(sums, encoding="utf-8", newline="\n")
        (staged / "RELEASE_NOTES.md").write_text(notes, encoding="utf-8", newline="\n")
        manifest = {"version": full, "files": files}
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if privacy.main(["--list", str(private_list), *map(str, sorted(staged.iterdir()))]):
            raise ValueError("The release metadata did not pass the release privacy check.")
        staged.rename(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("apk", type=Path)
    parser.add_argument("aab", type=Path)
    parser.add_argument("output", type=Path, help="new folder for the release metadata")
    parser.add_argument("--aapt", default="aapt.exe", help="path to aapt.exe in the Android SDK build-tools")
    parser.add_argument("--list", type=Path, default=privacy.DEFAULT_LIST, help="private values list")
    args = parser.parse_args(argv)
    try:
        prepare(args.installer, args.apk, args.aab, args.output, aapt=args.aapt, private_list=args.list)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Release preparation failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
