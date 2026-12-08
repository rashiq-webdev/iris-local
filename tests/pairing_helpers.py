"""Helpers shared by the pairing tests: the phone's side of the pairing proof (connect_pairing.proof_for)."""
import base64

from jarvis_core import connect_pairing

FP = "AB" * 32  # a stand-in for the home-network listener's certificate fingerprint


def lan_pair_payload(client, credential, public_key, *, kind="code", fp=FP, name="Pixel", device_type="phone",
                     begin_headers=None):
    """What the phone sends to POST /connect/pair at the home-network address: a nonce from /connect/pair/begin, then a
    proof over `fp` (the certificate fingerprint the phone saw) instead of the code. Returns (payload, begin response)."""
    begun = client.post("/connect/pair/begin", json={}, headers=begin_headers or {})
    if begun.status_code != 200:
        return None, begun
    nonce = begun.json()["nonce"]
    proof = connect_pairing.proof_for(kind, credential, fp, nonce, base64.b64decode(public_key))
    return {"kind": kind, "proof": proof, "nonce": nonce, "name": name, "type": device_type,
            "public_key": public_key}, begun


def lan_pair(client, credential, public_key, **options):
    """Pair through the proof flow; returns the /connect/pair response (or the failed begin response)."""
    payload, begun = lan_pair_payload(client, credential, public_key, **options)
    return begun if payload is None else client.post("/connect/pair", json=payload)
