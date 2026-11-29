"""The Android release signing key (launch milestone D4). The key file lives outside the repository, the password only in
Windows Credential Manager (local-jarvis/android-signing); neither is ever printed by these commands.

    python scripts/android_signing.py create      # once: a new key in Documents\\Jarvis signing (refuses to overwrite)
    python scripts/android_signing.py env         # for build-release.ps1: writes the Gradle signing settings to a
                                                  # file named by JARVIS_SIGNING_ENV_FILE (deleted after the build)
    python scripts/android_signing.py check       # is the key and its password there?

Losing the key file or its password means existing users can never get updates: back both up (see
scripts/show-signing-password.ps1 for the password).
"""
import os
import secrets
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis_core import secret_store  # noqa: E402

SECRET = "android-signing"
ALIAS = "jarvis"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def documents():
    import ctypes
    from ctypes import wintypes

    buffer = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer)  # CSIDL_PERSONAL: the real Documents folder
    return Path(buffer.value)


KEYSTORE = documents() / "Jarvis signing" / "jarvis-release.jks"


def keytool():
    java_home = os.environ.get("JAVA_HOME") or str(Path.home() / "sdk" / "jdk-17.0.21+9")
    return str(Path(java_home) / "bin" / "keytool.exe")


def create():
    if KEYSTORE.exists():
        raise SystemExit(f"A signing key already exists at {KEYSTORE}; it is never replaced.")
    if secret_store.get_secret(SECRET):
        raise SystemExit("A signing password is already stored; delete it on purpose first if the key is really gone.")
    password = secrets.token_urlsafe(24)
    KEYSTORE.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "JARVIS_SIGNING_PASSWORD": password}
    subprocess.run([keytool(), "-genkeypair", "-keystore", str(KEYSTORE), "-storetype", "PKCS12", "-alias", ALIAS,
                    "-keyalg", "RSA", "-keysize", "4096", "-validity", "10000",
                    "-dname", "CN=Jarvis, O=Jarvis open-source project",
                    "-storepass:env", "JARVIS_SIGNING_PASSWORD"],
                   env=env, check=True, capture_output=True, creationflags=NO_WINDOW)
    secret_store.set_secret(SECRET, password)
    print(f"Created {KEYSTORE} (alias {ALIAS}); its password is in Windows Credential Manager. Back up both now.")


def check():
    ok = KEYSTORE.is_file() and bool(secret_store.get_secret(SECRET))
    print(f"key file: {KEYSTORE.is_file()} | password stored: {bool(secret_store.get_secret(SECRET))}")
    return 0 if ok else 1


def write_env():
    target = os.environ.get("JARVIS_SIGNING_ENV_FILE")
    password = secret_store.get_secret(SECRET)
    if not target or not KEYSTORE.is_file() or not password:
        raise SystemExit("No signing key (run: python scripts/android_signing.py create) or no JARVIS_SIGNING_ENV_FILE.")
    Path(target).write_text(f"{KEYSTORE}\n{ALIAS}\n{password}\n", encoding="utf-8")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "create":
        create()
    elif action == "check":
        sys.exit(check())
    elif action == "env":
        write_env()
    else:
        raise SystemExit(__doc__)
