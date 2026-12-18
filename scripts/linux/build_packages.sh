#!/usr/bin/env bash
# Build the Iris desktop app as a .deb and an AppImage on Ubuntu and write SHA256SUMS next to them.
# It never signs anything and never publishes: the output stays in dist-linux/ for you to inspect.
#
#   scripts/linux/build_packages.sh [--check] [--dry-run] [--out DIR]
#     --check     only report which build tools and libraries are missing (and the apt command), build nothing
#     --dry-run   print the build commands, run none
#     --out DIR   output folder (default: dist-linux in the repository root)
# Needs (Ubuntu 22.04+; this script never runs apt or sudo):
#   sudo apt install libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev patchelf \
#                    build-essential curl pkg-config
#   plus Node 22 (with npm) and a Rust toolchain (rustup).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
CHECK=0; DRY=0; OUT="$ROOT/dist-linux"
while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK=1 ;;
    --dry-run) DRY=1 ;;
    --out) [ $# -ge 2 ] || { echo "ERROR: --out needs a folder" >&2; exit 1; }; OUT="$2"; shift ;;
    -h|--help) sed -n "2,14p" "$0"; exit 0 ;;
    *) echo "ERROR: unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done

[ "${IRIS_TEST_OS:-$(uname -s)}" = "Linux" ] || { echo "ERROR: the .deb and AppImage are built on Linux." >&2; exit 1; }

# Never sign: remove anything that could make Tauri or the AppImage tooling sign or upload.
unset TAURI_SIGNING_PRIVATE_KEY TAURI_SIGNING_PRIVATE_KEY_PASSWORD SIGN SIGN_KEY APPIMAGETOOL_SIGN_PASSPHRASE GPG_TTY || true

MISSING_CMDS=(); MISSING_PKGS=()
need_cmd() { command -v "$1" >/dev/null 2>&1 || { MISSING_CMDS+=("$1"); [ -n "${2:-}" ] && MISSING_PKGS+=("$2"); return 0; }; }
need_lib() { # pkg-config-name apt-package
  if command -v pkg-config >/dev/null 2>&1; then pkg-config --exists "$1" 2>/dev/null || { MISSING_CMDS+=("lib:$1"); MISSING_PKGS+=("$2"); }; fi
}
need_cmd node ""; need_cmd npm ""; need_cmd cargo ""; need_cmd rustc ""
need_cmd pkg-config pkg-config; need_cmd patchelf patchelf; need_cmd cc build-essential; need_cmd sha256sum coreutils
need_lib webkit2gtk-4.1 libwebkit2gtk-4.1-dev
need_lib gtk+-3.0 libgtk-3-dev
need_lib ayatana-appindicator3-0.1 libayatana-appindicator3-dev
need_lib librsvg-2.0 librsvg2-dev

if [ ${#MISSING_CMDS[@]} -gt 0 ]; then
  echo "Missing: ${MISSING_CMDS[*]}"
  if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
    echo "Run this yourself (this script never uses sudo):"
    echo "    sudo apt install $(printf '%s\n' "${MISSING_PKGS[@]}" | sort -u | tr '\n' ' ')"
  fi
  echo "Node 22 and Rust come from nodejs.org / rustup.rs, not apt."
  [ "$CHECK" = 1 ] || [ "$DRY" = 1 ] || exit 1
elif [ "$CHECK" = 1 ]; then
  echo "All build tools and libraries are present."
fi
if [ "$CHECK" = 1 ]; then
  if [ ${#MISSING_CMDS[@]} -eq 0 ]; then exit 0; else exit 1; fi
fi

run() { if [ "$DRY" = 1 ]; then printf '[dry-run] %s\n' "$*"; else "$@"; fi; }
cd "$ROOT/desktop"
run npm ci
# --bundles on the command line is the same choice tauri.linux.conf.json makes; stating it twice keeps a stray local
# config from adding other targets.
run npx tauri build --bundles deb,appimage

BUNDLE="$ROOT/desktop/src-tauri/target/release/bundle"
if [ "$DRY" = 1 ]; then
  echo "[dry-run] copy $BUNDLE/deb/*.deb and $BUNDLE/appimage/*.AppImage into $OUT"
  echo "[dry-run] (cd $OUT && sha256sum *.deb *.AppImage > SHA256SUMS)"
  exit 0
fi
shopt -s nullglob
files=("$BUNDLE"/deb/*.deb "$BUNDLE"/appimage/*.AppImage)
[ ${#files[@]} -ge 2 ] || { echo "ERROR: expected a .deb and an .AppImage under $BUNDLE; found ${#files[@]} file(s)." >&2; exit 1; }
mkdir -p "$OUT"
cp -- "${files[@]}" "$OUT/"
( cd "$OUT" && sha256sum -- *.deb *.AppImage > SHA256SUMS && cat SHA256SUMS )
echo "Built in $OUT. Not signed, not published. Check them with: sha256sum -c SHA256SUMS"
