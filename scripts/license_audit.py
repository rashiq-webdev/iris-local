"""Write docs/release/LICENSE_AUDIT.md: every dependency and bundled asset with its declared licence, flagged (RC prep).

    python scripts/license_audit.py [--out FILE] [--python VENV_PYTHON] [--gradle-deps TREE.txt] [--gradle-cache DIR]
                                    [--root DIR] [--no-cargo-metadata]

Reads (no network): requirements.lock plus the interpreter's own metadata (`python -I`), native/Cargo.lock and
desktop/src-tauri/Cargo.lock via `cargo metadata --offline`, desktop/package-lock.json, android/app/build.gradle.kts
and, if given, a saved Gradle dependency tree with licences from the local Gradle POM cache, tracked binary
assets, and the repo's model catalogs. Licences are what each source DECLARES; this is a triage aid, not a legal
review. A component is flagged when its licence is copyleft, non-commercial, custom-terms or unknown (the SPDX OR
means "most permissive choice", AND "most restrictive"). Output is deterministic: no timestamps, no absolute paths.
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import supply_chain as sc  # noqa: E402

ROOT = sc.ROOT
ORDER = [sc.STRONG, sc.NONCOMMERCIAL, sc.RESTRICTED, sc.UNKNOWN, sc.WEAK]
TITLES = {
    sc.STRONG: "Strong copyleft (GPL/AGPL)",
    sc.NONCOMMERCIAL: "Non-commercial",
    sc.RESTRICTED: "Custom or restricted terms (proprietary, model licences, use policies)",
    sc.UNKNOWN: "Unknown or undeclared",
    sc.WEAK: "Weak copyleft (MPL, LGPL)",
}

# What each flagged item means for a public beta. Written after reading the manifests and scripts named in the
# text; keyed by (ecosystem, lower-case name). Anything flagged and not listed here shows "needs review".
DISPOSITION = {
    ("pypi", "phonemizer"): "GPL-3.0+. Declared dependency of kokoro-onnx (the English voice) and listed in "
                            "requirements/speech.txt; installed on the user's PC, never in the installer. Owner decision: whether the setup script "
                            "pulling it from PyPI counts as distribution.",
    ("pypi", "espeakng-loader"): "Wheel bundles the espeak-ng DLL and data (GPL-3.0+ upstream). Same position as "
                                 "phonemizer. Licence set by hand (metadata is empty).",
    ("pypi", "pystray"): "LGPL-3.0, used unmodified as a library; user-side install.",
    ("pypi", "python-telegram-bot"): "LGPL-3.0, used unmodified; user-side install.",
    ("pypi", "zeroconf"): "LGPL-2.1+, used unmodified; user-side install.",
    ("pypi", "certifi"): "MPL-2.0 (file-level copyleft), unmodified.",
    ("pypi", "pywebpush"): "MPL-2.0, unmodified.",
    ("pypi", "py-vapid"): "MPL-2.0, unmodified.",
    ("pypi", "tqdm"): "MPL-2.0 AND MIT, unmodified.",
    ("pypi", "nvidia-cublas-cu12"): "NVIDIA proprietary. Optional GPU tier; pip download on the user's PC, never bundled.",
    ("pypi", "nvidia-cuda-nvrtc-cu12"): "As nvidia-cublas-cu12.",
    ("pypi", "nvidia-cuda-runtime-cu12"): "As nvidia-cublas-cu12.",
    ("pypi", "nvidia-cudnn-cu12"): "As nvidia-cublas-cu12.",
    ("pypi", "nvidia-cufft-cu12"): "As nvidia-cublas-cu12.",
    ("cargo", "cssparser"): "MPL-2.0, unmodified, from the Tauri dependency tree of the desktop app (cargo's build graph does "
                            "not say whether it reaches the final binary; assume it does). Keep "
                            "THIRD_PARTY_NOTICES.md with the installer; upstream is the corresponding source.",
    ("cargo", "cssparser-macros"): "As cssparser.",
    ("cargo", "dtoa-short"): "As cssparser.",
    ("cargo", "option-ext"): "As cssparser.",
    ("cargo", "selectors"): "As cssparser.",
    ("npm", "lightningcss"): "MPL-2.0 build tool (a Vite/Tailwind dependency). Scope is dev: not in the shipped bundle.",
    ("model", "facebook/mms-tts-tam tamil voice (optional)"): "CC BY-NC 4.0. Optional user download, disclosed, never bundled.",
    ("model", "openwakeword pre-trained models (optional)"): "CC BY-NC-SA 4.0. Not in release builds (debug builds only).",
    ("model", "nvidia cuda libraries (pip wheels, optional)"): "See the nvidia-* wheels above.",
    ("model", "qwen2.5 coder 3b"): "Qwen Research License: the catalog marks it non-commercial. Fetched only when "
                                   "the user picks it; the catalog records the licence and commercial=false.",
    ("maven", "json"): "org.json 'JSON License' ('Good, not Evil'): not an OSI licence. testImplementation only, never "
                       "in the APK.",
    ("maven", "junit"): "EPL-1.0 (weak copyleft), testImplementation only, never in the APK.",
}
ICON_NOTE = ("Artwork origin is not recorded anywhere in the repository (an open item in "
             "docs/product/OPEN_SOURCE_READINESS.md). The owner must confirm it is theirs or licensed before release.")


def disposition(item):
    key = (item["ecosystem"], item["name"].lower())
    if item["ecosystem"] == "npm" and item["name"].startswith("lightningcss-"):
        key = ("npm", "lightningcss")
    if key in DISPOSITION:
        return DISPOSITION[key]
    if item["ecosystem"] == "model" and item["scope"] in ("downloaded", "optional"):
        if "restricted" in sc.classify(item["licence"]) or "Community" in item["licence"] or "Gemma" in item["licence"] \
                or "RAIL" in item["licence"]:
            return ("Custom model licence; the model is not bundled and is fetched on the user's PC when chosen. The "
                    "catalog records the licence name (and any stated restrictions); the user is the licensee.")
    if item["ecosystem"] == "asset" and ("icon" in item["name"].lower() or "mipmap" in item["name"]):
        return ICON_NOTE
    return "needs review"


def esc(value):
    return str(value).replace("|", "/").replace("\n", " ")


def table(rows, header):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(esc(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def native_ffmpeg_section(python):
    libs = sc.native_libs(python) if python else {}
    wanted = [n for n in libs.get("av.libs", []) if n.lower().startswith(("libx264", "libx265", "avcodec", "libvpx",
                                                                          "libopus", "libdav1d", "libsvtav1"))]
    short = sorted({n.split("-")[0] for n in wanted})
    out = ["## Media codecs: ffmpeg, x264 and x265", ""]
    if python:
        out += ["Read from the Jarvis venv's `site-packages/av.libs` (" + str(len(libs.get("av.libs", []))) +
                " bundled libraries; `" + "`, `".join(short) + "` among them). `av` (PyAV {AV_VERSION}) declares "
                "BSD-3-Clause for its own code; the FFmpeg inside is a separate work.", ""]
    else:
        out += ["No interpreter was given, so the bundled FFmpeg libraries were not listed.", ""]
    info = sc.ffmpeg_build_info(python) if python else {}
    if not python:
        out += ["- Not checked in this run (no interpreter): what the PyAV wheel's FFmpeg says about its build.", ""]
    elif not info:
        out += ["- No `avcodec` library was found in the venv's PyAV wheel, so no FFmpeg build string was read.", ""]
    else:
        has_x = info.get("libx264") or info.get("libx265")
        out += [
            "- Read from the avcodec library by this script: licence string `libavcodec license: "
            + (info.get("license") or "(not found)") + "`; `--enable-libx264`: " + str(bool(info.get("libx264"))).lower()
            + ", `--enable-libx265`: " + str(bool(info.get("libx265"))).lower() + ", `--enable-gpl`: "
            + str(bool(info.get("enable_gpl"))).lower() + ", `--enable-nonfree`: "
            + str(bool(info.get("enable_nonfree"))).lower() + ".",
        ]
        if has_x and not info.get("enable_gpl"):
            out += ["- x264 and x265 are GPL-2.0-or-later upstream. A build that enables them without `--enable-gpl` "
                    "is not something stock FFmpeg allows, and this audit did not resolve it. **Treat the wheel as "
                    "GPL-affected until the PyAV/FFmpeg build documentation says otherwise.**"]
        elif has_x:
            out += ["- x264 and x265 are enabled and the build is GPL: the wheel's FFmpeg is GPL-licensed as a whole."]
        else:
            out += ["- x264 and x265 are not enabled in this build."]
    out += [
        "- It reaches users only through `scripts/install.ps1`, which runs `pip install` from PyPI on the user's PC. It "
        "is not in the installer, the APK or the repository. Whether that setup step is \"distribution\" by the "
        "project is an owner/legal decision (listed in RELEASE_CANDIDATE_CHECKLIST.md).",
        "- **The Rust video worker does not use FFmpeg or x264.** `native/crates/jarvis-video` encodes H.264 through "
        "Windows Media Foundation (`IMFTransform`, the OS hardware/Microsoft encoder); its only third-party crates are "
        "the `windows` family and proc-macro helpers (all MIT OR Apache-2.0).",
        "- The Android app has no FFmpeg; its on-phone engine is llama.cpp (MIT), pinned at {LLAMA_PIN}.",
        "",
    ]
    return out


def render(root=ROOT, python=None, gradle_tree=None, gradle_cache=None, use_cargo_metadata=True):
    components, findings, notes = sc.collect_all(root, python, use_cargo_metadata, True, gradle_tree, gradle_cache)
    for item in components:
        item["category"] = sc.classify(item["licence"], item["ecosystem"])
    pin = sc.llama_cpp_pin(root) or "(pin not found)"
    av_version = next((c["version"] for c in components if c["ecosystem"] == "pypi" and c["name"].lower() == "av"), "?")
    lines = [
        "# Jarvis licence audit (release candidate)", "",
        "Generated by `scripts/license_audit.py`; do not edit by hand. It lists what each source **declares**: package "
        "metadata, lockfiles, the repo's own catalogs, Gradle POMs from the local cache. It is a triage aid and not a "
        "legal review; nobody has reviewed these licences as a lawyer. Complements (does not replace) "
        "`THIRD_PARTY_NOTICES.md` and `docs/release/LICENSES_AND_NOTICES.md`. Jarvis's own code is Apache-2.0.", "",
        "## What actually ships", "",
        "| Artifact | Contents | Third-party code in it |", "|---|---|---|",
        "| Windows installer (Tauri/NSIS, `tauri.conf.json` bundle target `nsis`) | Desktop app, plus `payload/` "
        "(Jarvis Python source, static files, licences; staged by `scripts/stage_payload.py`, not tracked in git) | "
        "Rust crates and the npm production bundle; vendored three.js, livekit-client, Inter fonts; no Python "
        "packages and no model weights |",
        "| Windows setup (`scripts/install.ps1`, on the user's PC) | Downloads Python 3.11.9 (nuget), uv 0.13.13 (PyPI, MIT or Apache-2.0, pinned SHA-256, deleted afterwards), the packages in "
        "`requirements/*.txt` (PyPI) and speech models (pinned SHA-256) | Everything under *Python packages* below is "
        "obtained here, from its own source, not from Jarvis's installer |",
        "| Android APK/AAB | Kotlin app, llama.cpp (built from source), ONNX Runtime, one Apache-2.0 wake-word model | "
        "The Gradle runtime classpath below |", "",
        "## Totals", "",
    ]
    counts = collections.defaultdict(collections.Counter)
    for item in components:
        counts[item["ecosystem"]][item["category"]] += 1
    cats = [sc.PERMISSIVE, sc.WEAK, sc.STRONG, sc.NONCOMMERCIAL, sc.RESTRICTED, sc.UNKNOWN]
    rows = [[eco, sum(counts[eco].values())] + [counts[eco][c] for c in cats] for eco in sorted(counts)]
    total = ["**all**", len(components)] + [sum(counts[e][c] for e in counts) for c in cats]
    lines += [table(rows + [total], ["Ecosystem", "Components", *cats]), ""]
    lines += ["Dev-only components (npm build tools, Gradle tests and wrapper) are counted above; the tables below say "
              "which are dev-only.", ""]

    lines += ["## Flagged components", "",
              "Anything not permissive. 'Scope' is where it ends up: **shipped** (inside a Jarvis artifact), "
              "**user-installed** (obtained by the setup on the user's PC), **downloaded/optional** (fetched on demand "
              "after consent), **build** (Rust build graph), **dev** (not shipped).", ""]
    for category in ORDER:
        rows = [c for c in components if c["category"] == category]
        if not rows:
            continue
        lines += [f"### {TITLES[category]} ({len(rows)})", ""]
        grouped = collections.OrderedDict()
        for item in rows:
            grouped.setdefault((item["ecosystem"], item["scope"], item["licence"], disposition(item)), []).append(item)
        table_rows = []
        for (eco, scope, licence, note), items in grouped.items():
            names = ", ".join(f"{i['group'] + ':' if i['group'] else ''}{i['name']}" + (f" {i['version']}" if i["version"] else "")
                              for i in items[:6]) + (f" and {len(items) - 6} more" if len(items) > 6 else "")
            table_rows.append([eco, names, licence or "(none declared)", scope, note])
        lines += [table(table_rows, ["Ecosystem", "Component(s)", "Declared licence", "Scope", "Position"]), ""]

    ffmpeg = native_ffmpeg_section(python)
    lines += [line.replace("{AV_VERSION}", av_version).replace("{LLAMA_PIN}", pin) for line in ffmpeg]

    lines += ["## Models", "",
              "**No model weights are tracked in the repository** (`.gitignore` excludes `*.onnx`, `*.bin`, "
              "`*.safetensors`; the one tracked `.onnx` is the Apache-2.0 LiveKit wake-word model). Models are fetched on "
              "the user's machine. Licences below are copied from `requirements/speech-models.json`, "
              "`config/model_catalog.json`, `config/community_catalog.json` and the hand-checked list in "
              "`scripts/third_party_notices.py`: **declared, not re-verified against the model cards.**", ""]
    model_rows = [[c["name"], c["licence"] or "(none)", c["scope"], c["category"], c["origin"]]
                  for c in components if c["ecosystem"] == "model"]
    lines += [table(model_rows, ["Model / engine", "Declared licence", "Scope", "Class", "Source"]), ""]

    lines += ["## Tracked binary assets", "",
              "Every binary file git tracks, grouped. Fonts and the wake-word model have a declared licence; icons and "
              "launcher artwork do not.", ""]
    assets = [c for c in components if c["ecosystem"] == "asset" and c["origin"] != "THIRD_PARTY_NOTICES.md"]
    groups = collections.OrderedDict()
    for item in assets:
        folder = item["name"].rsplit("/", 1)[0]
        groups.setdefault((folder, item["licence"] or "(none declared)", item["scope"]), []).append(item["name"].rsplit("/", 1)[-1])
    lines += [table([[f, lic, scope, len(names), ", ".join(names[:4]) + ("..." if len(names) > 4 else "")]
                     for (f, lic, scope), names in groups.items()], ["Folder", "Licence", "Scope", "Files", "Examples"]), ""]
    lines += ["Vendored/ported code declared in `THIRD_PARTY_NOTICES.md` (three.js, livekit-client, wake-word code, Inter) "
              "is included in the SBOM from that list.", ""]

    lines += ["## Python: lock versus the Jarvis venv", ""]
    if python:
        lines += (["- " + f for f in findings] if findings else ["- No drift."]) + [
            "- The two findings above (pip, setuptools) are tooling, not Jarvis dependencies, when present."]
    else:
        lines += ["No interpreter was given; licences for Python packages are not read in this run."]
    lines += ["", "## Notes from this run", ""] + [f"- {n}" for n in notes] + [
        "- Rust: workspaces `native/` and `desktop/src-tauri/` are listed together; the build graph includes "
        "platform-specific and build-time crates, so this over-counts what is linked into one binary.",
        "- 'See the package', empty and licence-text values are classed **unknown**, never guessed. Hand-set licences "
        "are marked `manual` in the SBOM property `jarvis:licence-source`.",
        ""]
    lines += ["## Not verified", "",
              "- No lawyer reviewed any of this. Model licences and Android AndroidX/ONNX Runtime terms are taken from "
              "the projects' own statements.",
              "- Licence *compatibility* (for example LGPL libraries used under Apache-2.0 code) is not analysed.",
              "- Embedded third-party code inside wheels and crates (a vendored copy with a different licence) is "
              "not detected by metadata.",
              "- The installer payload was not rebuilt for this audit; the sources it is staged from were read.",
              ""]
    return "\n".join(lines), components, findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--python")
    parser.add_argument("--gradle-deps")
    parser.add_argument("--gradle-cache")
    parser.add_argument("--no-cargo-metadata", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the flagged components as JSON instead")
    args = parser.parse_args(argv)
    tree = Path(args.gradle_deps).read_text(encoding="utf-8-sig", errors="replace") if args.gradle_deps else None
    text, components, _findings = render(Path(args.root), args.python, tree, args.gradle_cache,
                                         not args.no_cargo_metadata)
    if args.json:
        flagged = [{k: v for k, v in c.items() if k != "hash"} for c in components if sc.is_flagged(c["category"])]
        print(json.dumps(flagged, indent=1, sort_keys=True))
        return 0
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_bytes(text.encode("utf-8"))
        print(f"wrote {Path(args.out).name}: {len(components)} components, "
              f"{sum(sc.is_flagged(c['category']) for c in components)} flagged", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
