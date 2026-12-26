#!/bin/bash
# Install the Iris server on a Mac, for the account that runs it. Apple silicon, macOS 14 or newer.
# NOT TRIED ON A REAL MAC YET: see docs/macos/MACOS_SUPPORT.md.
#
#   bash scripts/macos/install.sh [--dry-run] [--yes] [--no-ollama] [--no-model] [--no-start]
#
# No administrator password: everything goes into one folder of your own account, plus one small file that starts Iris
# when you sign in. Run it again to update or repair; your data stays.
#   DATA = ~/Library/Application Support/iris-local (or $IRIS_DATA_DIR, the folder the server itself uses)
#   DATA/app    the Iris server      DATA/venv   its Python packages
#   DATA/tools  uv, Python 3.11 and, when this Mac has none, Ollama
#   ~/Library/LaunchAgents/local.iris.server.plist
# Downloads: uv and Ollama from their own GitHub releases, checked against the SHA-256 written below; Python through uv (which
# checks it); the packages from PyPI at the exact versions and hashes in requirements/macos.lock. A wrong checksum stops here.
#
# Written for what every Mac has: bash 3.2 (no lower-casing in ${}, no empty arrays under set -u) and the BSD tools.
set -euo pipefail
{ # bash reads the whole script before it runs any of it
UV_VERSION="0.13.15"
UV_FILE="uv-aarch64-apple-darwin.tar.gz"
UV_SHA256="fd5de59c5e2bb987ee79ecfc4176973a0ad0befa8a8833e2dbf09a17678a6c21"
OLLAMA_VERSION="v0.40.22"
OLLAMA_FILE="ollama-darwin.tgz"
OLLAMA_SHA256="52d17a0e4611b998c30aab437361a93503e0a9d0c9dc89e8f7eec21794aaa042"
PYTHON="cpython-3.11-macos-aarch64-none"
PORT=8765
LABEL="local.iris.server"
NEED_GB=12

DRY=0; YES=0; OLLAMA=1; MODEL=1; START=1; TMP=""; HEALTH=""; RESTART=0
SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

say() { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
plan() { printf '   [dry run] %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
cleanup() {
  if [ -n "$TMP" ] && [ -d "$TMP" ]; then rm -rf "$TMP"; fi
  # An update that stopped half-way: the Iris that was running starts again.
  if [ "$RESTART" = 1 ]; then launchctl bootstrap "$DOMAIN" "$AGENT" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --no-ollama) OLLAMA=0 ;;
    --no-model) MODEL=0 ;;
    --no-start) START=0 ;;
    -h|--help)
      printf '%s\n' "Usage: bash install.sh [--dry-run] [--yes] [--no-ollama] [--no-model] [--no-start]" \
        "  --dry-run    show every step and change nothing" "  --yes        do not ask before starting" \
        "  --no-ollama  do not download Ollama (local AI needs it)" \
        "  --no-model   do not download an AI model now" "  --no-start   set everything up, but do not start Iris now"
      exit 0 ;;
    *) die "I don't know the option $1. Try --help." ;;
  esac
  shift
done

# ---- this Mac -------------------------------------------------------------------------------------------------------
check_mac() {
  say "Checking this Mac"
  [ "$(uname -s)" = "Darwin" ] || die "This installer is for macOS. On Windows use scripts/install.ps1, on Linux scripts/linux/install.sh."
  [ "$(id -u)" != 0 ] || die "Do not use sudo. Run it as yourself: Iris is installed for your own account."
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "Your home folder was not found."
  # A Terminal that runs under Rosetta says x86_64 on Apple silicon too.
  if [ "$(uname -m)" != "arm64" ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || true)" != 1 ]; then
    die "This Mac has an Intel processor. Iris needs an Apple silicon Mac (M1 or newer): a security part it uses is no longer made for Intel Macs."
  fi
  local version major
  version="$(sw_vers -productVersion)"; major="${version%%.*}"
  [ "$major" -ge 14 ] 2>/dev/null || die "This Mac has macOS $version. Iris needs macOS 14 (Sonoma) or newer. You can update in System Settings > General > Software Update."
  note "macOS $version, Apple silicon: ok"

  DATA="${IRIS_DATA_DIR:-$HOME/Library/Application Support/iris-local}"
  case "$DATA" in /*) ;; *) die "IRIS_DATA_DIR must be a full path." ;; esac
  case "$DATA" in *:*|*$'\n'*) die "The folder name must not contain ':' or a line break: $DATA" ;; esac
  case "$DATA" in /|"$HOME"|"$HOME/") die "Refusing to use $DATA as the Iris folder." ;; esac
  case "$SOURCE/" in "$DATA"/*) die "You are running the installed copy. Run install.sh from the folder you downloaded." ;; esac
  APP="$DATA/app"; VENV="$DATA/venv"; TOOLS="$DATA/tools"
  AGENT="$HOME/Library/LaunchAgents/$LABEL.plist"
  DOMAIN="gui/$(id -u)"

  local file
  for file in voice_call_server.py scripts/macos/iris_server.py scripts/macos/launch_agent.py requirements/macos.lock requirements/linux-ci-build.lock; do
    [ -f "$SOURCE/$file" ] || die "This copy of Iris is not complete ($file is missing). Download it again."
  done
  local free
  free="$(df -Pk "$HOME" | awk 'NR==2 {print int($4 / 1048576)}')"
  [ "$free" -ge "$NEED_GB" ] || die "Only $free GB is free on this Mac. Iris needs about $NEED_GB GB with an AI model."
}

ollama_found() {
  command -v ollama >/dev/null 2>&1 || [ -x /Applications/Ollama.app/Contents/Resources/ollama ] || [ -x /usr/local/bin/ollama ] || [ -x /opt/homebrew/bin/ollama ]
}

show_plan() {
  say "What will happen"
  note "Iris goes into:   $DATA"
  note "It starts when you sign in: $AGENT"
  note "Downloads: Python and its packages (some hundred MB)"
  if [ "$OLLAMA" = 1 ] && ollama_found; then OLLAMA=0; note "Ollama is already on this Mac and will be used"
  elif [ "$OLLAMA" = 1 ]; then note "Downloads: Ollama, which runs AI on this Mac (194 MB)"
  else note "Ollama: not downloaded (--no-ollama). Local AI needs it."; fi
  if [ "$MODEL" = 1 ]; then note "Downloads: one AI model that suits this Mac (1 to 7 GB)"; fi
  note "No administrator password is needed."
  if [ "$DRY" = 1 ]; then note "DRY RUN: nothing will be changed."; return 0; fi
  if [ "$YES" = 1 ]; then return 0; fi
  [ -t 0 ] || die "Nobody can answer the question here. Add --yes to go on without it."
  local answer
  printf '\nGo on? [y/N] '
  read -r answer
  case "$answer" in y|Y|yes|YES|Yes) ;; *) die "You said no. Nothing was changed." ;; esac
}

# ---- downloads ------------------------------------------------------------------------------------------------------
fetch() { # url file sha256
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 --output "$2" "$1" \
    || die "The download failed: $1. Check the internet connection and run this again."
  local actual
  actual="$(shasum -a 256 "$2" | cut -d' ' -f1)"
  [ "$actual" = "$3" ] || die "The download is not the expected file (checksum $actual, expected $3). It was not used: $1"
}

get_uv() {
  UV="$TOOLS/uv/uv"
  if [ "$DRY" = 1 ]; then plan "download uv $UV_VERSION, check its SHA-256, put it into $TOOLS/uv"; return 0; fi
  if [ -x "$UV" ] && "$UV" --version 2>/dev/null | grep -q "^uv $UV_VERSION"; then return 0; fi
  fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_FILE" "$TMP/$UV_FILE" "$UV_SHA256"
  rm -rf "$TOOLS/uv.new"; mkdir -p "$TOOLS/uv.new"
  tar -xzf "$TMP/$UV_FILE" -C "$TOOLS/uv.new" --strip-components 1
  [ -x "$TOOLS/uv.new/uv" ] || die "The uv download has no uv in it."
  rm -rf "$TOOLS/uv"; mv "$TOOLS/uv.new" "$TOOLS/uv"
}

get_python() {
  say "Python and its packages (this can take some minutes)"
  get_uv
  if [ "$DRY" = 1 ]; then
    plan "install Python 3.11 into $TOOLS/python and make $VENV"
    plan "install the exact packages of requirements/macos.lock, each checked against its hash"
    return 0
  fi
  export UV_PYTHON_INSTALL_DIR="$TOOLS/python" UV_CACHE_DIR="$TMP/uv-cache" UV_NO_CONFIG=1
  if ! "$VENV/bin/python" -c 'import platform, sys; sys.exit(sys.version_info[:2] != (3, 11) or platform.machine() != "arm64")' 2>/dev/null; then
    rm -rf "$VENV"
    "$UV" python install --no-bin "$PYTHON" || die "Python could not be downloaded. Check the internet connection and run this again."
    "$UV" venv --managed-python --python "$PYTHON" "$VENV"
  fi
  "$UV" pip sync --quiet --python "$VENV/bin/python" --only-binary :all: --no-binary http-ece --require-hashes --build-constraint "$SOURCE/requirements/linux-ci-build.lock" \
    "$SOURCE/requirements/macos.lock" || die "The Python packages could not be installed. Check the internet connection and run this again."
}

get_ollama() {
  [ "$OLLAMA" = 1 ] || return 0
  say "Ollama (runs AI on this Mac)"
  if [ "$DRY" = 1 ]; then plan "download Ollama $OLLAMA_VERSION, check its SHA-256, put it into $TOOLS/ollama"; return 0; fi
  if [ -x "$TOOLS/ollama/ollama" ] && [ "$(cat "$TOOLS/ollama/.version" 2>/dev/null)" = "$OLLAMA_VERSION" ]; then note "already there"; return 0; fi
  fetch "https://github.com/ollama/ollama/releases/download/$OLLAMA_VERSION/$OLLAMA_FILE" "$TMP/$OLLAMA_FILE" "$OLLAMA_SHA256"
  rm -rf "$TOOLS/ollama.new"; mkdir -p "$TOOLS/ollama.new"
  tar -xzf "$TMP/$OLLAMA_FILE" -C "$TOOLS/ollama.new"
  [ -x "$TOOLS/ollama.new/ollama" ] || die "The Ollama download has no ollama in it."
  printf '%s\n' "$OLLAMA_VERSION" > "$TOOLS/ollama.new/.version"
  rm -rf "$TOOLS/ollama"; mv "$TOOLS/ollama.new" "$TOOLS/ollama"
}

# ---- the server -----------------------------------------------------------------------------------------------------
stop_server() {
  if [ "$DRY" = 1 ]; then plan "stop Iris if it is running"; return 0; fi
  if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
    say "Stopping the running copy of Iris"
    if [ -f "$AGENT" ]; then RESTART=1; fi
    launchctl bootout "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
    local i=0
    while launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; do   # it is still ending; starting it now would fail
      i=$((i + 1)); [ "$i" -lt 30 ] || die "Iris did not stop. Restart the Mac and run this again."
      sleep 1
    done
  fi
  if curl --silent --max-time 2 --output /dev/null "http://127.0.0.1:$PORT/"; then
    die "Something else already answers on this Mac at port $PORT, which Iris needs. Close it (perhaps an Iris you started by hand) and run this again."
  fi
}

copy_app() {
  say "Copying Iris"
  if [ "$DRY" = 1 ]; then plan "copy $SOURCE to $APP"; return 0; fi
  rm -rf "$APP.new"; mkdir -p "$APP.new"
  (cd "$SOURCE" && COPYFILE_DISABLE=1 tar --exclude ./.git --exclude ./.claude --exclude ./android --exclude ./desktop --exclude ./website \
      --exclude node_modules --exclude __pycache__ -cf - .) | (cd "$APP.new" && tar -xf -)
  [ -f "$APP.new/voice_call_server.py" ] || die "Copying Iris did not work. Is the disk full?"
  rm -rf "$APP.old"
  if [ -d "$APP" ]; then mv "$APP" "$APP.old"; fi
  mv "$APP.new" "$APP"
  rm -rf "$APP.old"
}

get_model() {
  [ "$MODEL" = 1 ] || return 0
  say "An AI model (Iris needs one to answer)"
  if [ "$DRY" = 1 ]; then plan "ask, then download the AI model that suits this Mac"; return 0; fi
  local name
  export PATH="$TOOLS/ollama:$PATH"
  ollama_found || { note "Not now: there is no Ollama on this Mac to run it."; return 0; }
  if [ -n "${IRIS_DATA_DIR:-}" ]; then export IRIS_DATA_DIR; fi
  name="$("$VENV/bin/python" "$APP/scripts/macos/get_model.py" --show)" || { note "Iris could not choose a model."; return 0; }
  if [ "$YES" != 1 ]; then
    local answer
    printf 'Download %s now? [Y/n] ' "$name"
    read -r answer
    case "$answer" in n|N|no|NO|No) MODEL=0 ;; esac
  fi
  if [ "$MODEL" = 1 ] && "$VENV/bin/python" "$APP/scripts/macos/get_model.py"; then return 0; fi
  note "No model was downloaded. Iris cannot answer until it has one. To get it later:"
  note "  \"$VENV/bin/python\" \"$APP/scripts/macos/get_model.py\""
}

start_server() {
  say "Starting Iris when you sign in"
  if [ "$DRY" = 1 ]; then
    plan "write $AGENT"
    if [ "$START" = 1 ]; then plan "start Iris and wait until http://127.0.0.1:$PORT answers"; fi
    return 0
  fi
  mkdir -p "$DATA/logs" "$HOME/Library/LaunchAgents"
  if [ -n "${IRIS_DATA_DIR:-}" ]; then
    "$VENV/bin/python" "$APP/scripts/macos/launch_agent.py" write --app "$APP" --venv "$VENV" --tools "$TOOLS" --data "$DATA" --out "$AGENT" --data-env
  else
    "$VENV/bin/python" "$APP/scripts/macos/launch_agent.py" write --app "$APP" --venv "$VENV" --tools "$TOOLS" --data "$DATA" --out "$AGENT"
  fi
  printf '{\n  "installer": "scripts/macos/install.sh",\n  "installed": "%s"\n}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$DATA/install.json"
  if [ "$START" != 1 ]; then RESTART=0; note "Iris starts the next time you sign in."; return 0; fi
  RESTART=0
  launchctl enable "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
  launchctl bootstrap "$DOMAIN" "$AGENT" || die "macOS did not start Iris. Sign out, sign in again and open http://127.0.0.1:$PORT. (Over a remote login this step cannot work.)"
  local i=0
  while [ "$i" -lt 90 ]; do
    if curl --fail --silent --max-time 2 --output /dev/null "http://127.0.0.1:$PORT/api/v1/health"; then HEALTH=ok; return 0; fi
    i=$((i + 1)); sleep 1
  done
  die "Iris was installed but does not answer yet. What went wrong is in: $DATA/logs/server.log"
}

finish() {
  if [ "$DRY" = 1 ]; then say "Dry run done"; note "Nothing was changed."; return 0; fi
  say "Done"
  if [ "$HEALTH" = ok ]; then note "Iris is running. Open this in your browser:  http://127.0.0.1:$PORT"; fi
  note "It asks for a PIN once. To see the PIN:"
  note "  \"$VENV/bin/python\" \"$APP/voice_call_server.py\" --show-pin"
  note "Only this Mac can reach it. For your phone, install Tailscale: https://tailscale.com/download/mac"
  note "macOS may tell you that a background item was added. That is Iris."
  note "To remove Iris:  bash \"$APP/scripts/macos/uninstall.sh\""
}

umask 077
check_mac
show_plan
if [ "$DRY" != 1 ]; then TMP="$(mktemp -d)"; mkdir -p "$TOOLS"; fi
stop_server
get_python
get_ollama
copy_app
get_model
start_server
finish
exit 0
}
