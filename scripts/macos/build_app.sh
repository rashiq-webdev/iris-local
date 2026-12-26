#!/bin/bash
# Build the Iris desktop app for Apple silicon: Iris.app in a .dmg, with SHA256SUMS next to it, in dist-macos/.
# NOT TRIED YET. Needs a Mac with Xcode's command line tools, Node 22 and Rust with the target aarch64-apple-darwin.
#   bash scripts/macos/build_app.sh [--dry-run]
#
# The app gets an "ad-hoc" signature (tauri.macos.conf.json: signingIdentity "-"). That lets Apple silicon run it at all, but it
# names nobody: on another Mac, Gatekeeper stops it until its owner allows it. Signing with a Developer ID and notarising
# need an Apple Developer account: docs/macos/MACOS_SUPPORT.md. This script never publishes anything.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET="aarch64-apple-darwin"
DRY=0
case "${1:-}" in "") ;; --dry-run) DRY=1 ;; *) echo "Usage: bash build_app.sh [--dry-run]" >&2; exit 1 ;; esac
run() { if [ "$DRY" = 1 ]; then printf '[dry run] %s\n' "$*"; else "$@"; fi; }

[ "$(uname -s)" = "Darwin" ] || { echo "STOPPED: the Mac app can only be built on a Mac." >&2; exit 1; }
for tool in node npm cargo xcrun; do
  command -v "$tool" >/dev/null 2>&1 || { echo "STOPPED: $tool is missing (Xcode command line tools, Node 22, Rust)." >&2; exit 1; }
done
cd "$ROOT/desktop"
run npm ci
run npx tauri build --target "$TARGET" --bundles app,dmg
if [ "$DRY" = 1 ]; then exit 0; fi

rm -rf "$ROOT/dist-macos"; mkdir -p "$ROOT/dist-macos"
cp src-tauri/target/"$TARGET"/release/bundle/dmg/*.dmg "$ROOT/dist-macos/"
cd "$ROOT/dist-macos"
shasum -a 256 ./*.dmg | tee SHA256SUMS
echo "Built in $ROOT/dist-macos. Ad-hoc signed only, not notarised, not published."
