"""Other ways to connect: the guided WireGuard + DuckDNS setup (next to the Tailscale phone access in remote_access.py).

Guided, not automatic: Iris makes the keys and the two config files, keeps the DuckDNS name pointing at this home's public
address, and tells the user exactly what to do on the router and in the WireGuard apps. It never opens a router port
(no UPnP), never installs or starts a Windows service, and never turns the tunnel on by itself.

Two DuckDNS names are in play and must not be mixed up:
- the ENDPOINT name (this module): resolves to the home's PUBLIC address; the phone's WireGuard app dials it;
- the APP name (connect_vpn.settings()["domain"], optional, advanced): resolves to this PC's TUNNEL address and carries
  the certificate of the private-VPN listener the Iris app uses once the tunnel is up. A different name.

Secrets:
- the DuckDNS token lives only in Windows Credential Manager (jarvis_core/secret_store.py); it is never written to a
  file, the audit log, an API answer or a message. DuckDNS takes it in the request URL, so no error text from the
  HTTP call is ever kept: failures become fixed sentences.
- the PC's WireGuard private key and the shared key live in the server config under %LOCALAPPDATA%\\OpenJarvisLocal
  (user-only ACL). The phone's private key is made here, returned once to the screen (QR + text) and never stored.
"""
import asyncio
import base64
import csv
import ipaddress
import json
import os
import re
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from . import state
from .branding import ASSISTANT_NAME

SECRET = "duckdns_token"
TUNNEL = "iris-phone"                      # the tunnel name = the config file name = the Windows service suffix
DEFAULT_PORT = 51820
UPDATE_SECONDS = 300
NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9-]{16,64}$")
DUCKDNS_NS = "ns1.duckdns.org"
PUBLIC_RESOLVERS = ("1.1.1.1", "8.8.8.8")
ECHO_RESOLVER, ECHO_NAME = "208.67.222.222", "myip.opendns.com"  # a plain DNS question that answers "your address is ..."
CGNAT = ipaddress.ip_network("100.64.0.0/10")
PRIVATE_BLOCKS = tuple(ipaddress.ip_network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))

# Fixed sentences: nothing from the network or from an exception goes into a message that can reach a log or a screen.
UPDATE_ERRORS = {
    "unreachable": "DuckDNS couldn't be reached from this PC. Check the internet connection; Iris tries again in 5 minutes.",
    "refused": "DuckDNS refused the update. The name or the token is wrong: copy both again from the DuckDNS page.",
    "no_name": "Set the DuckDNS name and token first.",
    "protected": "That name is the private-VPN listener's certificate name; its record points at the tunnel and is never changed.",
}


class AltError(ValueError):
    """A problem the user can fix; the message is a fixed sentence."""


# ------------------------------------------------------------------------------------------------ small pieces
def _dir():
    return state.ROOT / "remote_alt"


def _store():
    from . import secret_store

    return secret_store


def _run(command, **kwargs):
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kwargs)


def load_config():
    try:
        data = json.loads((_dir() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def save_config(change):
    config = {**load_config(), **change}
    folder = _dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")  # no secrets are ever in it
    return config


def clean_name(value):
    """A DuckDNS subdomain: the part before .duckdns.org. Lower case letters, digits and dashes only."""
    name = str(value or "").strip().lower()
    if name.endswith(".duckdns.org"):
        name = name[:-len(".duckdns.org")]
    if not NAME_RE.match(name):
        raise AltError("The name can only have letters, digits and dashes (for example my-home). Type just the part "
                       "before .duckdns.org.")
    return name


def clean_token(value):
    token = str(value or "").strip().lstrip("﻿").strip()
    if not TOKEN_RE.match(token):
        raise AltError("That doesn't look like a DuckDNS token (it is a long code of letters, digits and dashes).")
    return token


def clean_port(value):
    try:
        port = DEFAULT_PORT if value in (None, "") else int(value)
    except (TypeError, ValueError):
        raise AltError("The port must be a number.") from None
    if not 1024 <= port <= 65535:
        raise AltError("Choose a UDP port from 1024 to 65535.")
    return port


def lan_ip():
    """This PC's address on the home network (the route the PC would use to reach the internet; nothing is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("203.0.113.1", 9))
            return probe.getsockname()[0]
    except OSError:
        return ""


def tunnel_addresses():
    """(PC address, phone address) of the tunnel: the same ones the private-VPN listener (connect_vpn) expects."""
    from . import connect_vpn

    wanted = connect_vpn.settings()
    return wanted["bind"], (wanted["peers"] or list(connect_vpn.DEFAULT_PEERS))[0]


def endpoint_name():
    name = load_config().get("subdomain", "")
    return f"{name}.duckdns.org" if name else ""


# ------------------------------------------------------------------------------------------------ keys and files
def make_keypair():
    """(private, public) WireGuard keys, base64, from the operating system's random source (X25519)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    private = X25519PrivateKey.generate()
    raw = private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode(), base64.b64encode(public).decode()


def make_shared_key():
    return base64.b64encode(os.urandom(32)).decode()


def _owner_sid():
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    row = _run([str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"]).stdout
    sid = next(csv.reader([row.strip()]))[-1]
    if not re.fullmatch(r"S-1-(?:\d+-)*\d+", sid):
        raise RuntimeError("Cannot identify the Windows user.")
    return sid


def _lock_down(path):
    """User-only access (no inheritance) for a file or folder, as the LiveKit keys have."""
    icacls = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "icacls.exe")
    grant = f"*{_owner_sid()}:" + ("(OI)(CI)F" if Path(path).is_dir() else "F")
    result = _run([icacls, str(path), "/inheritance:r", "/grant:r", grant])
    if result.returncode:  # never write a private key into a place that could not be locked down
        raise AltError("Windows wouldn't restrict access to the key folder, so no key was written.")


def _private_write(path, text):
    """Write `text` so it was never readable by another user: a temp file locked down first, then moved in place."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".alt-")
    try:
        os.close(fd)
        _lock_down(temporary)
        Path(temporary).write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def server_conf_path():
    return _dir() / f"{TUNNEL}.conf"


def server_config(server_private, phone_public, shared, port, pc_address, phone_address):
    network = ipaddress.ip_network(f"{pc_address}/24", strict=False)
    return (f"[Interface]\nPrivateKey = {server_private}\nAddress = {pc_address}/{network.prefixlen}\nListenPort = {port}\n\n"
            f"[Peer]\nPublicKey = {phone_public}\nPresharedKey = {shared}\nAllowedIPs = {phone_address}/32\n")


def phone_config(phone_private, server_public, shared, endpoint, port, pc_address, phone_address):
    # Only this PC's tunnel address goes through the tunnel: the phone's other traffic is untouched.
    return (f"[Interface]\nPrivateKey = {phone_private}\nAddress = {phone_address}/32\n\n"
            f"[Peer]\nPublicKey = {server_public}\nPresharedKey = {shared}\nEndpoint = {endpoint}:{port}\n"
            f"AllowedIPs = {pc_address}/32\nPersistentKeepalive = 25\n")


def generate(port=None):
    """Make a new key pair for the PC and the phone, write the PC's config (private, user-only) and return the phone's
    config ONCE ({"phone_config", "server_conf_path", ...}). Calling it again replaces both ends (the old phone config
    stops working). Refuses when the setup can't work yet; changes no Windows service."""
    config = load_config()
    name = config.get("subdomain", "")
    if not name:
        raise AltError("Set your DuckDNS name first: the phone's config needs it to find your home.")
    port = clean_port(port if port is not None else config.get("port"))
    from . import connect_vpn

    if f"{name}.duckdns.org" == connect_vpn.settings()["domain"]:
        raise AltError("That DuckDNS name is already the certificate name of the private-VPN listener (it points at the "
                       "tunnel address). Use a second, different DuckDNS name for the home's public address.")
    pc_address, phone_address = tunnel_addresses()
    if not server_conf_path().exists() and connect_vpn.address_up(pc_address):
        raise AltError(f"A WireGuard tunnel with the address {pc_address} is already running on this PC (your own "
                       "WireGuard setup). Turn it off, or keep using it: a second tunnel would clash with it.")
    server_private, server_public = make_keypair()
    phone_private, phone_public = make_keypair()
    shared = make_shared_key()
    _lock_down_folder()
    _private_write(server_conf_path(), server_config(server_private, phone_public, shared, port, pc_address, phone_address))
    save_config({"port": port, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "server_public": server_public})
    state.audit("remote_alt", "keys_generated", {})
    text = phone_config(phone_private, server_public, shared, f"{name}.duckdns.org", port, pc_address, phone_address)
    return {"ok": True, "phone_config": text, "server_conf_path": str(server_conf_path()), "tunnel": TUNNEL, "port": port,
            "note": "This phone config is shown only now. Scan it or import it in the WireGuard app, then close this."}


def _lock_down_folder():
    folder = _dir()
    folder.mkdir(parents=True, exist_ok=True)
    _lock_down(folder)


# ------------------------------------------------------------------------------------------------ DuckDNS
def _http_get(url):
    """The body of an https GET (small). Injectable in tests: the URL carries the token, so it is never logged."""
    request = urllib.request.Request(url, headers={"User-Agent": f"{ASSISTANT_NAME}-ddns"})
    with urllib.request.urlopen(request, timeout=10) as reply:  # noqa: S310 - https, a fixed host
        return reply.read(512).decode("utf-8", "replace")


def duckdns_update(name, token, ip=""):
    """Point `name`.duckdns.org at `ip` (or at the address the request comes from when `ip` is empty).
    Returns {"ok", "ip", "changed"} or {"ok": False, "error": code}; the code is a key of UPDATE_ERRORS.
    Never for the certificate name (connect_vpn_domain): that record points at the private tunnel address, whatever
    the caller or an old saved config says."""
    from . import connect_vpn

    if f"{str(name).strip().lower()}.duckdns.org" == connect_vpn.settings()["domain"]:
        return {"ok": False, "error": "protected"}
    url = f"https://www.duckdns.org/update?domains={name}&token={token}&verbose=true" + (f"&ip={ip}" if ip else "")
    try:
        lines = _http_get(url).split()
    except Exception:  # noqa: BLE001 - the text of any of these can contain the URL (and so the token): dropped
        return {"ok": False, "error": "unreachable"}
    if not lines or lines[0] != "OK":
        return {"ok": False, "error": "refused"}
    seen = lines[1] if len(lines) > 1 and _is_ipv4(lines[1]) else ip
    return {"ok": True, "ip": seen, "changed": "UPDATED" in lines}


def _is_ipv4(value):
    try:
        return isinstance(ipaddress.ip_address(value), ipaddress.IPv4Address)
    except ValueError:
        return False


def update_now():
    """One DuckDNS update with the stored token: the public address is detected first, and DuckDNS is told it."""
    name = load_config().get("subdomain", "")
    token = _store().get_secret(SECRET)
    if not name or not token:
        result = {"ok": False, "error": "no_name"}
    else:
        try:
            ip = detect_public_ip()
        except DnsError:
            ip = ""  # DuckDNS then uses the address the request comes from
        result = duckdns_update(name, token, ip)
    del token
    save_config({"last_update": {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "ok": result["ok"],
                                 "error": result.get("error", ""), "ip": result.get("ip", "")}})
    state.audit("remote_alt", "dns_updated" if result["ok"] else "dns_update_failed", {"error": result.get("error", "")})
    return {**result, "message": "" if result["ok"] else UPDATE_ERRORS[result["error"]]}


def updater_wanted():
    return bool(load_config().get("updater") and load_config().get("subdomain") and _store().has_secret(SECRET))


async def supervise(interval=UPDATE_SECONDS, sleep=asyncio.sleep):
    """The background updater: every 5 minutes, while the server runs and the updater is on, update the record.
    Started next to the other listeners in voice_call_server; a failure here never stops the server."""
    while True:
        try:
            if await asyncio.to_thread(updater_wanted):
                await asyncio.to_thread(update_now)
        except Exception:  # noqa: BLE001 - one bad round never ends the loop (no error text: it could hold the token URL)
            pass
        await sleep(interval)


def set_duckdns(name=None, token=None, updater=None):
    """Save the name (a file) and the token (Credential Manager only). Returns what changed, never the token."""
    change = {}
    if name is not None:
        change["subdomain"] = clean_name(name)
        from . import connect_vpn

        if f"{change['subdomain']}.duckdns.org" == connect_vpn.settings()["domain"]:
            raise AltError("That name is the private-VPN listener's certificate name. Use a different DuckDNS name here.")
    if token is not None:
        _store().set_secret(SECRET, clean_token(token))
        state.audit("remote_alt", "token_stored", {})
    if updater is not None:
        if not isinstance(updater, bool):
            raise AltError("Send updater as true or false.")
        change["updater"] = updater
    if change:
        save_config(change)
    return {"subdomain": load_config().get("subdomain", ""), "token_stored": _store().has_secret(SECRET),
            "updater": bool(load_config().get("updater"))}


def forget_duckdns():
    """Remove the token from Credential Manager and turn the updater off (the name stays)."""
    removed = _store().delete_secret(SECRET)
    save_config({"updater": False})
    state.audit("remote_alt", "token_removed", {})
    return {"ok": True, "removed": bool(removed)}


# ------------------------------------------------------------------------------------------------ DNS and checks
class DnsError(Exception):
    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind  # "nxdomain" | "timeout" | "failed"


def dns_query(server, name, timeout=3.0):
    """The A records of `name` asked of `server` (an IPv4 address) over UDP port 53. Raises DnsError."""
    ident = int.from_bytes(os.urandom(2), "big")
    question = b"".join(bytes([len(part)]) + part.encode("ascii") for part in name.rstrip(".").split(".")) + b"\0"
    packet = struct.pack(">HHHHHH", ident, 0x0100, 1, 0, 0, 0) + question + struct.pack(">HH", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(packet, (server, 53))
            reply, _ = sock.recvfrom(1500)
    except socket.timeout:
        raise DnsError("timeout") from None
    except OSError:
        raise DnsError("failed") from None
    if len(reply) < 12 or reply[:2] != packet[:2]:
        raise DnsError("failed")
    rcode = reply[3] & 15
    if rcode == 3:
        raise DnsError("nxdomain")
    if rcode:
        raise DnsError("failed")
    count = struct.unpack(">H", reply[6:8])[0]
    position = 12
    while position < len(reply) and reply[position]:                  # the echoed question (plain labels)
        position += reply[position] + 1
    position += 5                                                    # the end byte, type and class
    found = []
    for _ in range(count):
        if position >= len(reply):
            break
        position += _name_length(reply, position)
        if position + 10 > len(reply):
            break
        kind, _cls, _ttl, length = struct.unpack(">HHIH", reply[position:position + 10])
        position += 10
        if kind == 1 and length == 4:
            found.append(socket.inet_ntoa(reply[position:position + 4]))
        position += length
    return found


def _name_length(reply, position):
    """Bytes a (possibly compressed) name takes at `position`."""
    start = position
    while position < len(reply):
        if reply[position] >= 192:
            return position + 2 - start
        if reply[position] == 0:
            return position + 1 - start
        position += (reply[position] & 63) + 1
    return position - start


def resolve_host(host):
    try:
        return socket.gethostbyname(host)
    except OSError:
        return ""


def detect_public_ip():
    """This home's public IPv4 address, from a plain DNS question to a public resolver (no web service involved)."""
    found = dns_query(ECHO_RESOLVER, ECHO_NAME)
    if not found:
        raise DnsError("failed")
    return found[0]


def port_open(ip, port, timeout=2.0):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def _wireguard_exe():
    path = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WireGuard" / "wireguard.exe"
    return path if path.is_file() else None


def service_state():
    """"running" | "stopped" | "missing" for this tunnel's Windows service (WireGuardTunnel$iris-phone)."""
    try:
        result = _run(["sc.exe", "query", f"WireGuardTunnel${TUNNEL}"])
    except (OSError, subprocess.SubprocessError):
        return "missing"
    match = re.search(r"STATE\s*:\s*(\d+)", result.stdout or "")
    if not match:
        return "missing"
    return "running" if match.group(1) == "4" else "stopped"


def private_kind(ip):
    """Why an address can't be this home's public one: "private", "cgnat", "loopback", or "" when it can be."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "invalid"
    if address in CGNAT:
        return "cgnat"
    if address.is_loopback or address.is_unspecified:
        return "loopback"
    # explicit networks (not is_private: that also covers the documentation ranges)
    return "private" if any(address in block for block in PRIVATE_BLOCKS) else ""


def _row(rid, label, state_, detail, fix=""):
    return {"id": rid, "label": label, "state": state_, "detail": detail, "fix": fix}


def diagnose():
    """Run the checks. Each row: id, label, state ("ok" | "warn" | "fail" | "unknown"), detail, fix. Network and Windows
    queries are all plain reads; nothing is changed."""
    config = load_config()
    name = endpoint_name()
    port = config.get("port") or DEFAULT_PORT
    rows = []
    public = ""
    try:
        public = detect_public_ip()
        if private_kind(public) == "cgnat":
            rows.append(_row("public_ip", "Home public address", "fail", "Your internet provider shares one address between "
                             "many homes (carrier-grade NAT), so the router can't be reached from outside.",
                             "Port forwarding can't work here. Use Tailscale instead, or ask your provider for a public address."))
        else:
            rows.append(_row("public_ip", "Home public address", "ok", f"Your home's public address is {public}.",
                             "If your router's own status page shows a different internet address, your provider shares "
                             "addresses (carrier-grade NAT) and this method can't work: use Tailscale."))
    except DnsError:
        rows.append(_row("public_ip", "Home public address", "unknown", "Couldn't find out your public address (offline?).",
                         "Check the internet connection, then Check again."))
    if not name:
        rows.append(_row("record", "DuckDNS name", "fail", "No DuckDNS name is set.", "Enter your DuckDNS name in step 1."))
    else:
        rows.extend(_record_rows(name, public))
    rows.append(_token_row(config))
    rows.extend(_tunnel_rows(config, port))
    rows.append(_app_row(name))
    return {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "name": name, "public_ip": public, "rows": rows,
            "verified": ["Which address the name points to, at DuckDNS and at a public resolver",
                         "Your home's public address", "Whether the WireGuard service is running on this PC",
                         "Whether the token is stored and the updater is on"],
            "not_verified": [f"Whether your router forwards UDP port {port} to this PC: UDP gives no reply, and a test from "
                             "inside your home network can't show what the internet sees.",
                             "Whether Windows Firewall lets the tunnel's UDP port in.",
                             "Whether your phone can connect: open the tunnel in the WireGuard app on mobile data and look "
                             "for 'Latest handshake'."]}


def _record_rows(name, public):
    rows = []
    try:
        authoritative = dns_query(resolve_host(DUCKDNS_NS) or DUCKDNS_NS, name)
    except DnsError as error:
        if error.kind == "nxdomain":
            return [_row("record", "DuckDNS name", "fail", f"DuckDNS has no name called {name}. This is usually a typo, in "
                         "the name here or on the DuckDNS page.", "Compare the name with the one in your DuckDNS account.")]
        return [_row("record", "DuckDNS name", "unknown", "Couldn't ask DuckDNS (offline?).", "Check the internet connection.")]
    if not authoritative:
        return [_row("record", "DuckDNS name", "fail", f"{name} exists but points nowhere yet.",
                     "Turn the updater on (step 2) or press Update now.")]
    seen = authoritative[0]
    kind = private_kind(seen)
    if public and seen == public:
        rows.append(_row("record", "DuckDNS name", "ok", f"{name} points at your home's public address ({seen})."))
    elif kind:
        rows.append(_row("record", "DuckDNS name", "fail", f"{name} points at {seen}, a private address that only exists "
                         "inside a network. That is right for the app's tunnel name, not for this one.",
                         "Press Update now so it points at your public address, or use a different name here."))
    elif not public:
        rows.append(_row("record", "DuckDNS name", "unknown", f"{name} points at {seen}; your public address couldn't be "
                         "checked to compare."))
    else:
        site = port_open(seen, 443) or port_open(seen, 80)
        if site:
            rows.append(_row("record", "DuckDNS name", "fail", f"{name} points at {seen}, which answers like a website "
                             "host, not your home. The record was probably set to a web server's address.",
                             "Press Update now, or clear the address on the DuckDNS page, so the updater can set it."))
        else:
            rows.append(_row("record", "DuckDNS name", "fail", f"{name} points at {seen}, but your home's public address "
                             f"is {public}. The record is out of date or was typed wrongly.",
                             "Press Update now; if the updater is off, turn it on."))
    resolved = None
    for resolver in PUBLIC_RESOLVERS:
        try:
            resolved = dns_query(resolver, name)
            break
        except DnsError:
            continue
    if resolved is None:
        rows.append(_row("cache", "Public DNS", "unknown", "Couldn't ask a public resolver."))
    elif seen in resolved:
        rows.append(_row("cache", "Public DNS", "ok", "A public resolver gives the same answer as DuckDNS."))
    else:
        rows.append(_row("cache", "Public DNS", "warn", "DuckDNS has the new address but a public resolver still gives "
                         f"{resolved[0] if resolved else 'no answer'}. That is cache lag.",
                         "Wait a few minutes and Check again. Your phone may need Wi-Fi off and on to forget the old answer."))
    return rows


def _token_row(config):
    stored = _store().has_secret(SECRET)
    if not stored:
        return _row("token", "DuckDNS token", "fail", "No token is stored, so the address can't be kept up to date.",
                    "Paste your token in step 1. It is kept in Windows Credential Manager only.")
    if not config.get("updater"):
        return _row("updater", "Automatic update", "warn", "The token is stored but the updater is off.",
                    "Turn on the updater so the name follows your home's address when it changes.")
    last = config.get("last_update") or {}
    if last and not last.get("ok"):
        return _row("updater", "Automatic update", "fail", UPDATE_ERRORS.get(last.get("error"), UPDATE_ERRORS["unreachable"]),
                    "Fix that, then press Update now.")
    return _row("updater", "Automatic update", "ok", "The updater is on" + (f"; last update {last['at']}." if last else "."))


def _tunnel_rows(config, port):
    rows = []
    if not _wireguard_exe():
        rows.append(_row("wireguard", "WireGuard on this PC", "fail", "WireGuard for Windows isn't installed.",
                         "Install WireGuard for Windows from wireguard.com, then add the tunnel file from step 3."))
        return rows
    if not server_conf_path().exists():
        rows.append(_row("wireguard", "WireGuard on this PC", "warn", "WireGuard is installed; no tunnel has been made yet.",
                         "Make the keys in step 3."))
        return rows
    running = service_state()
    if running == "running":
        rows.append(_row("wireguard", "WireGuard on this PC", "ok", "The tunnel is running on this PC."))
    elif running == "stopped":
        rows.append(_row("wireguard", "WireGuard on this PC", "fail", "The tunnel service exists but is stopped.",
                         "Open WireGuard and press Activate."))
    else:
        rows.append(_row("wireguard", "WireGuard on this PC", "warn", "The tunnel file is made but not added to WireGuard.",
                         "In WireGuard choose Add Tunnel, pick the file shown in step 3, then Activate."))
    rows.append(_row("udp", f"UDP port {port}", "unknown", "This can't be checked from your home network: UDP gives no "
                     "reply, and a test from inside never goes through the router's outside door.",
                     "Test from the phone on mobile data: Wi-Fi off, open the tunnel, look for 'Latest handshake'."))
    rows.append(_row("firewall", "Windows Firewall", "unknown", f"Not checked. If the phone never connects, Windows "
                     f"Firewall may be blocking UDP {port}.", f"In an administrator PowerShell: New-NetFirewallRule "
                     f"-DisplayName 'Iris WireGuard' -Direction Inbound -Protocol UDP -LocalPort {port} -Action Allow"))
    return rows


def _app_row(name):
    from . import connect_vpn

    vpn = connect_vpn.status()
    if vpn["running"]:
        return _row("app", f"{ASSISTANT_NAME} app over the tunnel", "ok", f"The private-VPN listener is running for {vpn['domain']}.")
    return _row("app", f"{ASSISTANT_NAME} app over the tunnel", "warn", "Importing the config only opens the tunnel. The "
                f"{ASSISTANT_NAME} app also needs the private-VPN listener (a second DuckDNS name for the tunnel address, with "
                "a certificate) and a phone already paired over Tailscale or home Wi-Fi.",
                "This part is advanced: see the help article 'Connect over your own WireGuard'.")


# ------------------------------------------------------------------------------------------------ status
def router_instruction(port=None):
    port = port or load_config().get("port") or DEFAULT_PORT
    ip = lan_ip()
    where = f"this PC ({ip})" if ip else "this PC"
    return {"lan_ip": ip, "port": port, "protocol": "UDP",
            "text": f"In your router's settings, forward UDP port {port} to {where}, port {port}. "
                    "It may be called Port Forwarding, Virtual Server or NAT. Give this PC a fixed address "
                    "(an address reservation) so the rule keeps pointing at it."}


def status():
    """The two methods side by side and the state of the guided setup. No keys, no token, no phone config."""
    from . import connect_vpn, remote_access

    config = load_config()
    tailscale = remote_access.status()
    vpn = connect_vpn.status()
    return {
        "methods": [
            {"id": "tailscale", "label": "Tailscale", "recommended": True,
             "summary": "Easiest and safest for most people: no router changes and nothing opened to the internet.",
             "ready": bool(tailscale.get("serving"))},
            {"id": "wireguard", "label": "WireGuard + DuckDNS", "recommended": False,
             "summary": "For advanced users: you forward one UDP port on your router and keep a free DuckDNS name up to date.",
             "ready": service_state() == "running" and server_conf_path().exists()},
        ],
        "duckdns": {"subdomain": config.get("subdomain", ""), "endpoint": endpoint_name(),
                    "token_stored": _store().has_secret(SECRET), "updater": bool(config.get("updater")),
                    "last_update": config.get("last_update") or None},
        "wireguard": {"installed": bool(_wireguard_exe()), "generated": server_conf_path().exists(),
                      "tunnel": TUNNEL, "conf_path": str(server_conf_path()), "service": service_state(),
                      "port": config.get("port") or DEFAULT_PORT, "generated_at": config.get("generated_at", "")},
        "router": router_instruction(),
        "iris_app": {"vpn_listener_running": vpn["running"], "vpn_domain": vpn["domain"]},
        "certificate": _certificate(),
    }


def _certificate():
    from . import cert_renew

    try:
        return cert_renew.status()
    except Exception:  # noqa: BLE001 - the panel line is optional; never break the rest of the status
        return None
