#!/usr/bin/env bash
# Remove the Iris server installed by install.sh: stops and disables the systemd user units, removes the units, the autostart entry, the
# app, the Python environment and the tools. Your data (chats, settings, pairing records) is KEPT unless you say yes
# (or pass --purge-data). Secrets in the Secret Service (GNOME Keyring) are never touched here.
#   uninstall.sh [--dry-run] [--yes] [--purge-data]
set -euo pipefail

# The whole body is one brace group, so bash has read it all before the script deletes its own folder.
{
DRY=0; YES=0; PURGE=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --purge-data) PURGE=1 ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 1 ;;
  esac
done

say() { printf '== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then printf '   [dry-run] %s\n' "$*"; else "$@"; fi; }

[ "${IRIS_TEST_OS:-$(uname -s)}" = "Linux" ] || die "This script is for Linux."
[ -n "${HOME:-}" ] || die "HOME is not set."
DATA="${IRIS_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/iris-local}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
case "$DATA" in /|"$HOME"|"") die "Refusing to use '$DATA' as the Iris folder." ;; esac

if [ "$DRY" != 1 ] && [ "$YES" != 1 ]; then
  [ -t 0 ] || die "Not a terminal: add --yes to uninstall without a question."
  read -r -p "Remove the Iris server from $DATA (your data is kept)? [y/N] " answer
  case "$answer" in y|Y|yes|YES) ;; *) die "Cancelled." ;; esac
fi

say "Stopping the services"
SYSTEMD=0
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ] && systemctl --user show-environment >/dev/null 2>&1; then SYSTEMD=1; fi
for unit in iris-server.service iris-ollama.service; do
  if [ "$SYSTEMD" = 1 ]; then
    if systemctl --user cat "$unit" >/dev/null 2>&1; then
      run systemctl --user disable --now "$unit" || true
    fi
  else
    note "systemd --user is not running: nothing to stop for $unit (stop a hand-started server yourself)"
  fi
  run rm -f "$UNIT_DIR/$unit"
done
[ "$SYSTEMD" = 1 ] && run systemctl --user daemon-reload

say "Removing the autostart entry (Start with my computer)"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
for name in iris-desktop.desktop Iris.desktop jarvis-desktop.desktop; do
  run rm -f "$AUTOSTART_DIR/$name"
done

say "Removing the program files"
for part in app app.new app.old app.prev app.swap updates venv tools install.json; do
  run rm -rf "$DATA/$part"
done

say "Your data"
if [ -d "$DATA" ] && [ -n "$(ls -A "$DATA" 2>/dev/null)" ]; then
  note "left in $DATA: chats, settings, pairing records, logs"
  if [ "$PURGE" != 1 ] && [ "$DRY" != 1 ] && [ "$YES" != 1 ]; then
    read -r -p "Delete this data too? This cannot be undone. [y/N] " answer
    case "$answer" in y|Y|yes|YES) PURGE=1 ;; esac
  fi
  if [ "$PURGE" = 1 ]; then run rm -rf "$DATA"; note "deleted $DATA"; else note "kept (default). Delete it yourself with: rm -rf \"$DATA\""; fi
else
  note "no data folder content"
fi
note "Secrets in the Secret Service (keyring entries for Iris) are not removed by this script."
say "Done"
exit 0
}
