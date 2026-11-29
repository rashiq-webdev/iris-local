"""A fresh public install writes nothing outside Jarvis's own folder unasked: the shared copy for the other-account
helper only where that helper is set up, and Codex's hook only when the user turns it on."""
from unittest import mock

from jarvis_core import sessions, state
from tests.test_core import IsolatedState


class PublicStartupTests(IsolatedState):
    def test_no_shared_copy_without_the_multi_account_helper(self):
        shared = self.root / "JarvisShared"
        with mock.patch.object(sessions, "SHARED", shared), mock.patch.object(sessions, "APP", shared / "app"):
            self.assertEqual(sessions.sync_app(), 0)
            self.assertFalse(shared.exists())

    def test_the_shared_copy_runs_where_the_helper_is_set_up(self):
        shared = self.root / "JarvisShared"
        (shared / "python").mkdir(parents=True)
        (shared / "python" / "pythonw.exe").write_bytes(b"")
        with mock.patch.object(sessions, "SHARED", shared), mock.patch.object(sessions, "APP", shared / "app"):
            self.assertGreater(sessions.sync_app(), 0)

    def test_codex_hook_is_off_by_default(self):
        self.assertIs(state.load_settings().get("codex_approval_hook"), False)
