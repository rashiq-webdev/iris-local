"""Write THIRD_PARTY_NOTICES.md from what Jarvis actually uses (launch brief D1).

Reads, on the build machine:
- Python: the packages pinned in requirements.lock, with each one's licence from the installed metadata;
- Iris Desktop (npm): the production dependency tree in desktop/node_modules;
- Iris Desktop (Rust): `cargo metadata` for the Tauri app;
- Android and the models: a fixed list below (their licences were checked by hand: docs/product/OPEN_SOURCE_READINESS.md).

    python scripts/third_party_notices.py            (writes THIRD_PARTY_NOTICES.md)
    python scripts/third_party_notices.py --check    (fails when the file is out of date)
"""
import argparse
import importlib.metadata as metadata
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "THIRD_PARTY_NOTICES.md"

# Checked by hand (docs/product/OPEN_SOURCE_READINESS.md); keep in step with android/app/build.gradle.kts.
ANDROID = [
    ("OkHttp / Okio", "Apache-2.0", "https://square.github.io/okhttp/"),
    ("Jackson", "Apache-2.0", "https://github.com/FasterXML/jackson"),
    ("kotlinx.coroutines", "Apache-2.0", "https://github.com/Kotlin/kotlinx.coroutines"),
    ("Anthropic Java SDK", "Apache-2.0", "https://github.com/anthropics/anthropic-sdk-java"),
    ("AndroidX", "Apache-2.0", "https://developer.android.com/jetpack/androidx"),
    ("Jetpack Compose (UI, Material 3, Material Icons Extended, Activity Compose)", "Apache-2.0", "https://developer.android.com/jetpack/compose"),
    ("ONNX Runtime for Android", "MIT", "https://github.com/microsoft/onnxruntime"),
    ("llama.cpp (on-phone model engine, built from source)", "MIT", "https://github.com/ggml-org/llama.cpp"),
]
VENDORED = [
    ("three.js r170 (static/vendor)", "MIT", "https://github.com/mrdoob/three.js"),
    ("livekit-client 2.25.0 (static/vendor, the phone's Iris Live page)", "Apache-2.0",
     "https://github.com/livekit/client-sdk-js"),
    ("livekit-wakeword code ported in LiveKitWake.kt (the Hey Iris model is supplied at build time and is not distributed)", "Apache-2.0", "https://github.com/livekit/wakeword"),
    ("Hey Iris model hey_iris.onnx (livekit-wakeword 2.1.4; supplied at phone build time with -PirisWakeModel, never in the repository or public builds; data attributions in docs/branding/HEY_IRIS_DATA_NOTICES.md)", "Apache-2.0 (model); LibriSpeech, FLEURS, MUSAN: CC BY 4.0", "https://github.com/livekit/livekit-wakeword"),
    ("openWakeWord feature pipeline ported in WakeDetector.kt (code only)", "Apache-2.0", "https://github.com/dscripka/openWakeWord"),
    ("Inter typeface 4.1 (android res/font, desktop/src/fonts)", "OFL-1.1", "https://github.com/rsms/inter"),
]
WEBSITE = [  # used by website/ beside React and Next.js; keep in step with website/package.json
    ("Astryx 0.7.24 (@astryxdesign/core: Card and Badge, and their styles), Copyright (c) 2026 Meta Platforms, Inc.; licence text in website/public/licenses/astryx-LICENSE.txt", "MIT", "https://github.com/meta/astryx"),
    ("StyleX 0.19.2 (@stylexjs/stylex, needed by Astryx), Copyright (c) Meta Platforms, Inc. and affiliates; licence text in the same file", "MIT", "https://github.com/facebook/stylex"),
    ("styleq 0.2.1 (needed by StyleX), Copyright (c) Nicolas Gallagher; licence text in the same file", "MIT", "https://github.com/necolas/styleq"),
]
DOWNLOADED = [  # never in the repository or the installers; fetched on the user's machine, each under its own licence
    ("Whisper large-v3-turbo (faster-whisper conversion)", "MIT", ""),
    ("vasista22/whisper-tamil-medium (converted to CTranslate2)", "Apache-2.0", ""),
    ("Kokoro-82M", "Apache-2.0", ""),
    ("3D-Speaker CAM++ speaker model", "Apache-2.0", ""),
    ("Qwen models via Ollama / llama.cpp / Colibri", "Apache-2.0", ""),
    ("Colibri inference engine (optional)", "Apache-2.0", "https://github.com/JustVugg/colibri"),
    ("Ollama (installed separately)", "MIT", "https://github.com/ollama/ollama"),
    ("facebook/mms-tts-tam Tamil voice (optional)", "CC BY-NC 4.0 — non-commercial", ""),
    ("openWakeWord pre-trained models (optional)", "CC BY-NC-SA 4.0 — non-commercial", ""),
    ("NVIDIA CUDA libraries (pip wheels, optional)", "NVIDIA proprietary licence", ""),
    ("Virtual Display Driver (installed by the user for Privacy Mode)", "MIT", "https://github.com/VirtualDrivers/Virtual-Display-Driver"),
]


def python_packages():
    rows = []
    for line in (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;#]+)", line.strip())
        if not match:
            continue
        name, version = match.groups()
        licence = "not installed here"
        try:
            meta = metadata.metadata(name)
            expression = meta.get("License-Expression") or ""
            classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
            short = (meta.get("License") or "").strip()
            licence = expression or ", ".join(classifiers) or (short if short and len(short) < 80 else "") or "see the package"
        except metadata.PackageNotFoundError:
            pass
        rows.append((name, version, licence))
    return sorted(rows, key=lambda row: (row[0].lower(), row[1], row[2]))


def npm_packages():
    lock = ROOT / "desktop" / "package-lock.json"
    if not lock.exists():
        return []
    data = json.loads(lock.read_text(encoding="utf-8"))
    rows = []
    for path, info in (data.get("packages") or {}).items():
        if not path.startswith("node_modules/") or info.get("dev"):
            continue
        name = path.split("node_modules/")[-1]
        rows.append((name, info.get("version", ""), info.get("license", "see the package")))
    return sorted(set(rows), key=lambda row: (row[0].lower(), row[1], row[2]))


def rust_crates():
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo.exe")
    manifest = ROOT / "desktop" / "src-tauri" / "Cargo.toml"
    try:
        out = subprocess.run([cargo, "metadata", "--format-version", "1", "--offline", "--manifest-path", str(manifest)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        data = json.loads(out)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    own = {member for member in data.get("workspace_members", [])}
    rows = {(p["name"], p["version"], p.get("license") or "see the crate") for p in data.get("packages", []) if p["id"] not in own}
    return sorted(rows, key=lambda row: (row[0].lower(), row[1], row[2]))


def table(rows, header=("Package", "Version", "Licence")):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(cell).replace("|", "/") for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def render():
    crates = rust_crates()
    parts = [
        "# Third-party notices",
        "",
        "Iris's own code is licensed under the Apache License 2.0 (see LICENSE and NOTICE). It uses the components "
        "below, each under its own licence. This file is generated by `scripts/third_party_notices.py`; do not edit it "
        "by hand. Licence names come from each package's own metadata and were not reviewed by a lawyer.",
        "",
        "## Included in this repository (vendored or ported)",
        "",
        table(VENDORED, ("Component", "Licence", "Source")),
        "",
        "## Android app",
        "",
        table(ANDROID, ("Component", "Licence", "Source")),
        "",
        "## Iris Desktop: npm packages shipped in the app",
        "",
        table(npm_packages()),
        "",
        "## Iris Desktop: Rust crates",
        "",
        table(crates) if crates is not None else "_cargo metadata was not available when this file was generated._",
        "",
        "## Website: design system",
        "",
        table(WEBSITE, ("Component", "Licence", "Source")),
        "",
        "## Python packages (requirements.lock)",
        "",
        "Installed on the user's machine (by scripts/setup.ps1 today), never bundled in an installer. GPL, non-commercial and proprietary "
        "components among them are never redistributed by this project; see docs/product/OPEN_SOURCE_READINESS.md.",
        "",
        table(python_packages()),
        "",
        "## Downloaded on the user's machine (models, engines, drivers)",
        "",
        "Not in this repository or its installers. Non-commercial items are optional and say so where they are offered.",
        "",
        table(DOWNLOADED, ("Component", "Licence", "Source")),
        "",
    ]
    return "\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print("THIRD_PARTY_NOTICES.md is out of date: run scripts/third_party_notices.py")
            return 1
        print("THIRD_PARTY_NOTICES.md is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
