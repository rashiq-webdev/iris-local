"""A fresh install gets Jarvis Desktop's sign-in token from the server itself; an existing one is never replaced."""
from unittest import mock

from tests.test_core import IsolatedState


class LocalTokenTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        self.server = server
        self.token = self.root / "local-hud-token"
        patch = mock.patch.object(server, "LOCAL_TOKEN", self.token)
        patch.start()
        self.addCleanup(patch.stop)

    def test_made_when_missing(self):
        self.assertTrue(self.server.ensure_local_token())
        self.assertGreaterEqual(len(self.token.read_text(encoding="utf-8").strip()), 40)

    def test_an_existing_token_is_kept(self):
        self.token.write_text("existing-token", encoding="utf-8")
        self.assertFalse(self.server.ensure_local_token())
        self.assertEqual(self.token.read_text(encoding="utf-8"), "existing-token")

    def test_an_empty_file_is_replaced(self):
        self.token.write_text("  \n", encoding="utf-8")
        self.assertTrue(self.server.ensure_local_token())
        self.assertTrue(self.token.read_text(encoding="utf-8").strip())
