"""LiveKit HS256 tokens for the local server."""
import base64
import hashlib
import hmac
import json
import time


def _part(value):
    data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _sign(key, secret, ttl, **claims):
    if not key or not secret or type(ttl) is not int or not 1 <= ttl <= 3600:
        raise ValueError("A key, secret and lifetime of 1 to 3600 seconds are required.")
    now = int(time.time())
    claims.update(iss=key, nbf=now, exp=now + ttl)
    header = _part({"alg": "HS256", "typ": "JWT"})
    payload = header + b"." + _part(claims)
    signature = hmac.digest(secret.encode("utf-8"), payload, hashlib.sha256)
    return (payload + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode("ascii")


def room_token(key, secret, room, identity, name, *, ttl=600, can_publish=True,
               can_subscribe=True, can_publish_data=False):
    """iss identifies the API key, sub the participant, and name the participant's display name.

    nbf and exp are integer Unix seconds. LiveKit reads the case-sensitive room, roomJoin,
    canPublish, canSubscribe and canPublishData fields from the nested video grant.
    """
    if not all(isinstance(value, str) and value.strip() for value in (room, identity, name)):
        raise ValueError("A room, participant identity and display name are required.")
    if any(type(flag) is not bool for flag in (can_publish, can_subscribe, can_publish_data)):
        raise ValueError("Participant grants must be booleans.")
    video = {"room": room, "roomJoin": True, "canPublish": can_publish,
             "canSubscribe": can_subscribe, "canPublishData": can_publish_data}
    return _sign(key, secret, ttl, sub=identity, name=name, video=video)


def dispatch_token(key, secret, room):
    """Short-lived server-to-server grant to send the Jarvis Live agent into one room (AgentDispatchService)."""
    return _sign(key, secret, 30, video={"room": room, "roomAdmin": True})


def creation_token(key, secret):
    """Short-lived server-to-server grant for RoomService.CreateRoom."""
    return _sign(key, secret, 30, video={"roomCreate": True})
