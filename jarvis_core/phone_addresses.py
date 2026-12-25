"""The "Phone addresses" list: every address this PC can be reached at, which one the phone app can actually be given,
and a live "does it answer from this PC" check for each.

Read-only apart from the owner's own custom list (setting phone_custom_addresses). Nothing here opens a port or starts a
listener: the addresses come from what already exists (Tailscale Serve, the home-network listener in connect_lan, the
private-VPN listener in connect_vpn). A custom address is only a name the owner reaches the PC by (for example a name
their own router or tunnel forwards); Iris does not serve on it, and the check says whether something Iris-like answers.

What the Android app accepts (PcAddress.normalize): `https://host[:port]`, a host name or a plain IPv4, optional port. Which of
them can PAIR, and how the phone trusts the certificate there (docs/security/PAIRING_ANY_ADDRESS.md):
- "ca": a normal certificate (the Tailscale address, a custom name with a real certificate): the system store checks it.
- "pinned": the home-network listener's self-signed certificate. The phone pins its fingerprint, which it gets from the QR
  code shown here (out of band) or by comparing the check code on both screens, then pairs with a proof, never the bare code.
- not at all: the private-VPN listener (it closes pairing on purpose; the app learns its name after pairing), a bare tunnel
  address (the home-network listener only answers on networks Windows calls Private), the DuckDNS front door.
The QR codes here carry the address and, for a pinned one, the certificate fingerprint. They never carry a secret: the 6-digit
code (or the pairing QR code in My devices) is still made at this PC only.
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
PAIRING_NOTE = ("Pair once, with the 6-digit code made at this PC, at any address marked \"Pair here: yes\". Scan its QR code with "
                "the app (the safest way: it carries this PC's certificate fingerprint), or type the address and compare the check "
                "code the phone shows with the one here. After pairing the phone learns this PC's other addresses by itself, so "
                "switching between them keeps the pairing; an address the PC never told it about is treated as another PC.")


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


def _item(item_id, kind, label, address, entry, why, available=True, pair="no", mode="", fingerprint="", **extra):
    """entry: "yes" (type it in the app) | "after_pairing" | "no". pair: whether the phone can PAIR at this address:
    "yes" | "no" | "check" (a custom address: only the live Check can tell). mode: how the phone trusts the certificate:
    "ca" (normal certificate) | "pinned" (the home listener's, by fingerprint)."""
    from . import connect_pairing

    here = pair if available and address else "no"
    return {"id": item_id, "kind": kind, "label": label, "address": address, "available": available,
            "phone_entry": entry, "why": why, "pair_here": here,
            "pair_mode": mode if here in ("yes", "check") else "", "fingerprint": fingerprint,
            "check_code": connect_pairing.check_code(fingerprint) if fingerprint else "", **extra}


def pair_link(item, pc=""):
    """The QR text for one address: jarvis-connect://pair?v=2&a=<host:port>[&fp=<sha256>]&pc=<name>, with no secret."""
    from . import connect_pairing

    return connect_pairing.link(addresses=[item["address"]], fingerprint=item.get("fingerprint", ""), pc=pc)


def candidates(qr=None):
    """Every address, in the order a person would try them. `qr` (text -> SVG) adds a QR code to each one the phone can
    pair at (it holds the address and the fingerprint, never a secret)."""
    from . import connect_lan, connect_vpn, remote_access, remote_alt

    out = []
    tailscale = remote_access.status()
    out.append(_item("tailscale", "tailscale", "Tailscale (recommended)", tailscale.get("address", ""), "yes",
                     "Type this in the app (or scan the QR) and pair here. Only your own signed-in devices can reach it, never the internet.",
                     bool(tailscale.get("address")), pair="yes", mode="ca", next=tailscale.get("next", [])[:1]))
    lan = connect_lan.status()
    if lan["running"] and lan["addresses"]:
        for ip in lan["addresses"]:
            out.append(_item(f"lan:{ip}", "lan", "Home Wi-Fi (same network)", f"https://{ip}:{lan['port']}", "yes",
                             "Pair here: scan the QR (it carries this PC's certificate fingerprint, so nothing in the middle can "
                             "pose as the PC), or type the address and compare the check code on the phone with the one shown "
                             "here. Only on a network Windows calls Private.", pair="yes", mode="pinned",
                             fingerprint=lan["fingerprint"]))
    else:
        out.append(_item("lan", "lan", "Home Wi-Fi (same network)", "", "no",
                         "Off. Turn on the local network connection in Privacy & network to pair and use it at home.", False))
    vpn = connect_vpn.status()
    if vpn["running"] and vpn["address"]:
        out.append(_item("tunnel", "tunnel", "WireGuard tunnel (in-tunnel name)", vpn["address"], "after_pairing",
                         "Pair here: no. Pairing is closed on this route on purpose (it only answers signed requests from paired "
                         "phones). Pair at Tailscale or the home Wi-Fi first: the app then learns this name by itself, and "
                         "you can switch to it without pairing again."))
    else:
        out.append(_item("tunnel", "tunnel", "WireGuard tunnel (in-tunnel name)", "", "after_pairing",
                         vpn.get("error") or "Not running. It needs the private-VPN listener: a second DuckDNS name that "
                         "points at the tunnel address, with its certificate.", False))
    if remote_alt.server_conf_path().exists():
        pc_address, _ = remote_alt.tunnel_addresses()
        out.append(_item("tunnel-ip", "tunnel-ip", "Tunnel address (numbers)", f"https://{pc_address}", "no",
                         "Pair here: no. The home-network listener only answers on networks Windows calls Private, and the "
                         "tunnel is not one of them. Pair elsewhere, then switch to the in-tunnel name above."))
    endpoint = remote_alt.endpoint_name()
    if endpoint:
        out.append(_item("endpoint", "endpoint", "Your DuckDNS name (the tunnel's front door)", f"https://{endpoint}", "no",
                         PUBLIC_NAME_WARNING))
    for address in custom_addresses():
        out.append(_item(f"custom:{address}", "custom", "Added by you", address, "yes",
                         "Press Check: it shows whether the phone can pair here (a normal certificate, or this PC's home-network "
                         "certificate) and then gives the QR code.", pair="check", custom=True))
    import platform

    for item in out:
        item["qr_svg"] = qr(pair_link(item, platform.node()[:40])) if qr and item["pair_here"] == "yes" else ""
    return out


def known_for_phone():
    """The addresses this PC tells a PAIRED phone about, over its authenticated connection (/app/connect-info): each with
    how the phone trusts the certificate there ("ca" = normal certificate, "pinned" = this fingerprint) and whether pairing
    works there. With these the phone can switch its PC address among them without losing the pairing, and pins the
    home-network certificate for the home address. Never custom or front-door addresses."""
    import time

    now = time.monotonic()
    if _told_cache["at"] and now - _told_cache["at"] < TOLD_CACHE_SECONDS:
        return [dict(item) for item in _told_cache["items"]]
    items = _known_for_phone()
    _told_cache.update(at=now, items=items)
    return [dict(item) for item in items]


_told_cache = {"at": 0.0, "items": []}
TOLD_CACHE_SECONDS = 20  # the phone asks connect-info as its liveness probe; each uncached answer runs two Tailscale CLI calls


def _known_for_phone():
    from . import connect_lan, connect_vpn, remote_access

    out = []
    tailscale = remote_access.status().get("address")
    if tailscale:
        out.append({"address": tailscale, "mode": "ca", "pair": True})
    lan = connect_lan.status()
    if lan.get("running") and lan.get("fingerprint"):
        out.extend({"address": f"https://{ip}:{lan['port']}", "mode": "pinned", "pair": True,
                    "fingerprint": lan["fingerprint"]} for ip in lan.get("addresses") or [])
    vpn = connect_vpn.status()
    if vpn.get("running") and vpn.get("address"):
        out.append({"address": vpn["address"], "mode": "ca", "pair": False})
    return out


def view(qr=None):
    return {"addresses": candidates(qr), "notes": [PUBLIC_NAME_WARNING, PAIRING_NOTE]}


# ------------------------------------------------------------------------------------------------ the live check
def _probe(host, port, verify, timeout=4.0):
    """One /api/v1/health request. verify=True checks the certificate against the system store and the name; False takes
    any certificate and returns its SHA-256. Returns (outcome, fingerprint, body)."""
    context = ssl.create_default_context()
    if verify:
        # Python reads the certificate authorities Windows has stored, and a new PC fetches most of them only when a Windows
        # program first needs one: a good Let's Encrypt certificate (every Tailscale name) then looked invalid.
        try:
            import certifi

            context.load_verify_locations(certifi.where())
        except (ImportError, OSError):
            pass
    else:
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    connection = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
    fingerprint, body = "", {}
    try:
        connection.connect()
        if not verify:
            import hashlib

            fingerprint = hashlib.sha256(connection.sock.getpeercert(binary_form=True) or b"").hexdigest().upper()
        connection.request("GET", "/api/v1/health")
        reply = connection.getresponse()
        body = json.loads(reply.read(2048) or b"{}")
    except ssl.SSLCertVerificationError:
        return "cert", "", {}
    except ConnectionRefusedError:
        return "refused", "", {}
    except socket.gaierror:
        return "dns", "", {}
    except (TimeoutError, socket.timeout):
        return "timeout", fingerprint, {}
    except (OSError, ValueError, http.client.HTTPException):
        return "other", fingerprint, {}
    finally:
        connection.close()
    ok = reply.status == 200 and isinstance(body, dict) and body.get("ok") is True and "build" in body
    return ("ok" if ok else "not_iris"), fingerprint, body if isinstance(body, dict) else {}


def fetch_health(host, port, pin="", timeout=4.0):
    """Ask /api/v1/health at host:port over https. Returns "ok" or a short reason: dns, refused, timeout, cert, pin,
    not_iris, other. With `pin` (the home listener's SHA-256) the certificate must be exactly that one instead of a
    publicly trusted one."""
    outcome, fingerprint, _ = _probe(host, port, verify=not pin, timeout=timeout)
    if pin and fingerprint and fingerprint != pin.upper() and outcome in ("ok", "not_iris"):
        return "pin"
    return outcome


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


def check(item_id, qr=None):
    """{"id", "state": ok|warn|fail|unknown, "detail", "pair_here", "pair_mode", "fingerprint", "check_code", "qr_svg"} for
    one entry of the list, asked live from this PC. States what a check from this PC cannot prove: the phone on another
    network may still fail, or succeed where this one failed."""
    found = {item["id"]: item for item in candidates()}
    item = found.get(item_id)
    if not item:
        raise AddressError("That address isn't in the list.")
    result = _check(item)
    pair = result.pop("pair", None) or {"pair_here": item["pair_here"], "pair_mode": item["pair_mode"],
                                         "fingerprint": item["fingerprint"]}
    from . import connect_pairing
    import platform

    merged = {**item, **pair}
    return {"id": item_id, **result, **pair,
            "check_code": connect_pairing.check_code(pair["fingerprint"]) if pair["fingerprint"] else "",
            "qr_svg": qr(pair_link(merged, platform.node()[:40])) if qr and pair["pair_here"] == "yes" else ""}


def _check(item):
    item_id = item["id"]
    if not item["address"]:
        return {"state": "unknown", "detail": "Nothing to check yet: " + item["why"]}
    if item["kind"] == "endpoint":  # the router's front door: nothing of ours answers on it, so it is not probed
        return {"state": "unknown", "detail": PUBLIC_NAME_WARNING}
    host, port = _split(item["address"])
    if item["kind"] == "tunnel-ip":
        outcome = "ok" if _tcp(host, port) else "refused"
        return {"state": "ok" if outcome == "ok" else "fail",
                "detail": ("The tunnel address answers on this PC." if outcome == "ok"
                           else "Nothing listens on the tunnel address: the tunnel is off or the private-VPN listener isn't running.")}
    if item["kind"] == "lan":
        from . import connect_lan

        outcome = fetch_health(host, port, connect_lan.fingerprint())
    elif item["kind"] == "custom":
        return _check_custom(host, port)
    else:
        outcome = fetch_health(host, port)
    if outcome == "ok":
        return {"state": "ok", "detail": f"{ASSISTANT_NAME} answers at this address, from this PC. "
                "A phone on another network can still fail (router, firewall)."}
    kind, detail = REASONS[outcome]
    return {"state": kind, "detail": detail}


def _check_custom(host, port):
    """A custom address: a normal certificate (and the pairing flag on /api/v1/health), or this PC's own home-network
    certificate (same fingerprint as the listener). Anything else cannot pair."""
    from . import connect_lan

    no = {"pair_here": "no", "pair_mode": "", "fingerprint": ""}
    outcome, _, body = _probe(host, port, verify=True)
    if outcome == "ok":
        if body.get("pair") is False:
            return {"state": "warn", "pair": no, "detail": f"{ASSISTANT_NAME} answers here with a normal certificate, but it is "
                    "the private-VPN listener, which closes pairing on purpose. Pair elsewhere; the app learns this name afterwards."}
        return {"state": "ok", "pair": {"pair_here": "yes", "pair_mode": "ca", "fingerprint": ""},
                "detail": f"{ASSISTANT_NAME} answers at this address with a normal certificate: the phone can pair here. "
                "A phone on another network can still fail (router, firewall)."}
    if outcome != "cert":
        kind, detail = REASONS[outcome]
        return {"state": kind, "detail": detail, "pair": no}
    own = connect_lan.fingerprint()
    outcome, fingerprint, body = _probe(host, port, verify=False)
    if outcome == "ok" and own and fingerprint == own and connect_lan.status()["running"]:
        return {"state": "ok", "pair": {"pair_here": "yes", "pair_mode": "pinned", "fingerprint": own},
                "detail": "This PC's home-network connection answers here with its own certificate: the phone can pair here, "
                          "pinned to the fingerprint in the QR code (or compare the check code)."}
    if outcome in ("ok", "not_iris"):
        return {"state": "warn", "pair": no, "detail": "Something answers here, but not with this PC's certificate, so the "
                "phone cannot pair here. (It may be another device, or something between the phone and the PC.)"}
    kind, detail = REASONS[outcome]
    return {"state": kind, "detail": detail, "pair": no}


def _tcp(host, port, timeout=2.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
