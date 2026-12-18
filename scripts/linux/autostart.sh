#!/usr/bin/env bash
# "Start with my computer" for the Iris desktop app, from the command line. Opt-in and reversible: nothing in Iris
# turns this on by itself. It writes (or removes) one file, ${XDG_CONFIG_HOME:-~/.config}/autostart/iris-desktop.desktop.
# The in-app switch in Settings writes the same file (the app registers its autostart name as "iris-desktop").
#   autostart.sh enable [--exec PATH] [--dry-run]    PATH defaults to /usr/bin/iris-desktop (the .deb)
#   autostart.sh disable [--dry-run]
#   autostart.sh status
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -n "${HOME:-}" ] || { echo "ERROR: HOME is not set." >&2; exit 1; }
DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
FILE="$DIR/iris-desktop.desktop"
LEGACY=(Iris.desktop jarvis-desktop.desktop)

ACTION="${1:-}"; [ $# -gt 0 ] && shift
EXEC_PATH="/usr/bin/iris-desktop"; DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --exec) [ $# -ge 2 ] || { echo "ERROR: --exec needs a path" >&2; exit 1; }; EXEC_PATH="$2"; shift ;;
    --dry-run) DRY=1 ;;
    *) echo "ERROR: unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done

case "$ACTION" in
  enable)
    [ -x "$EXEC_PATH" ] || { echo "ERROR: $EXEC_PATH is not an executable file (install the .deb or pass --exec PATH)." >&2; exit 1; }
    PY="$(command -v python3 || true)"; [ -n "$PY" ] || { echo "ERROR: python3 is needed." >&2; exit 1; }
    TEXT="$("$PY" "$HERE/unit_gen.py" desktop --exec "$EXEC_PATH")"
    if [ "$DRY" = 1 ]; then printf '[dry-run] write %s:\n%s\n' "$FILE" "$TEXT"; exit 0; fi
    mkdir -p "$DIR"; printf '%s\n' "$TEXT" > "$FILE"
    echo "Iris will start in the tray when you sign in. Undo: $0 disable (or the Settings switch)." ;;
  disable)
    for name in iris-desktop.desktop "${LEGACY[@]}"; do
      if [ "$DRY" = 1 ]; then [ -e "$DIR/$name" ] && echo "[dry-run] rm $DIR/$name"; else rm -f "$DIR/$name"; fi
    done
    [ "$DRY" = 1 ] || echo "Start with my computer is off." ;;
  status) if [ -f "$FILE" ]; then echo "on ($FILE)"; else echo "off"; fi ;;
  *) echo "Usage: autostart.sh enable [--exec PATH] [--dry-run] | disable [--dry-run] | status" >&2; exit 1 ;;
esac
