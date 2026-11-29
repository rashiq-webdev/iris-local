"""read_webpage refuses what really connects to this PC or the local network (v2 M15, DNS rebinding)."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import tools_misc  # noqa: E402

PAGE = b"<html><title>Hello</title><body>" + b"x" * 1000 + b"</body></html>"


class Page(BaseHTTPRequestHandler):
    hits = 0

    def log_message(self, *args):
        pass

    def do_GET(self):
        Page.hits += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)


class RebindingTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        Page.hits = 0

    def test_a_connection_that_would_land_on_this_pc_is_never_sent(self):
        # The first checks said "public" (the rebinding case); the pinned connection is still refused before any
        # request goes out (security review 2026-11-28: checking the peer after connecting was too late).
        with mock.patch("openjarvis.security.ssrf.check_ssrf", return_value=None), \
             mock.patch.object(tools_misc, "private_target", return_value=""):
            with self.assertRaises(ValueError):
                tools_misc.read_webpage(self.url)
        self.assertEqual(Page.hits, 0)

    def test_a_name_is_looked_up_once_and_every_address_checked(self):
        answers = [[(2, 1, 6, "", ("93.184.215.14", 443)), (2, 1, 6, "", ("127.0.0.1", 443))]]
        with mock.patch("socket.getaddrinfo", side_effect=lambda *a, **k: answers[0]):
            with self.assertRaises(ValueError):
                tools_misc._pinned("https://mixed.example/")  # noqa: SLF001 - one private answer is enough to refuse
        answers[0] = [(2, 1, 6, "", ("93.184.215.14", 443))]
        with mock.patch("socket.getaddrinfo", side_effect=lambda *a, **k: answers[0]):
            target, host, tls = tools_misc._pinned("https://news.example/a?b=1")  # noqa: SLF001
        self.assertEqual((target, host, tls), ("https://93.184.215.14/a?b=1", "news.example", "news.example"))

    def test_a_public_connection_is_read_and_capped(self):
        with mock.patch("openjarvis.security.ssrf.check_ssrf", return_value=None), \
             mock.patch.object(tools_misc, "private_target", return_value=""), \
             mock.patch.object(tools_misc, "_connected_to_public", return_value=True), \
             mock.patch.object(tools_misc, "_pinned", side_effect=lambda url: (url, None, None)), \
             mock.patch.object(tools_misc, "READ_LIMIT", 200):
            page = tools_misc.read_webpage(self.url)
        self.assertEqual(Page.hits, 1)
        self.assertLessEqual(len(page["content"]), 200)

    def test_without_the_mocks_local_addresses_never_connect(self):
        with self.assertRaises(ValueError):
            tools_misc.read_webpage(self.url)
        self.assertEqual(Page.hits, 0)  # refused before connecting, as before

    def test_what_counts_as_not_public(self):
        for address in ("127.0.0.1", "10.1.2.3", "192.168.1.5", "172.16.0.9", "100.101.102.103", "169.254.1.1",
                        "::1", "::ffff:127.0.0.1", "fd00::1", "0.0.0.0"):
            self.assertTrue(tools_misc.not_public_ip(address), address)
        for address in ("8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"):
            self.assertFalse(tools_misc.not_public_ip(address), address)


if __name__ == "__main__":
    unittest.main()
