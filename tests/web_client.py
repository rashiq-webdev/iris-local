"""Starlette's TestClient, asking for the server by its real address. Its own default Host is "testserver", which the
server refuses (jarvis_core/host_guard.py). It also sends that Host for a WebSocket, so the header is always set here."""
from urllib.parse import urlsplit

from starlette.testclient import TestClient as _TestClient


class TestClient(_TestClient):
    __test__ = False

    def __init__(self, app, base_url="http://127.0.0.1:8765", headers=None, **options):
        super().__init__(app, base_url=base_url, headers={"host": urlsplit(base_url).netloc, **(headers or {})}, **options)
