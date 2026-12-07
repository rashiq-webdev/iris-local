"""The "Phone addresses" list: every address this PC can be reached at, which one the phone app can actually be given,
and a live "does it answer from this PC" check for each.

Read-only apart from the owner's own custom list (setting phone_custom_addresses). Nothing here opens a port or starts a
listener: the addresses come from what already exists (Tailscale Serve, the home-network listener in connect_lan, the
private-VPN listener in connect_vpn). A custom address is only a name the owner reaches the PC by (for example a name
their own router or tunnel forwards); Iris does not serve on it, and the check says whether something Iris-like answers.

What the Android app accepts (PcAddress.normalize / Jarvis.send): `https://host[:port]` only, a host name or a plain IPv4,
trusted with the normal certificate store. So:
- Tailscale (a real certificate): typed in the app, and the one place a phone pairs.
- the private-VPN name (a real certificate): typed in the app AFTER pairing (the VPN listener refuses pairing on purpose).
- the home-network address and a bare tunnel IP: have no certificate the app trusts, so they cannot be typed. The phone
  reaches the home network by itself once paired (it pins the PC's certificate).
Pairing itself is untouched: the code is made at this PC only, and is redeemed wherever the phone legitimately reaches it.
"""
import http.client
import json
import re
import socket
import ssl

from . import state
from .branding import ASSISTANT_NAME

SETTING = "phone_custom_addresses"
MAX_CUSTOM = 8
_ADDRESS = re.compile(r"(?:https://)?([a-z0-9.-]+)(?::([0-9]+))?/?")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NUMERIC = re.compile(r"(?:[0-9]+|0x[0-9a-f]+)")
_OCTET = re.compile(r"(?:0|[1-9][0-9]{0,2})")

PUBLIC_NAME_WARNING = ("A DuckDNS (public) name on its own is not the address to type into " + ASSISTANT_NAME + ": it only finds "
                       "your router. With the tunnel on, the phone reaches " + ASSISTANT_NAME + " at the in-tunnel address.")
PAIRING_NOTE = ("Pair once, with the 6-digit code made at this PC. The phone pairs at the one address typed in the app, and that "
                "address needs a normal certificate: today that is your Tailscale address. After pairing the app finds the "
                "home network by itself, and the in-tunnel name can replace the typed address without pairing again. Any other "
                "address change makes the app treat it as another PC and pair again.")


class AddressError(ValueError):
    """A fixed sentence the owner can act on."""


def normalize(text):
    """The Android app's rule (PcAddress.normalize), with reasons: https only, a host name or plain IPv4, optional port.
    Returns "https://host" or "https://host:port"."""
    value = str(text or "").strip().lower()
    if value.startswith("http://"):
        raise AddressError(f"{ASSISTANT_NAME} only uses https addresses (encrypted), never http://.")
    if any(ord(char) > 127 for char in value):
        raise AddressError("Use plain letters and digits in the address.")
    match = _ADDRESS.fullmatch(value)
    if not match:
        raise AddressError("Enter a host name such as my-pc.example.net, optionally with :port. No paths or spaces.")
    host, port_text = match.group(1), match.group(2)
    name = host.rstrip(".")
    labels = name.split(".")
    if len(name) > 253 or any(not _LABEL.fullmatch(label) for label in labels):
        raise AddressError("That isn't a valid host name.")
    if _NUMERIC.fullmatch(labels[-1]) and (host != name or len(labels) != 4 or any(
            not _OCTET.fullmatch(label) or int(label) > 255 for label in labels)):
        raise AddressError("An address made of numbers must be four numbers from 0 to 255.")
    port = int(port_text.lstrip("0") or 0) if port_text else None
    if port_text and not 1 <= (port or 0) <= 65535:
        raise AddressError("The port must be from 1 to 65535.")
    return f"https://{host}" + (f":{port}" if port else "")


def custom_addresses():
    raw = state.load_settings().get(SETTING)
    return [item for item in raw if isinstance(item, str)] if isinstance(raw, list) else []


def add_custom(text):
    address = normalize(text)
    current = custom_addresses()
    if address in current:
        raise AddressError("That address is already in the list.")
    if len(current) >= MAX_CUSTOM:
        raise AddressError(f"At most {MAX_CUSTOM} custom addresses. Remove one first.")
    state.save_settings({SETTING: [*current, address]})
    state.audit("phone_addresses", "added", {})
    return address


def remove_custom(text):
    address = normalize(text)
    current = custom_addresses()
    if address not in current:
        raise AddressError("That address isn't in the list.")
    state.save_settings({SETTING: [item for item in current if item != address]})
    state.audit("phone_addresses", "removed", {})
    return address


def _split(address):
    host, _, port = address[len("https://"):].partition(":")
    return host, int(port) if port else 443


def _item(item_id, kind, label, address, entry, why, available=True, **extra):
    """entry: "yes" (type it in the app) | "after_pairing" | "no"."""
    return {"id": item_id, "kind": kind, "label": label, "address": address, "available": available,
            "phone_entry": entry, "why": why, **extra}


def candidates(qr=None):
    """Every address, in the order a person would try them. `qr` (text -> SVG) adds a QR code to each usable one."""
    from . import connect_lan, connect_vpn, remote_access, remote_alt

    out = []
    tailscale = remote_access.status()
    out.append(_item("tailscale", "tailscale", "Tailscale (recommended)", tailscale.get("address", ""), "yes",
                     "Type this in the app and pair here. Only your own signed-in devices can reach it, never the internet.",
                     bool(tailscale.get("address")), next=tailscale.get("next", [])[:1]))
    lan = connect_lan.status()
    if lan["running"] and lan["addresses"]:
        for ip in lan["addresses"]:
            out.append(_item(f"lan:{ip}", "lan", "Home Wi-Fi (same network)", f"https://{ip}:{lan['port']}", "no",
                             "For information: the app uses this by itself at home after pairing (it pins this PC's "
                             "certificate). It can't be typed in, because the app only trusts addresses with a normal certificate."))
    else:
        out.append(_item("lan", "lan", "Home Wi-Fi (same network)", "", "no",
                         "Off. Turn on the local network connection in Privacy & network to use it at home after pairing.", False))
    vpn = connect_vpn.status()
    if vpn["running"] and vpn["address"]:
        out.append(_item("tunnel", "tunnel", "WireGuard tunnel (in-tunnel name)", vpn["address"], "after_pairing",
                         "Pair over Tailscale first (pairing is closed on this route on purpose). Then, with the "
                         "WireGuard tunnel on, change the app's PC address to this name."))
    else:
        out.append(_item("tunnel", "tunnel", "WireGuard tunnel (in-tunnel name)", "", "after_pairing",
                         vpn.get("error") or "Not running. It needs the private-VPN listener: a second DuckDNS name that "
                         "points at the tunnel address, with its certificate.", False))
    if remote_alt.server_conf_path().exists():
        pc_address, _ = remote_alt.tunnel_addresses()
        out.append(_item("tunnel-ip", "tunnel-ip", "Tunnel address (numbers)", f"https://{pc_address}", "no",
                         "For information: a plain tunnel address has no certificate the app trusts, so it can't be typed "
                         "in. Use the in-tunnel name above."))
    endpoint = remote_alt.endpoint_name()
    if endpoint:
        out.append(_item("endpoint", "endpoint", "Your DuckDNS name (the tunnel's front door)", f"https://{endpoint}", "no",
                         PUBLIC_NAME_WARNING))
    for address in custom_addresses():
        out.append(_item(f"custom:{address}", "custom", "Added by you", address, "yes",
                         "Type this in the app only if it reaches " + ASSISTANT_NAME + " with a normal certificate (Check "
                         "shows whether it does). The app pairs at the address you type; changing to another later means pairing again.", custom=True))
    for item in out:
        item["qr_svg"] = qr(item["address"]) if qr and item["address"] and item["phone_entry"] != "no" else ""
    return out


def view(qr=None):
    return {"addresses": candidates(qr), "notes": [PUBLIC_NAME_WARNING, PAIRING_NOTE]}


# ------------------------------------------------------------------------------------------------ the live check
def fetch_health(host, port, pin="", timeout=4.0):
    """Ask /api/v1/health at host:port over https. Returns "ok" or a short reason: dns, refused, timeout, cert, pin,
    not_iris, other. With `pin` (the home listener's SHA-256) the certificate must be exactly that one instead of a
    publicly trusted one."""
    context = ssl.create_default_context()
    if pin:
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    connection = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    try:
        connection.connect()
        if pin:
            import hashlib

            if hashlib.sha256(connection.sock.getpeercert(binary_form=True) or b"").hexdigest().upper() != pin.upper():
                return "pin"
        connection.request("GET", "/api/v1/health")
        reply = connection.getresponse()
        body = json.loads(reply.read(2048) or b"{}")
    except ssl.SSLCertVerificationError:
        return "cert"
    except ConnectionRefusedError:
        return "refused"
    except socket.gaierror:
        return "dns"
    except (TimeoutError, socket.timeout):
        return "timeout"
    except (OSError, ValueError, http.client.HTTPException):
        return "other"
    finally:
        connection.close()
    return "ok" if reply.status == 200 and isinstance(body, dict) and body.get("ok") is True and "build" in body else "not_iris"


REASONS = {
    "dns": ("fail", "The name doesn't resolve from this PC. Check the spelling, and that the record exists."),
    "refused": ("fail", "Nothing is listening there. Check the port, and that the connection is turned on."),
    "timeout": ("fail", "No answer (timed out). From this PC that can also mean the router doesn't loop traffic back "
                        "to your own home: try from the phone on mobile data."),
    "cert": ("warn", "Something answers, but its certificate isn't valid for this name, so the app would refuse it."),
    "pin": ("fail", "Something answers, but it isn't this PC's home-network certificate."),
    "not_iris": ("warn", f"Something answers over https, but it doesn't look like {ASSISTANT_NAME}. It may be another "
                         "server, such as a website host."),
    "other": ("fail", "The connection failed."),
}


def check(item_id):
    """{"id", "state": ok|warn|fail|unknown, "detail"} for one entry of the list, asked live from this PC. States what a
    check from this PC cannot prove: the phone on another network may still fail, or succeed where this one failed."""
    found = {item["id"]: item for item in candidates()}
    item = found.get(item_id)
    if not item:
        raise AddressError("That address isn't in the list.")
    if not item["address"]:
        return {"id": item_id, "state": "unknown", "detail": "Nothing to check yet: " + item["why"]}
    if item["kind"] == "endpoint":  # the router's front door: nothing of ours answers on it, so it is not probed
        return {"id": item_id, "state": "unknown", "detail": PUBLIC_NAME_WARNING}
    host, port = _split(item["address"])
    pin = ""
    if item["kind"] == "lan":
        from . import connect_lan

        pin = connect_lan.fingerprint()
    if item["kind"] == "tunnel-ip":
        outcome = "ok" if _tcp(host, port) else "refused"
        return {"id": item_id, "state": "ok" if outcome == "ok" else "fail",
                "detail": ("The tunnel address answers on this PC." if outcome == "ok"
                           else "Nothing listens on the tunnel address: the tunnel is off or the private-VPN listener isn't running.")}
    outcome = fetch_health(host, port, pin)
    if outcome == "ok":
        return {"id": item_id, "state": "ok", "detail": f"{ASSISTANT_NAME} answers at this address, from this PC. "
                "A phone on another network can still fail (router, firewall)."}
    kind, detail = REASONS[outcome]
    return {"id": item_id, "state": kind, "detail": detail}


def _tcp(host, port, timeout=2.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
