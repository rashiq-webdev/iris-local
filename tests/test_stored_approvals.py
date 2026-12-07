"""Stored broker approvals (the beta release note's deferred review finding, closed in phase 6).

What "stored approval" means in Jarvis, and the properties checked here:

* A broker approval (Broker._approved) lives in memory for one request: it is not written anywhere, it answers one call with
  exactly those arguments once, and a later request or another broker never sees it.
* A standing grant (settings "grants") is the only approval kept on disk. It is changed only on this PC, only to values in
  GRANTABLE, it can always be taken away (also while paused), a revoke applies to a request already running, and it never
  waives the prompt that untrusted content or a read-only model asks for.
* A paired device's own permissions belong to that device and go with it when it is removed.
"""
import unittest
from unittest import mock

from jarvis_core import app_devices, broker as broker_module, state
from tests.test_core import IsolatedState, make_tools


class BrokerApprovals(IsolatedState):
    def broker(self, **kw):
        kw.setdefault("confirmer", lambda summary: True)
        return broker_module.Broker(make_tools([]), kw.pop("channel", "dashboard"), **kw)

    def test_an_approval_is_not_written_to_settings(self):
        b = self.broker(mode="assistant")
        with mock.patch.object(state, "save_settings") as save:
            self.assertTrue(b.before_tool_call("send", {"to": "x"}))
        save.assert_not_called()
        self.assertEqual(state.load_settings()["grants"], [])

    def test_an_approval_is_for_one_call_with_those_exact_arguments(self):
        b = self.broker(mode="assistant")
        self.assertTrue(b.before_tool_call("send", {"to": "x"}))
        self.assertFalse(b.consume_approval("send", {"to": "y"}))
        self.assertTrue(b.consume_approval("send", {"to": "x"}))
        self.assertFalse(b.consume_approval("send", {"to": "x"}))

    def test_another_request_never_sees_an_unused_approval(self):
        first = self.broker(mode="assistant")
        self.assertTrue(first.before_tool_call("send", {"to": "x"}))
        second = self.broker(mode="assistant")
        self.assertFalse(second.consume_approval("send", {"to": "x"}))

    def test_a_declined_call_leaves_nothing_to_consume(self):
        b = self.broker(mode="assistant", confirmer=lambda summary: False)
        self.assertFalse(b.before_tool_call("send", {"to": "x"}))
        self.assertFalse(b.consume_approval("send", {"to": "x"}))


class StandingGrants(IsolatedState):
    def broker(self, channel="dashboard", **kw):
        kw.setdefault("confirmer", lambda summary: False)  # never None: the default would open a real Windows dialog
        return broker_module.Broker(make_tools([]), channel, mode="assistant", **kw)

    def test_a_grant_the_owner_never_listed_is_not_loaded(self):
        state.save_settings({"grants": ["file_write_overwrite", "format_disk"]})
        self.assertEqual(state.load_settings()["grants"], ["file_write_overwrite"])

    def test_a_revoke_applies_to_a_request_that_is_already_running(self):
        state.save_settings({"grants": ["file_write_overwrite"]})
        b = self.broker()
        self.assertTrue(b.before_tool_call("grantable", {}))
        state.save_settings({"grants": []})  # the owner takes the standing approval away mid-request
        self.assertFalse(b.before_tool_call("grantable", {}))
        self.assertIn("confirmation", b.last_denial)

    def test_a_grant_added_mid_request_is_not_picked_up(self):
        b = self.broker()
        self.assertFalse(b.before_tool_call("grantable", {}))
        state.save_settings({"grants": ["file_write_overwrite"]})
        self.assertFalse(b.before_tool_call("grantable", {}))  # what a request may do is fixed when it starts

    def test_a_grant_does_not_waive_the_untrusted_content_prompt(self):
        state.save_settings({"grants": ["file_write_overwrite"]})
        asked = []
        b = self.broker(confirmer=lambda summary: asked.append(summary) or False)
        with mock.patch("jarvis_core.taint.needs_approval", return_value="it came from a web page"):
            self.assertFalse(b.before_tool_call("grantable", {}))
        self.assertEqual(len(asked), 1)

    def test_a_grant_does_not_waive_the_read_only_model_prompt(self):
        state.save_settings({"grants": ["file_write_overwrite"]})
        asked = []
        b = self.broker(confirmer=lambda summary: asked.append(summary) or False)
        b.always_confirm = True
        self.assertFalse(b.before_tool_call("look", {}))
        self.assertFalse(b.before_tool_call("grantable", {}))
        self.assertEqual(len(asked), 2)

    def test_background_jobs_never_use_a_grant(self):
        state.save_settings({"grants": ["file_write_overwrite"]})
        self.assertFalse(self.broker(channel="unattended").before_tool_call("grantable", {}))

    def test_nothing_is_granted_while_paused(self):
        state.save_settings({"grants": ["file_write_overwrite"]})
        b = self.broker()
        with mock.patch.object(state, "paused", return_value=True):
            self.assertFalse(b.before_tool_call("grantable", {}))


class DeviceApprovals(IsolatedState):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(app_devices, "FILE", self.root / "app-devices.json")
        patch.start()
        self.addCleanup(patch.stop)

    def test_permissions_belong_to_one_device(self):
        app_devices.register("One")
        app_devices.register("Two")
        one, two = (d["id"] for d in app_devices.devices())
        app_devices.update(one, grants=["assistant", "files.read"])
        app_devices.update(two, grants=["assistant"])
        self.assertTrue(app_devices.allowed(one, "files.read"))
        self.assertFalse(app_devices.allowed(two, "files.read"))

    def test_a_removed_device_keeps_no_permission_and_a_new_one_starts_from_the_defaults(self):
        app_devices.register("One")
        [device] = app_devices.devices()
        app_devices.update(device["id"], grants=["assistant", "files.read", "files.write"])
        self.assertTrue(app_devices.revoke(device["id"]))
        self.assertFalse(app_devices.allowed(device["id"], "files.read"))
        app_devices.register("One")  # the same name again is a new device
        [again] = app_devices.devices()
        self.assertNotEqual(again["id"], device["id"])
        self.assertEqual(set(again["grants"]), set(app_devices.DEFAULT_GRANTS))
        self.assertFalse(app_devices.allowed(device["id"], "assistant"))

    def test_revoke_all_clears_every_device(self):
        app_devices.register("One")
        app_devices.register("Two")
        app_devices.revoke_all()
        self.assertEqual(app_devices.devices(), [])


if __name__ == "__main__":
    unittest.main()
