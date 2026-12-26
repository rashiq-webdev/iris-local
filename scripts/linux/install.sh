#!/usr/bin/env bash
# Install the Iris server on Linux for the current user. Ubuntu 22.04/24.04/26.04 x86_64 (glibc) is the target; other
# glibc x86_64 distributions (Debian, Fedora, Arch, openSUSE and their derivatives) are untested and only proceed with
# --allow-untested. No root, no sudo: when a package is missing this prints the exact command for your distribution
# (apt, dnf, pacman or zypper) for you to run, and never runs it. See docs/linux/DISTRO_SUPPORT.md.
#
#   scripts/linux/install.sh [--dry-run] [--yes] [--with-cloud] [--install-ollama] [--source DIR|FILE.tar.gz]
#                            [--no-systemd] [--no-start] [--with-autostart [--autostart-exec PATH]] [--allow-untested]
#   scripts/linux/install.sh --update (--source FILE.tar.gz | --manifest URL)   update, keeping the old app for rollback
#   scripts/linux/install.sh --rollback                                          go back to the kept previous app
#
# Layout (DATA = $IRIS_DATA_DIR, else ${XDG_DATA_HOME:-~/.local/share}/iris-local, the folder the server itself uses):
#   DATA/app      the Iris server source      DATA/venv   its Python environment
#   DATA/tools    uv, a managed Python 3.11 and Ollama (only what you asked for)
#   ~/.config/systemd/user/iris-server.service (and iris-ollama.service with --install-ollama)
# Downloads (each only when needed): uv from github.com/astral-sh/uv, Ollama from github.com/ollama/ollama
# (--install-ollama only), Python packages from PyPI. Each archive is checked against the SHA-256 the release publishes
# next to it; a mismatch aborts. That protects against a damaged or tampered download, not against a compromised release.
set -euo pipefail

UV_VERSION="${IRIS_UV_VERSION:-0.13.15}"
OLLAMA_VERSION="${IRIS_OLLAMA_VERSION:-v0.40.22}"
SERVER_PORT=8765
OLLAMA_PORT=11436

ALLOW_UNTESTED=0; DRY=0; YES=0; WITH_CLOUD=0; INSTALL_OLLAMA=0; NO_SYSTEMD=0; NO_START=0; WITH_AUTOSTART=0; AUTOSTART_EXEC="/usr/bin/iris-desktop"; SOURCE=""; UPDATE=0; ROLLBACK=0; MANIFEST=""
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP=""

say() { printf '== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
cleanup() { [ -n "$TMP" ] && [ -d "$TMP" ] && rm -rf "$TMP"; return 0; }
trap cleanup EXIT

usage() {
  cat <<'USAGE'
Usage: install.sh [options]
  --dry-run          print every action, change nothing
  --yes              do not ask for confirmation
  --with-cloud       also install the optional cloud brain (anthropic package)
  --install-ollama   download the official Ollama release (checksum verified) and run a listener on 127.0.0.1:11436
  --update           update an existing install; the previous app is kept in DATA/app.prev (needs --source or --manifest)
  --manifest URL     with --update: fetch the release manifest, download the archive, verify its SHA-256 (refuses on mismatch)
  --rollback         swap DATA/app and DATA/app.prev (the version before the last --update) and restart the service
  --source PATH      install from this source folder or release tarball (default: the checkout this script is in)
  --no-systemd       write the unit files but do not enable or start anything
  --no-start         enable the service but do not start it now
  --with-autostart   also make the desktop app start in the tray at sign-in (opt-in; off by default; undo: autostart.sh disable)
  --autostart-exec P with --with-autostart: the desktop app to start (default /usr/bin/iris-desktop, from the .deb)
  --allow-untested   go on even though this distribution or Ubuntu release was never tested (never for musl, non-x86_64, NixOS)
  -h, --help         this text
Environment: IRIS_DATA_DIR, IRIS_TEST_OS/ARCH/LIBC and IRIS_OS_RELEASE (tests), XDG_DATA_HOME, XDG_CONFIG_HOME, IRIS_UV_VERSION, IRIS_OLLAMA_VERSION
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --yes|-y) YES=1 ;;
    --with-cloud) WITH_CLOUD=1 ;;
    --install-ollama) INSTALL_OLLAMA=1 ;;
    --no-systemd) NO_SYSTEMD=1 ;;
    --no-start) NO_START=1 ;;
    --with-autostart) WITH_AUTOSTART=1 ;;
    --autostart-exec) [ $# -ge 2 ] || die "--autostart-exec needs a path"; AUTOSTART_EXEC="$2"; WITH_AUTOSTART=1; shift ;;
    --allow-untested) ALLOW_UNTESTED=1 ;;
    --update) UPDATE=1 ;;
    --rollback) ROLLBACK=1 ;;
    --manifest) [ $# -ge 2 ] || die "--manifest needs a URL"; MANIFEST="$2"; shift ;;
    --source) [ $# -ge 2 ] || die "--source needs a folder or tarball"; SOURCE="$2"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
  shift
done

# ---- run or print -------------------------------------------------------------------------------------------------
run() {
  if [ "$DRY" = 1 ]; then printf '   [dry-run] %s\n' "$*"; else "$@"; fi
}

# ---- 1. this machine ----------------------------------------------------------------------------------------------
# Family names match jarvis_core/linux_distro.py (tests/test_linux_distro.py checks that they agree).
distro_family() { # ID ID_LIKE... -> debian | fedora | arch | suse | unknown
  local tok
  for tok in "$@"; do
    case "$tok" in
      debian|ubuntu) echo debian; return ;;
      fedora|rhel|centos) echo fedora; return ;;
      arch) echo arch; return ;;
      suse|opensuse|opensuse-leap|opensuse-tumbleweed|sles) echo suse; return ;;
    esac
  done
  echo unknown
}

detect_libc() { # glibc | musl
  if [ -n "${IRIS_TEST_LIBC:-}" ]; then echo "$IRIS_TEST_LIBC"; return; fi
  if ls /lib/ld-musl-*.so.1 /usr/lib/ld-musl-*.so.1 >/dev/null 2>&1; then echo musl; return; fi
  if command -v ldd >/dev/null 2>&1 && ldd --version 2>&1 | grep -qi musl; then echo musl; return; fi
  echo glibc
}

# the install command for the packages this script itself needs: the names are the same on every family
pkg_command() { # packages...
  case "$FAMILY" in
    debian) echo "sudo apt install $*" ;;
    fedora) echo "sudo dnf install $*" ;;
    arch) echo "sudo pacman -S --needed $*" ;;
    suse) echo "sudo zypper install $*" ;;
    *) echo "" ;;
  esac
}

check_platform() {
  say "Checking this machine"
  [ "${IRIS_TEST_OS:-$(uname -s)}" = "Linux" ] || die "This installer is for Linux. On Windows use scripts/install.ps1."
  local arch="${IRIS_TEST_ARCH:-$(uname -m)}"
  [ "$arch" = "x86_64" ] || die "Only x86_64 (amd64) Linux is supported (found $arch). aarch64/arm64 is not supported yet: the uv and Ollama downloads and several Python wheels are chosen for x86_64."
  [ "$(detect_libc)" = "glibc" ] || die "This system uses musl libc (Alpine and similar). Iris needs glibc (x86_64, e.g. Ubuntu): not supported."
  local release="${IRIS_OS_RELEASE:-/etc/os-release}"
  [ -r "$release" ] || die "Cannot read $release: which Linux is this?"
  local id version like
  id="$(. "$release"; printf '%s' "${ID:-}")"
  version="$(. "$release"; printf '%s' "${VERSION_ID:-}")"
  like="$(. "$release"; printf '%s' "${ID_LIKE:-}")"
  # shellcheck disable=SC2086
  FAMILY="$(distro_family "$id" $like)"
  if [ "${IRIS_TEST_WSL:-}" = 1 ] || { [ -z "${IRIS_TEST_WSL:-}" ] && grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; }; then
    note "WSL detected: fine for the server; no microphone, no desktop session, and systemd only if enabled."
  fi
  if [ "$id" = "ubuntu" ]; then
    case "$version" in
      22.04|24.04|26.04) note "Ubuntu $version, x86_64: ok (tested target)" ;;
      *) [ "$ALLOW_UNTESTED" = 1 ] || die "Ubuntu $version is not supported. Supported: 22.04, 24.04, 26.04 (or add --allow-untested at your own risk)."
         note "Ubuntu $version: untested, going on because of --allow-untested" ;;
    esac
  elif [ "$id" = "nixos" ]; then
    die "NixOS installs software declaratively; this script cannot print a working package command for it. Not supported."
  elif [ "$FAMILY" = "unknown" ]; then
    die "Unknown distribution '${id:-unknown}': only the Debian, Fedora, Arch and openSUSE families are known (Ubuntu is the tested one)."
  else
    [ "$ALLOW_UNTESTED" = 1 ] || die "Only Ubuntu is tested; '${id}' ${version} is in the $FAMILY family and has not been tried. To go on at your own risk: add --allow-untested (package names for it are partly from memory, see docs/linux/DISTRO_SUPPORT.md)."
    note "${id} ${version} ($FAMILY family, x86_64): UNTESTED, going on because of --allow-untested"
  fi
  [ "$(id -u)" -ne 0 ] || die "Do not run this as root: it installs for one user. Run it as your own account."
  [ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME is not set to a folder."
}

# ---- 2. folders ---------------------------------------------------------------------------------------------------
set_paths() {
  DATA="${IRIS_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/iris-local}"
  CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
  APP="$DATA/app"; VENV="$DATA/venv"; TOOLS="$DATA/tools"
  UNIT_DIR="$CONFIG_HOME/systemd/user"
  case "$DATA$CONFIG_HOME" in
    *%*|*$'\n'*) die "Paths with '%' or line breaks are not supported." ;;
  esac
  case "$DATA" in /|"$HOME"|"") die "Refusing to use '$DATA' as the Iris folder." ;; esac
}

# ---- 3. the tools this script needs -------------------------------------------------------------------------------
need_commands() {
  local missing=() pkgs=() c
  for c in curl tar sha256sum; do command -v "$c" >/dev/null 2>&1 || missing+=("$c"); done
  if [ "$INSTALL_OLLAMA" = 1 ] && ! command -v zstd >/dev/null 2>&1; then missing+=(zstd); fi
  [ ${#missing[@]} -eq 0 ] && return 0
  for c in "${missing[@]}"; do
    case "$c" in sha256sum) pkgs+=(coreutils) ;; *) pkgs+=("$c") ;; esac
  done
  printf 'Missing: %s\nThis script never uses sudo. Run this yourself, then start the installer again:\n\n    %s\n\n' \
    "${missing[*]}" "$(pkg_command "${pkgs[@]}")" >&2
  if [ "$DRY" = 1 ]; then note "(dry run: would stop here)"; return 0; fi
  exit 1
}

# Optional tools (clipboard, volume, media keys, ffmpeg, espeak, notify-send): the module prints one command, this never runs it.
suggest_optional() {
  local py="" c cmd
  for c in python3.11 python3 python; do command -v "$c" >/dev/null 2>&1 && { py="$c"; break; }; done
  local mod="$HERE/../../jarvis_core/linux_distro.py"
  [ -n "$py" ] && [ -f "$mod" ] || return 0
  cmd="$("$py" "$mod" --os-release "${IRIS_OS_RELEASE:-/etc/os-release}" missing 2>/dev/null)" || return 0
  [ -n "$cmd" ] || return 0
  say "Optional tools not found (features that need them stay off; Iris works without)"
  note "to add them, run yourself:  $cmd"
  note "names for non-Ubuntu families are partly from memory: see docs/linux/DISTRO_SUPPORT.md"
}

# ---- 4. the source ------------------------------------------------------------------------------------------------
resolve_source() {
  say "Finding the Iris source"
  local src="${SOURCE:-$(cd "$HERE/../.." && pwd)}"
  if [ -f "$src" ]; then
    case "$src" in *.tar.gz|*.tgz) ;; *) die "--source file must be a .tar.gz or .tgz release tarball" ;; esac
    note "release tarball: $src"
    if [ "$DRY" = 1 ]; then SRC_DIR="<extracted $src>"; return 0; fi
    if tar -tzf "$src" | grep -Eq '^/|(^|/)\.\.(/|$)'; then die "The tarball has absolute or parent paths: refusing it."; fi
    TMP="${TMP:-$(mktemp -d)}"; mkdir -p "$TMP/src"
    tar -xzf "$src" -C "$TMP/src"
    SRC_DIR="$(dirname "$(find "$TMP/src" -maxdepth 3 -name voice_call_server.py | head -n 1)")"
    [ -f "$SRC_DIR/voice_call_server.py" ] || die "No voice_call_server.py in the tarball."
  else
    [ -d "$src" ] || die "Source '$src' is not a folder or tarball."
    [ -f "$src/voice_call_server.py" ] || die "'$src' does not look like an Iris source folder (no voice_call_server.py)."
    SRC_DIR="$src"
    note "source folder: $SRC_DIR"
  fi
  [ "$DRY" = 1 ] || [ -f "$SRC_DIR/scripts/linux/iris_server.py" ] || die "This source has no Linux support (scripts/linux/iris_server.py is missing)."
}

# ---- 5. plan and confirmation -------------------------------------------------------------------------------------
show_plan() {
  say "Plan"
  note "install into:   $DATA"
  note "systemd units:  $UNIT_DIR"
  note "server:         http://127.0.0.1:$SERVER_PORT (this PC only)"
  [ "$WITH_CLOUD" = 1 ] && note "extra:          cloud brain (anthropic)"
  [ "$INSTALL_OLLAMA" = 1 ] && note "extra:          Ollama $OLLAMA_VERSION, listener on 127.0.0.1:$OLLAMA_PORT"
  note "not installed:  speech, GPU libraries (a later phase)"
  [ "$DRY" = 1 ] && { note "DRY RUN: nothing will be changed."; return 0; }
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || die "Not a terminal: add --yes to install without a question."
  local answer
  read -r -p "Continue? [y/N] " answer
  case "$answer" in y|Y|yes|YES) ;; *) die "Cancelled. Nothing was changed." ;; esac
}

# ---- 6. Python ----------------------------------------------------------------------------------------------------
download() { # url file
  run curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 --output "$2" "$1"
}

verify_sha256() { # file expected-hash
  local actual
  actual="$(sha256sum "$1" | cut -d' ' -f1)"
  [ "$actual" = "$2" ] || die "SHA-256 mismatch for $(basename "$1"): expected $2, got $actual. Nothing was installed from it."
}

system_python_ok() {
  command -v python3.11 >/dev/null 2>&1 && python3.11 -c 'import venv, ensurepip' >/dev/null 2>&1
}

ensure_uv() {
  UV="$TOOLS/uv/uv"
  [ -x "$UV" ] && "$UV" --version 2>/dev/null | grep -q " $UV_VERSION" && { note "uv $UV_VERSION already installed"; return 0; }
  say "Downloading uv $UV_VERSION (to install a managed Python 3.11)"
  local name="uv-x86_64-unknown-linux-gnu.tar.gz"
  local base="https://github.com/astral-sh/uv/releases/download/$UV_VERSION"
  if [ "$DRY" = 1 ]; then
    note "[dry-run] download $base/$name and $base/$name.sha256"
    note "[dry-run] verify the SHA-256, abort on mismatch, unpack into $TOOLS/uv"
    return 0
  fi
  TMP="${TMP:-$(mktemp -d)}"
  download "$base/$name" "$TMP/$name"
  download "$base/$name.sha256" "$TMP/$name.sha256"
  local expected
  expected="$(awk 'NR==1 {print $1}' "$TMP/$name.sha256")"
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "The published checksum file for uv is not a SHA-256."
  verify_sha256 "$TMP/$name" "$expected"
  note "uv checksum verified"
  mkdir -p "$TOOLS/uv.new" && tar -xzf "$TMP/$name" -C "$TOOLS/uv.new" --strip-components=1
  rm -rf "$TOOLS/uv" && mv "$TOOLS/uv.new" "$TOOLS/uv"
}

note_pythons() { # Iris pins Python 3.11 (pyproject.toml): other system versions are only reported
  local v others=""
  for v in 3.13 3.12 3.10; do command -v "python$v" >/dev/null 2>&1 && others="$others $v"; done
  [ -z "$others" ] || note "found system python$others, but Iris needs exactly 3.11: not used"
}

create_venv() {
  say "Python 3.11 environment"
  note_pythons
  if [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))' 2>/dev/null; then
    note "reusing $VENV"; return 0
  fi
  if [ "$DRY" != 1 ]; then rm -rf "$VENV"; mkdir -p "$DATA" "$TOOLS"; fi
  if system_python_ok; then
    note "using the system python3.11"
    run python3.11 -m venv "$VENV"
  else
    if command -v python3.11 >/dev/null 2>&1; then
      note "python3.11 is installed without venv/ensurepip; using a managed Python 3.11 instead$([ "$FAMILY" = debian ] && echo " (or: sudo apt install python3.11-venv)")"
    else
      note "no python3.11 on this system: installing a managed Python 3.11 with uv (into $TOOLS/python)"
    fi
    ensure_uv
    export UV_PYTHON_INSTALL_DIR="$TOOLS/python" UV_NO_CONFIG=1
    run "${UV:-$TOOLS/uv/uv}" python install 3.11
    run "${UV:-$TOOLS/uv/uv}" venv --python 3.11 --managed-python --seed "$VENV"
  fi
}

install_packages() {
  say "Python packages (from PyPI)"
  local req="${TMP:-/tmp}/iris-requirements.txt"
  if [ "$DRY" = 1 ]; then
    note "[dry-run] read [project].dependencies from pyproject.toml (+ the 'cloud' extra if requested)"
    note "[dry-run] $VENV/bin/python -m pip install -r <those requirements> (Windows-only packages are skipped by their markers)"
    return 0
  fi
  TMP="${TMP:-$(mktemp -d)}"; req="$TMP/requirements.txt"
  "$VENV/bin/python" - "$APP/pyproject.toml" "$WITH_CLOUD" > "$req" <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as f:
    project = tomllib.load(f)["project"]
deps = list(project["dependencies"])
if sys.argv[2] == "1":
    deps += project["optional-dependencies"]["cloud"]
print("\n".join(deps))
PY
  [ -s "$req" ] || die "Could not read the dependencies from pyproject.toml."
  "$VENV/bin/python" -m pip install --disable-pip-version-check --quiet --upgrade pip
  "$VENV/bin/python" -m pip install --disable-pip-version-check -r "$req"
}

# ---- 7. the app source --------------------------------------------------------------------------------------------
copy_app() {
  say "Copying the server to $APP"
  if [ "$DRY" = 1 ]; then
    note "[dry-run] copy $SRC_DIR to $APP (without .git, android, desktop, website, caches)"
    return 0
  fi
  if [ -d "$APP" ] && [ "$(cd "$APP" && pwd -P)" = "$(cd "$SRC_DIR" && pwd -P)" ]; then note "already in place"; return 0; fi
  rm -rf "$APP.new"; mkdir -p "$APP.new"
  (cd "$SRC_DIR" && tar --exclude=./.git --exclude=./.claude --exclude=./android --exclude=./desktop --exclude=./website \
      --exclude=./node_modules --exclude='__pycache__' --exclude='*.apk' --exclude='*.aab' -cf - .) | (cd "$APP.new" && tar -xf -)
  [ -f "$APP.new/voice_call_server.py" ] || die "The copy is incomplete."
  rm -rf "$APP.old"; [ -d "$APP" ] && mv "$APP" "$APP.old"
  mv "$APP.new" "$APP"
  if [ "$UPDATE" = 1 ] && [ -d "$APP.old" ]; then
    rm -rf "$DATA/app.prev"; mv "$APP.old" "$DATA/app.prev"
    note "previous version kept in $DATA/app.prev (undo with: install.sh --rollback)"
  else
    rm -rf "$APP.old"
  fi
}

# ---- update and rollback (never automatic: only when you run this with --update or --rollback) ---------------------
fetch_update() { # --manifest URL: download and verify the archive, set SOURCE
  local py="$VENV/bin/python"; [ -x "$py" ] || py="$(command -v python3 || true)"
  [ -n "$py" ] || die "Python 3 is needed to read the manifest."
  local checker="$HERE/check_update.py"
  say "Fetching the release manifest"
  if [ "$DRY" = 1 ]; then
    note "[dry-run] $checker download --manifest $MANIFEST --dest $DATA/updates (verifies SHA-256, refuses on mismatch)"
    SOURCE="$DATA/updates/<verified archive>"; return 0
  fi
  local output
  output="$("$py" "$checker" download --manifest "$MANIFEST" --dest "$DATA/updates" --force)" || die "Update download refused: see the message above."
  printf '%s\n' "$output" | sed 's/^/   /'
  SOURCE="$(printf '%s\n' "$output" | sed -n 's/^downloaded and verified (SHA-256 ok): //p' | head -n 1)"
  [ -f "$SOURCE" ] || die "The verified archive was not found."
}

do_rollback() {
  say "Rollback"
  [ -d "$DATA/app.prev" ] || die "There is no previous version to go back to ($DATA/app.prev is missing)."
  if [ "$DRY" = 1 ]; then note "[dry-run] stop iris-server, swap $APP and $DATA/app.prev, start iris-server"; return 0; fi
  systemd_usable && systemctl --user stop iris-server.service 2>/dev/null || true
  rm -rf "$DATA/app.swap"; mv "$APP" "$DATA/app.swap"; mv "$DATA/app.prev" "$APP"; mv "$DATA/app.swap" "$DATA/app.prev"
  note "now running the previous version; the newer one is kept in $DATA/app.prev"
  note "Python packages are not rolled back: if the older version fails to start, run install.sh --update --source <its tarball>."
  systemd_usable && systemctl --user start iris-server.service 2>/dev/null || note "start the server by hand (see the install summary)"
}

# ---- 8. Ollama (only when asked for) ------------------------------------------------------------------------------
install_ollama() {
  [ "$INSTALL_OLLAMA" = 1 ] || return 0
  say "Ollama $OLLAMA_VERSION (official release tarball)"
  local name="ollama-linux-amd64.tar.zst"
  local base="https://github.com/ollama/ollama/releases/download/$OLLAMA_VERSION"
  if [ "$DRY" = 1 ]; then
    note "[dry-run] download $base/$name and $base/sha256sum.txt"
    note "[dry-run] verify the SHA-256, abort on mismatch, unpack into $TOOLS/ollama (no root)"
    return 0
  fi
  if [ -x "$TOOLS/ollama/bin/ollama" ] && "$TOOLS/ollama/bin/ollama" --version 2>&1 | grep -q "${OLLAMA_VERSION#v}"; then
    note "Ollama $OLLAMA_VERSION already installed"; return 0
  fi
  TMP="${TMP:-$(mktemp -d)}"; mkdir -p "$TMP/ollama"
  download "$base/$name" "$TMP/ollama/$name"
  download "$base/sha256sum.txt" "$TMP/ollama/sha256sum.txt"
  local expected
  expected="$(awk -v n="$name" '{f=$2; sub(/^\.\//, "", f)} f == n {print $1}' "$TMP/ollama/sha256sum.txt" | head -n 1)"
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "No SHA-256 for $name in the release's sha256sum.txt."
  verify_sha256 "$TMP/ollama/$name" "$expected"
  note "Ollama checksum verified"
  rm -rf "$TOOLS/ollama.new"; mkdir -p "$TOOLS/ollama.new"
  tar --zstd -xf "$TMP/ollama/$name" -C "$TOOLS/ollama.new"
  [ -x "$TOOLS/ollama.new/bin/ollama" ] || die "The Ollama archive has no bin/ollama."
  rm -rf "$TOOLS/ollama" && mv "$TOOLS/ollama.new" "$TOOLS/ollama"
}

# ---- 9. systemd user units ----------------------------------------------------------------------------------------
# The unit text comes from unit_gen.py (one tested function), not from templates here.
write_units() {
  say "systemd user units in $UNIT_DIR"
  local gen="$SRC_DIR/scripts/linux/unit_gen.py"
  [ -f "$gen" ] || gen="$HERE/unit_gen.py"
  local data_env=()
  [ -n "${IRIS_DATA_DIR:-}" ] && data_env=(--data-env)
  run mkdir -p "$UNIT_DIR"
  if [ "$DRY" = 1 ]; then
    note "[dry-run] write $UNIT_DIR/iris-server.service (ExecStart: $VENV/bin/python $APP/scripts/linux/iris_server.py, binds 127.0.0.1:$SERVER_PORT)"
    note "[dry-run]   hardened: NoNewPrivileges, PrivateTmp, ProtectSystem=strict, ReadWritePaths=$DATA"
    [ "$INSTALL_OLLAMA" = 1 ] && note "[dry-run] write $UNIT_DIR/iris-ollama.service (ollama serve on 127.0.0.1:$OLLAMA_PORT)"
    return 0
  fi
  "$VENV/bin/python" "$gen" server --app "$APP" --venv "$VENV" --tools "$TOOLS" --data "$DATA" "${data_env[@]}" > "$UNIT_DIR/iris-server.service"
  if [ "$INSTALL_OLLAMA" = 1 ]; then "$VENV/bin/python" "$gen" ollama --tools "$TOOLS" > "$UNIT_DIR/iris-ollama.service"; fi
}

# Opt-in only (--with-autostart): never switched on by default, never on --update.
setup_autostart() {
  [ "$WITH_AUTOSTART" = 1 ] || return 0
  say "Start with my computer (the desktop app, in the tray)"
  local script="$HERE/autostart.sh"
  if [ "$DRY" = 1 ]; then note "[dry-run] $script enable --exec ${AUTOSTART_EXEC} (writes ${XDG_CONFIG_HOME:-$HOME/.config}/autostart/iris-desktop.desktop)"; return 0; fi
  "$script" enable --exec "$AUTOSTART_EXEC" || note "autostart not set up (install the desktop app first, or pass --autostart-exec PATH)"
}

systemd_usable() {
  [ "$NO_SYSTEMD" = 0 ] || return 1
  command -v systemctl >/dev/null 2>&1 || return 1
  [ -d /run/systemd/system ] || return 1
  systemctl --user show-environment >/dev/null 2>&1
}

enable_units() {
  say "Service"
  local units=(iris-server.service)
  [ "$INSTALL_OLLAMA" = 1 ] && units=(iris-ollama.service iris-server.service)
  if [ "$DRY" = 1 ]; then
    note "[dry-run] if systemd --user is running: systemctl --user daemon-reload; enable ${units[*]}$([ "$NO_START" = 1 ] || echo ' and start')"
    note "[dry-run] otherwise: say so and print the command to start the server by hand"
    return 0
  fi
  if ! systemd_usable; then
    SERVICE_STATE="not enabled (systemd --user is not available here, or --no-systemd)"
    note "$SERVICE_STATE"
    return 0
  fi
  systemctl --user daemon-reload
  if [ "$NO_START" = 1 ]; then
    systemctl --user enable "${units[@]}"
    SERVICE_STATE="enabled, not started (--no-start)"
  else
    systemctl --user enable "${units[@]}"
    systemctl --user restart "${units[@]}"
    SERVICE_STATE="enabled and started"
  fi
}

wait_for_health() {
  [ "$DRY" = 1 ] && { note "[dry-run] wait up to 60 s for http://127.0.0.1:$SERVER_PORT/api/v1/health"; return 0; }
  [ "$SERVICE_STATE" = "enabled and started" ] || return 0
  local i
  for i in $(seq 1 60); do
    if curl --fail --silent --max-time 2 "http://127.0.0.1:$SERVER_PORT/api/v1/health" >/dev/null 2>&1; then
      HEALTH="answering (GET /api/v1/health = 200)"; return 0
    fi
    sleep 1
  done
  HEALTH="NOT answering after 60 s: run  journalctl --user -u iris-server -n 50"
}

record_install() {
  [ "$DRY" = 1 ] && return 0
  printf '{\n  "installer": "scripts/linux/install.sh",\n  "installed": "%s",\n  "with_cloud": %s,\n  "ollama": %s\n}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$([ "$WITH_CLOUD" = 1 ] && echo true || echo false)" \
    "$([ "$INSTALL_OLLAMA" = 1 ] && echo true || echo false)" > "$DATA/install.json"
}

summary() {
  say "Done"
  [ "$DRY" = 1 ] && { note "This was a dry run: nothing was changed."; return 0; }
  note "Service:   $SERVICE_STATE"
  note "Health:    $HEALTH"
  note ""
  note "Next steps (run each one yourself):"
  if [ "$INSTALL_OLLAMA" = 1 ] || [ -f "$UNIT_DIR/iris-ollama.service" ]; then
    note "1. Get an AI model:     $APP/scripts/linux/iris.py model"
  else
    note "1. Get an AI model:     run this installer again with --install-ollama, then  $APP/scripts/linux/iris.py model"
  fi
  note "2. Use Iris here:       $APP/scripts/linux/iris.py open   (http://127.0.0.1:$SERVER_PORT, this PC only)"
  note "3. Pair a phone:        $APP/scripts/linux/iris.py pair   (over your own Tailscale; it says what is missing)"
  note ""
  note "Logs:      journalctl --user -u iris-server -f"
  note "Start without systemd:  $VENV/bin/python $APP/scripts/linux/iris_server.py"
  note "Start at boot, before you log in (optional):  loginctl enable-linger \"$USER\""
  note "Start the desktop app at sign-in (optional): $APP/scripts/linux/autostart.sh enable"
  note "Uninstall: $APP/scripts/linux/uninstall.sh"
  note "No secret store? API keys need GNOME Keyring or another Secret Service; see docs/linux/LINUX_SUPPORT.md."
}

SERVICE_STATE="not applicable"; HEALTH="not checked"
check_platform
set_paths
if [ "$ROLLBACK" = 1 ]; then do_rollback; exit 0; fi
if [ "$UPDATE" = 1 ]; then
  [ -d "$APP" ] || [ "$DRY" = 1 ] || die "Nothing is installed at $APP: run install.sh without --update first."
  if [ -n "$MANIFEST" ] && [ -z "$SOURCE" ]; then fetch_update
  elif [ -z "$SOURCE" ]; then die "--update needs --source FILE.tar.gz or --manifest URL (nothing is fetched by itself)."; fi
elif [ -n "$MANIFEST" ]; then die "--manifest only goes with --update."; fi
need_commands
suggest_optional
resolve_source
show_plan
if [ "$DRY" != 1 ]; then
  mkdir -p "$DATA" "$TOOLS" "$UNIT_DIR"
  if systemd_usable && systemctl --user is-active --quiet iris-server.service 2>/dev/null; then
    say "Stopping the running server for the update"; systemctl --user stop iris-server.service
  fi
fi
create_venv
copy_app
install_packages
install_ollama
write_units
setup_autostart
record_install
enable_units
wait_for_health
summary
