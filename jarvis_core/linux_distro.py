"""Which Linux distribution family this is, and the packages Iris would want there. Pure: it reads text you hand it
(the contents of /etc/os-release, /proc/version), never runs a package manager and never installs anything.

The installer (scripts/linux/install.sh) prints the command from here for you to run yourself. Standard library only
and no package-relative imports, so the file also runs on a bare system python:
    python3 jarvis_core/linux_distro.py [--os-release PATH] [info | command KEY... | missing]

Package names carry a confidence label, see `Pkg.sure`: True means the name is well known and stable for that family;
False means it is written from memory and must be confirmed on a real machine (docs/linux/DISTRO_SUPPORT.md). Nothing in
this file was checked against a package repository."""
import json
import re
import sys

FAMILIES = ("debian", "fedora", "arch", "suse", "unknown")

# ID values (and ID_LIKE tokens) that decide the family. ID wins over ID_LIKE.
_FAMILY_IDS = {
    "debian": ("debian", "ubuntu"),
    "fedora": ("fedora", "rhel", "centos"),
    "arch": ("arch",),
    "suse": ("suse", "opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles"),
}
# Only these exact releases were ever run by the project's owner (WSL Ubuntu); everything else is untested.
TESTED = {"ubuntu": ("22.04", "24.04", "26.04")}
SUPPORTED_ARCH = ("x86_64",)
MIN_PYTHON = "3.11"  # pyproject.toml pins >=3.11,<3.12: other system pythons are detected but not used


class Pkg:
    """One package name for one family. `sure` False = from memory, confirm on a real machine."""
    __slots__ = ("name", "sure", "note")

    def __init__(self, name, sure=True, note=""):
        self.name, self.sure, self.note = name, sure, note

    def __repr__(self):
        return "Pkg(%r, sure=%r)" % (self.name, self.sure)


def _p(name, sure=True, note=""):
    return Pkg(name, sure, note)


# key -> {"what": ..., "command": a binary that proves it is installed (or None), "group": ..., per-family Pkg}
PACKAGES = {
    # needed by install.sh itself: the same names on every family
    "curl": {"what": "download tool", "command": "curl", "group": "core",
             "debian": _p("curl"), "fedora": _p("curl"), "arch": _p("curl"), "suse": _p("curl")},
    "tar": {"what": "archive tool", "command": "tar", "group": "core",
            "debian": _p("tar"), "fedora": _p("tar"), "arch": _p("tar"), "suse": _p("tar")},
    "coreutils": {"what": "sha256sum", "command": "sha256sum", "group": "core",
                  "debian": _p("coreutils"), "fedora": _p("coreutils"), "arch": _p("coreutils"), "suse": _p("coreutils")},
    "zstd": {"what": "unpack the Ollama archive (--install-ollama only)", "command": "zstd", "group": "ollama",
             "debian": _p("zstd"), "fedora": _p("zstd"), "arch": _p("zstd"), "suse": _p("zstd")},
    # Python: only needed when the system has no python3.11 (otherwise the installer downloads a managed one with uv)
    "python_venv": {"what": "venv module for the system Python", "command": None, "group": "python",
                    "debian": _p("python3-venv", note="Ubuntu 22.04 ships 3.10 as default python3; 3.11 is python3.11-venv from the universe/deadsnakes pool"),
                    "fedora": _p("python3", True, "venv and ensurepip are part of the python3 package family"),
                    "arch": _p("python", True, "venv is included"),
                    "suse": _p("python3-base", False, "versioned names such as python311-base are likely; confirm")},
    "python_pip": {"what": "pip", "command": None, "group": "python",
                   "debian": _p("python3-pip"), "fedora": _p("python3-pip"), "arch": _p("python-pip"),
                   "suse": _p("python3-pip", False)},
    # screen and input on X11 (Wayland is not supported yet, docs/linux/WAYLAND_DESIGN.md)
    "libx11": {"what": "X11 client library", "command": None, "group": "x11",
               "debian": _p("libx11-6"), "fedora": _p("libX11"), "arch": _p("libx11"), "suse": _p("libX11-6", False)},
    "libxtst": {"what": "XTEST (synthetic input)", "command": None, "group": "x11",
                "debian": _p("libxtst6"), "fedora": _p("libXtst"), "arch": _p("libxtst"), "suse": _p("libXtst6", False)},
    "libxrandr": {"what": "XRandR (screen geometry)", "command": None, "group": "x11",
                  "debian": _p("libxrandr2"), "fedora": _p("libXrandr"), "arch": _p("libxrandr"), "suse": _p("libXrandr2", False)},
    # clipboard
    "xclip": {"what": "X11 clipboard", "command": "xclip", "group": "clipboard",
              "debian": _p("xclip"), "fedora": _p("xclip"), "arch": _p("xclip"), "suse": _p("xclip")},
    "wl_clipboard": {"what": "Wayland clipboard (wl-copy, wl-paste)", "command": "wl-copy", "group": "clipboard",
                     "debian": _p("wl-clipboard"), "fedora": _p("wl-clipboard"), "arch": _p("wl-clipboard"),
                     "suse": _p("wl-clipboard")},
    # volume: wpctl (PipeWire) is tried first, then pactl (PulseAudio)
    "wpctl": {"what": "volume with PipeWire (wpctl)", "command": "wpctl", "group": "audio",
              "debian": _p("wireplumber"), "fedora": _p("wireplumber"), "arch": _p("wireplumber"),
              "suse": _p("wireplumber", False, "wpctl may live in a separate -tools style package; confirm")},
    "pactl": {"what": "volume with PulseAudio (pactl)", "command": "pactl", "group": "audio",
              "debian": _p("pulseaudio-utils"), "fedora": _p("pulseaudio-utils"),
              "arch": _p("libpulse", True, "pactl ships in libpulse"), "suse": _p("pulseaudio-utils")},
    "playerctl": {"what": "media keys (play, next ...)", "command": "playerctl", "group": "media",
                  "debian": _p("playerctl"), "fedora": _p("playerctl"), "arch": _p("playerctl"),
                  "suse": _p("playerctl", False)},
    "notify_send": {"what": "desktop pop-ups for reminders", "command": "notify-send", "group": "desktop",
                    "debian": _p("libnotify-bin"), "fedora": _p("libnotify"), "arch": _p("libnotify"),
                    "suse": _p("libnotify-tools", False)},
    "xdotool": {"what": "NOT needed: Iris talks to X11 directly", "command": None, "group": "none",
                "debian": None, "fedora": None, "arch": None, "suse": None},
    "at_spi2_core": {"what": "accessibility bus (read UI elements)", "command": None, "group": "a11y",
                     "debian": _p("at-spi2-core"), "fedora": _p("at-spi2-core"), "arch": _p("at-spi2-core"),
                     "suse": _p("at-spi2-core")},
    "gnome_keyring": {"what": "Secret Service, for saved API keys", "command": None, "group": "secrets",
                      "debian": _p("gnome-keyring"), "fedora": _p("gnome-keyring"), "arch": _p("gnome-keyring"),
                      "suse": _p("gnome-keyring")},
    # desktop app runtime (the Tauri build; development headers are listed in DESKTOP_UBUNTU.md)
    "webkit2gtk": {"what": "WebKitGTK 4.1 (desktop app window)", "command": None, "group": "desktop",
                   "debian": _p("libwebkit2gtk-4.1-0", True, "needs Ubuntu 22.04 or newer, Debian 12 or newer"),
                   "fedora": _p("webkit2gtk4.1"), "arch": _p("webkit2gtk-4.1"),
                   "suse": _p("libwebkit2gtk-4_1-0", False)},
    "appindicator": {"what": "tray icon", "command": None, "group": "desktop",
                     "debian": _p("libayatana-appindicator3-1"), "fedora": _p("libayatana-appindicator-gtk3", False),
                     "arch": _p("libayatana-appindicator"), "suse": _p("libayatana-appindicator3-1", False)},
    "ffmpeg": {"what": "audio and video conversion", "command": "ffmpeg", "group": "media",
               "debian": _p("ffmpeg"),
               "fedora": _p("ffmpeg-free", True, "the full ffmpeg (more codecs) is in RPM Fusion, a third-party repo"),
               "arch": _p("ffmpeg"),
               "suse": _p("ffmpeg", False, "codec-limited in the main repo; the full build is from Packman; versioned names like ffmpeg-7 are likely")},
    "espeak": {"what": "offline speech fallback", "command": "espeak-ng", "group": "speech",
               "debian": _p("espeak-ng"), "fedora": _p("espeak-ng"), "arch": _p("espeak-ng"), "suse": _p("espeak-ng")},
    "portaudio": {"what": "microphone and speaker library", "command": None, "group": "speech",
                  "debian": _p("libportaudio2"), "fedora": _p("portaudio"), "arch": _p("portaudio"),
                  "suse": _p("libportaudio2", False)},
}

# argv prefix for the install command each family uses. Printed for a person to run (with their own sudo); never run here.
INSTALL_PREFIX = {
    "debian": ["sudo", "apt", "install"],
    "fedora": ["sudo", "dnf", "install"],
    "arch": ["sudo", "pacman", "-S", "--needed"],
    "suse": ["sudo", "zypper", "install"],
}


def parse_os_release(text):
    """KEY=value lines of an os-release file -> dict. Handles quotes and comments; never raises on odd input."""
    data = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        data[key] = value
    return data


def family_of(distro_id, id_like=()):
    """debian | fedora | arch | suse | unknown. ID is checked first, then each ID_LIKE token in order."""
    for token in [(distro_id or "").lower()] + [t.lower() for t in id_like]:
        for family, ids in _FAMILY_IDS.items():
            if token in ids:
                return family
    return "unknown"


def is_wsl(proc_version="", env=None):
    env = env or {}
    return bool(env.get("WSL_DISTRO_NAME") or env.get("WSL_INTEROP")
                or re.search(r"microsoft|wsl", proc_version or "", re.I))


def detect_libc(ldd_output="", musl_loader_present=False, distro_id=""):
    """glibc | musl | unknown. Alpine is musl by definition."""
    if musl_loader_present or (distro_id or "").lower() == "alpine" or "musl" in (ldd_output or "").lower():
        return "musl"
    if re.search(r"glibc|gnu libc|gnu c library", ldd_output or "", re.I):
        return "glibc"
    return "unknown"


def detect(os_release_text, proc_version="", env=None, machine="x86_64", libc="glibc"):
    """Everything the installer needs to know about this machine, from text. Returns a dict (JSON-friendly):
    id, id_like, version_id, variant_id, name, family, wsl, libc, machine, status, ok, messages.
    status: tested (a release the owner ran) | untested (known family, never run) | refused (unsupported libc/arch/unknown)."""
    osr = parse_os_release(os_release_text)
    distro_id = osr.get("ID", "").lower()
    like = osr.get("ID_LIKE", "").split()
    version = osr.get("VERSION_ID", "")
    family = family_of(distro_id, like)
    wsl = is_wsl(proc_version, env)
    messages = []
    status = "untested"
    if libc == "musl":
        status = "refused"
        messages.append("This system uses musl libc (Alpine and similar). Iris needs glibc: its Python packages and the "
                        "Ollama release are built for glibc. Not supported.")
    if machine not in SUPPORTED_ARCH:
        status = "refused"
        messages.append("Only x86_64 (amd64) is supported (found %s). aarch64/arm64 is not supported yet: the "
                        "uv and Ollama downloads and several Python wheels are chosen for x86_64." % (machine or "unknown"))
    if status != "refused":
        if distro_id in TESTED and version in TESTED[distro_id]:
            status = "tested"
        elif family == "unknown":
            status = "refused"
            if distro_id == "nixos":
                messages.append("NixOS installs software declaratively; this script would write into a folder outside "
                                "the Nix store and cannot print a working package command. Not supported.")
            else:
                messages.append("Unknown distribution '%s'. No package command can be printed for it." % (distro_id or "?"))
        else:
            messages.append("%s %s is in the %s family, which has not been tested. Package names are from memory." %
                            (osr.get("NAME", distro_id) or "This distribution", version, family))
    if wsl:
        messages.append("WSL: usable for the server (no microphone, no desktop session, no systemd unless enabled).")
    return {"id": distro_id, "id_like": like, "version_id": version, "variant_id": osr.get("VARIANT_ID", ""),
            "name": osr.get("PRETTY_NAME") or osr.get("NAME") or distro_id, "family": family, "wsl": wsl,
            "libc": libc, "machine": machine, "status": status, "ok": status != "refused", "messages": messages}


def packages_for(family, keys):
    """[(key, Pkg)] for the keys that have a package on this family (unknown keys and 'not needed' entries dropped)."""
    out = []
    for key in keys:
        entry = PACKAGES.get(key)
        pkg = entry.get(family) if entry else None
        if pkg:
            out.append((key, pkg))
    return out


def install_command(family, keys):
    """The shell line to print for a person to run, or "" when the family has no known command or nothing is needed.
    Names are de-duplicated and shell-safe (they are fixed table entries, never user input)."""
    prefix = INSTALL_PREFIX.get(family)
    names = []
    for _key, pkg in packages_for(family, keys):
        if pkg.name not in names:
            names.append(pkg.name)
    if not prefix or not names:
        return ""
    return " ".join(prefix + names)


def unsure_names(family, keys):
    """Names in this command that are from memory and need confirming."""
    return [pkg.name for _k, pkg in packages_for(family, keys) if not pkg.sure]


# Optional features: (command that proves it, [package keys to suggest if none of the commands is found])
_OPTIONAL = (
    (("xclip", "wl-copy"), ("xclip", "wl_clipboard")),
    (("wpctl", "pactl"), ("wpctl",)),
    (("playerctl",), ("playerctl",)),
    (("ffmpeg",), ("ffmpeg",)),
    (("espeak-ng",), ("espeak",)),
    (("notify-send",), ("notify_send",)),
)


def missing_optional(which):
    """Package keys for optional features none of whose commands `which` (a callable like shutil.which) finds."""
    keys = []
    for commands, suggest in _OPTIONAL:
        if not any(which(c) for c in commands):
            keys.extend(suggest)
    return keys


def python_status(found):
    """`found` = {"3.10": "/usr/bin/python3.10", ...} of system pythons that exist. Iris pins 3.11 (pyproject.toml), so
    only 3.11 is used; any other version is reported and a managed 3.11 is fetched by uv instead."""
    usable = found.get(MIN_PYTHON)
    others = sorted(v for v in found if v != MIN_PYTHON)
    if usable:
        return {"use": usable, "message": "system python%s" % MIN_PYTHON}
    if others:
        return {"use": "", "message": "found python %s but Iris needs exactly %s (pyproject.toml); a managed %s will be "
                                      "installed with uv" % (", ".join(others), MIN_PYTHON, MIN_PYTHON)}
    return {"use": "", "message": "no system Python 3.10+; a managed %s will be installed with uv" % MIN_PYTHON}


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def main(argv):
    import os
    import platform
    args = list(argv)
    path = "/etc/os-release"
    if "--os-release" in args:
        i = args.index("--os-release")
        path = args[i + 1]
        del args[i:i + 2]
    cmd = args[0] if args else "info"
    info = detect(_read(path), _read("/proc/version"), os.environ, platform.machine())
    if cmd == "info":
        print(json.dumps(info, indent=2))
        return 0 if info["ok"] else 1
    if cmd == "command":
        line = install_command(info["family"], args[1:])
        print(line)
        unsure = unsure_names(info["family"], args[1:])
        if unsure:
            print("# from memory, confirm: " + ", ".join(unsure), file=sys.stderr)
        return 0
    if cmd == "missing":  # optional features this machine lacks: prints the command, never runs it
        import shutil
        keys = missing_optional(shutil.which)
        print(install_command(info["family"], keys))
        unsure = unsure_names(info["family"], keys)
        if unsure:
            print("# from memory, confirm: " + ", ".join(unsure), file=sys.stderr)
        return 0
    print("usage: linux_distro.py [--os-release PATH] [info | command KEY... | missing]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
