"""Automatic renewal of the Let's Encrypt certificate used by the private-VPN listener (jarvis_core/connect_vpn.py).

    python -m jarvis_core.cert_renew status | renew [--force] | store-token

Runs outside the server (a weekly per-user scheduled task, or by hand), so it only touches files and one child process:
- lego v5 (`lego.exe run ... --renew-days 30`; v5 has no `renew` command, `run` gets or renews) solves the DNS-01 challenge
  through DuckDNS, which only ever writes the TXT record _acme-challenge.<name>. The name's own address record, which
  points at the private tunnel address, is never touched, and nothing here calls remote_alt.duckdns_update.
- the DuckDNS token is the SAME secret remote_alt uses (remote_alt.SECRET in Credential Manager). It is handed to lego
  only in the child process environment (DUCKDNS_TOKEN): never in argv, a file, the audit trail, the output or a message.
  lego's own output is thrown away; every message here is a fixed sentence.
- the new certificate is picked up by the running listener by itself: connect_vpn.apply compares the certificate files'
  size and modification time on every pass (every 15 seconds) and restarts the listener when they change. So this module
  never needs to reach into the server process.
- a failed or broken renewal puts the old certificate files back.
"""
import datetime
import getpass
import json
import os
import subprocess
import sys
import time

from . import remote_alt, state

TASK_NAME = "Iris-CertRenew"
RENEW_DAYS = 30
LEGO_TIMEOUT = 900
LEGO_EMAIL = "noemail@example.com"
LOCK_STALE_SECONDS = 1200

# Fixed sentences: nothing from lego, the network or an exception goes into a message.
MESSAGES = {
    "not_due": "The certificate has more than {days} days left, so nothing was renewed.",
    "renewed": "The certificate was renewed. The private-VPN listener picks it up by itself within about 15 seconds.",
    "unchanged": "The certificate authority did not issue a newer certificate; the current one stays.",
    "no_domain": "No certificate name is set (connect_vpn_domain).",
    "no_cert": "There is no certificate yet. Issue the first one by hand; automatic renewal only renews.",
    "bad_layout": "The certificate folder is not a lego 'certificates' folder, so it cannot be renewed automatically.",
    "no_token": "Token not stored. Save your DuckDNS name and token in My devices, Other ways to connect, WireGuard + DuckDNS.",
    "bad_token": "The stored DuckDNS token looks wrong. Save it again in My devices, Other ways to connect, WireGuard + DuckDNS.",
    "no_lego": "The certificate tool was not found. Get lego version 5 for Windows (project go-acme/lego on GitHub) and put lego.exe in the folder tools inside the data folder.",
    "busy": "Another renewal is already running.",
    "failed": "The renewal failed and the old certificate was kept. Check the internet connection and the DuckDNS token, then try again.",
    "bad_new_cert": "The renewed certificate did not pass the checks, so the old one was put back.",
    "unexpected": "The renewal stopped unexpectedly. The old certificate was kept.",
}
OK_CODES = ("not_due", "renewed", "unchanged")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _store():
    return remote_alt._store()


def _dir():
    return state.ROOT / "cert_renew"


def lego_command():
    return [str(state.ROOT / "tools" / "lego.exe")]


def say(code):
    return MESSAGES[code].format(days=RENEW_DAYS)


def _expiry(crt_path):
    """(expires datetime, problem sentence) from the public certificate only."""
    from . import connect_vpn

    problem, _ = connect_vpn.check_cert({"domain": crt_path.stem, "cert_dir": crt_path.parent})
    try:
        from cryptography import x509

        cert = x509.load_pem_x509_certificate(crt_path.read_bytes())
        ends = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    except Exception:  # noqa: BLE001
        return None, "The certificate couldn't be read."
    return ends, problem


def last_result():
    try:
        data = json.loads((_dir() / "last.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _remember(code, days_left):
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "code": code, "ok": code in OK_CODES, "message": say(code),
             "days_left": days_left}
    folder = _dir()
    folder.mkdir(parents=True, exist_ok=True)
    state.atomic_write(folder / "last.json", json.dumps(entry, indent=1))
    state.audit("cert_renew", code, {"days_left": days_left})
    return entry


def status():
    """What the Connect panel and the CLI show: no secrets, only whether a token is stored."""
    from . import connect_vpn

    config = connect_vpn.settings()
    domain = config["domain"]
    out = {"domain": domain, "present": False, "expires": "", "days_left": None, "due": False, "problem": "",
           "renew_days": RENEW_DAYS, "token_stored": bool(_store().has_secret(remote_alt.SECRET)),
           "lego_found": os.path.isfile(lego_command()[0]), "last": last_result()}
    if not domain:
        out["problem"] = say("no_domain")
        return out
    crt, _key = connect_vpn.cert_paths(config)
    if not crt.is_file():
        out["problem"] = say("no_cert")
        return out
    ends, problem = _expiry(crt)
    out["present"] = ends is not None
    if ends is not None:
        out["expires"] = ends.date().isoformat()
        out["days_left"] = (ends - _now()).days
        out["due"] = out["days_left"] <= RENEW_DAYS
    out["problem"] = problem
    return out


def _snapshot(paths):
    return {path: path.read_bytes() for path in paths if path.is_file()}


def _restore(snapshot):
    for path, data in snapshot.items():
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)


def _lock():
    folder = _dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "renew.lock"
    try:
        if time.time() - path.stat().st_mtime > LOCK_STALE_SECONDS:
            path.unlink()
    except OSError:
        pass
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError:
        return None
    return path


def _run_lego(argv, env):
    """Run lego with the token only in `env`. Returns True on exit code 0; its output is discarded unread."""
    try:
        done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=LEGO_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def renew(force=False):
    """Renew when 30 days or fewer are left (or `force`). Returns {"ok", "code", "message", "days_left", "restart"}."""
    try:
        return _renew(force)
    except Exception:  # noqa: BLE001 - the text of an exception could hold anything: only a fixed sentence goes out
        return _result("unexpected", None)


def _result(code, days_left, remember=True):
    if remember:
        _remember(code, days_left)
    return {"ok": code in OK_CODES, "code": code, "message": say(code), "days_left": days_left,
            "restart": "listener restarts itself when the certificate file changes" if code == "renewed" else ""}


def _renew(force):
    from . import connect_vpn

    config = connect_vpn.settings()
    if not config["domain"]:
        return _result("no_domain", None)
    crt, key = connect_vpn.cert_paths(config)
    if not crt.is_file() or not key.is_file():
        return _result("no_cert", None)
    ends, _problem = _expiry(crt)
    days_left = None if ends is None else (ends - _now()).days
    if not force and days_left is not None and days_left > RENEW_DAYS:
        return _result("not_due", days_left)
    if config["cert_dir"].name != "certificates":
        return _result("bad_layout", days_left)
    exe = lego_command()
    if not os.path.isfile(exe[-1]):
        return _result("no_lego", days_left)
    token = _store().get_secret(remote_alt.SECRET)
    if not token:
        return _result("no_token", days_left)
    if not remote_alt.TOKEN_RE.match(token.strip()):
        return _result("bad_token", days_left)
    lock = _lock()
    if lock is None:
        return _result("busy", days_left, remember=False)
    snapshot = _snapshot((crt, key))
    try:
        argv = exe + ["run", "--accept-tos", "--email", LEGO_EMAIL, "--server", "letsencrypt",
                      "--path", str(config["cert_dir"].parent), "--dns", "duckdns", "--domains", config["domain"],
                      "--renew-days", str(RENEW_DAYS), "--no-random-sleep"]
        if force:
            argv.append("--renew-force")
        env = {**os.environ, "DUCKDNS_TOKEN": token.strip()}
        ok = _run_lego(argv, env)
        del token, env
        if not ok:
            _restore(snapshot)
            return _result("failed", days_left)
        new_ends, problem = _expiry(crt)
        if problem or new_ends is None or not key.is_file():
            _restore(snapshot)
            return _result("bad_new_cert", days_left)
        new_days = (new_ends - _now()).days
        changed = snapshot.get(crt) != crt.read_bytes()
        return _result("renewed" if changed else "unchanged", new_days)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def store_token(ask=None):
    """Ask for the DuckDNS token with a hidden prompt, check its shape and keep it in Credential Manager only (the
    same secret the DuckDNS updater uses). Returns a fixed sentence; the token is never echoed."""
    try:
        token = remote_alt.clean_token((ask or getpass.getpass)("DuckDNS token (hidden): "))
    except remote_alt.AltError as error:
        return {"ok": False, "message": str(error)}
    except (EOFError, KeyboardInterrupt):
        return {"ok": False, "message": "Nothing was stored."}
    _store().set_secret(remote_alt.SECRET, token)
    del token
    state.audit("cert_renew", "token_stored", {})
    return {"ok": True, "message": "The DuckDNS token is stored in Windows Credential Manager (shared with the DuckDNS updater)."}


def describe(info):
    lines = [f"Certificate: {info['domain'] or '(none)'}"]
    if info["days_left"] is not None:
        lines.append(f"Days left: {info['days_left']} (expires {info['expires']}; renews when {RENEW_DAYS} or fewer are left)")
    if info["problem"]:
        lines.append(info["problem"])
    lines.append("DuckDNS token: " + ("stored" if info["token_stored"] else "Token not stored"))
    lines.append("lego: " + ("found" if info["lego_found"] else "not found"))
    last = info["last"]
    lines.append("Last renewal check: " + (f"{last['at']} - {last['message']}" if last else "never"))
    return "\n".join(lines)


def _say(text):
    if sys.stdout is not None:  # windowless (pythonw) runs have no console
        print(text)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else ""
    try:
        if command == "status":
            _say(describe(status()))
            return 0
        if command == "renew":
            result = renew(force="--force" in args[1:])
            _say(result["message"])
            return 0 if result["ok"] else 1
        if command == "store-token":
            result = store_token()
            _say(result["message"])
            return 0 if result["ok"] else 1
    except Exception:  # noqa: BLE001 - no exception text: it could hold a secret
        _say("Something unexpected went wrong.")
        return 1
    _say("Usage: python -m jarvis_core.cert_renew status | renew [--force] | store-token")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
