#!/bin/bash
# Remove Iris from this Mac: stops it, removes the file that starts it when you sign in, the app, Python and the tools.
# Your data (chats, settings, paired phones) stays unless you say yes, or pass --purge-data.
# NOT TRIED ON A REAL MAC YET: see docs/macos/MACOS_SUPPORT.md.
#   bash uninstall.sh [--dry-run] [--yes] [--purge-data]
set -euo pipefail
{ # bash reads the whole script before it deletes its own folder
LABEL="local.iris.server"
DRY=0; YES=0; PURGE=0
say() { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then printf '   [dry run] %s\n' "$*"; else "$@"; fi; }

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --purge-data) PURGE=1 ;;
    -h|--help) printf '%s\n' "Usage: bash uninstall.sh [--dry-run] [--yes] [--purge-data]"; exit 0 ;;
    *) die "I don't know the option $arg. Try --help." ;;
  esac
done
[ "$(uname -s)" = "Darwin" ] || die "This script is for macOS."
[ "$(id -u)" != 0 ] || die "Do not use sudo. Run it as yourself."
[ -n "${HOME:-}" ] || die "Your home folder was not found."
DATA="${IRIS_DATA_DIR:-$HOME/Library/Application Support/iris-local}"
AGENT="$HOME/Library/LaunchAgents/$LABEL.plist"
JOB="gui/$(id -u)/$LABEL"
case "$DATA" in /|"$HOME"|"$HOME/") die "Refusing to use $DATA as the Iris folder." ;; /*) ;; *) die "IRIS_DATA_DIR must be a full path." ;; esac
# Only a folder the installer made: a mistyped IRIS_DATA_DIR must not cost someone their files.
[ -f "$DATA/install.json" ] || [ -d "$DATA/tools/uv" ] || die "Iris is not installed in $DATA. Nothing was changed."

if [ "$DRY" != 1 ] && [ "$YES" != 1 ]; then
  [ -t 0 ] || die "Nobody can answer the question here. Add --yes to go on without it."
  printf 'Remove Iris from this Mac? Your data is kept. [y/N] '
  read -r answer
  case "$answer" in y|Y|yes|YES|Yes) ;; *) die "You said no. Nothing was changed." ;; esac
fi

say "Stopping Iris"
if launchctl print "$JOB" >/dev/null 2>&1; then run launchctl bootout "$JOB" || true; fi
run rm -f "$AGENT"

say "Removing the program"
for part in app app.new app.old venv tools install.json; do run rm -rf "$DATA/$part"; done

say "Your data"
if [ "$PURGE" != 1 ] && [ "$DRY" != 1 ] && [ "$YES" != 1 ]; then
  printf 'Also delete your chats, settings and paired phones? This cannot be undone. [y/N] '
  read -r answer
  case "$answer" in y|Y|yes|YES|Yes) PURGE=1 ;; esac
fi
if [ "$PURGE" = 1 ]; then run rm -rf "$DATA"; else note "Kept in: $DATA"; fi
note "Keys you saved are in the Keychain. To remove them, open Keychain Access and search for iris-local."
note "AI models you downloaded stay in ~/.ollama. Other programs may use them."
say "Done"
exit 0
}
