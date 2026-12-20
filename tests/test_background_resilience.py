"""2026-12-18: the disk filled up, the audit log write failed inside the error handlers of three background loops
(the VPN supervisor, the Claude retry loop, the LiveKit watcher) and each loop ended for good, so the phone could no
longer connect until a restart. A loop that reports an error must survive the report failing."""
import asyncio
import types
import unittest
from unittest import mock

from jarvis_core import connect_vpn, livekit_server, state

DISK_FULL = OSError(28, "No space left on device")


class AuditBestEffortTests(unittest.TestCase):
    def test_a_failing_audit_never_raises(self):
        with mock.patch.object(state, "audit", side_effect=DISK_FULL):
            self.assertIsNone(state.audit_best_effort("k", "o", {}))

    def test_it_still_audits_when_it_can(self):
        with mock.patch.object(state, "audit") as audit:
            state.audit_best_effort("k", "o", {"a": 1})
        audit.assert_called_once_with("k", "o", {"a": 1})


class VpnSupervisorTests(unittest.TestCase):
    def test_apply_never_raises_even_when_its_own_error_report_fails(self):
        async def broken(_factory):
            raise RuntimeError("boom")

        with mock.patch.object(connect_vpn, "_apply", broken), mock.patch.object(state, "audit", side_effect=DISK_FULL):
            result = asyncio.run(connect_vpn.apply(lambda: None))
        self.assertIn("error", result)

    def test_supervisor_keeps_retrying_after_apply_fails(self):
        calls = []
        server = types.SimpleNamespace(started=True, should_exit=False)

        async def flaky(_factory):
            calls.append(1)
            if len(calls) < 3:
                raise OSError(28, "No space left on device")   # the original failure
            if len(calls) >= 4:
                server.should_exit = True

        async def go():
            with mock.patch.object(connect_vpn, "apply", flaky), mock.patch.object(connect_vpn, "RETRY_SECONDS", 0), \
                    mock.patch.object(connect_vpn, "stop", mock.AsyncMock()):
                await asyncio.wait_for(connect_vpn.supervise(server, lambda: None), 10)

        asyncio.run(go())
        self.assertGreaterEqual(len(calls), 4)   # it went on past the two failures and the recovery


class ClaudeRetryLoopTests(unittest.TestCase):
    def test_loop_survives_an_error_whose_audit_also_fails(self):
        import voice_call_server as srv

        ticks = []

        def sleep(_seconds):
            ticks.append(1)
            if len(ticks) > 4:
                raise KeyboardInterrupt   # the test's way to stop an endless loop

        with mock.patch.object(srv.time, "sleep", sleep), mock.patch.object(srv, "task_engine", side_effect=RuntimeError("x")), \
                mock.patch.object(state, "audit", side_effect=DISK_FULL):
            with self.assertRaises(KeyboardInterrupt):
                srv.claude_retry_loop()
        self.assertGreater(len(ticks), 4)   # four failed rounds, still looping (it used to die on the first)


class LiveKitWatcherTests(unittest.TestCase):
    def test_watcher_survives_an_error_whose_audit_also_fails(self):
        waits = []
        fake = types.SimpleNamespace(_stop=types.SimpleNamespace(is_set=lambda: False,
                                                                  wait=lambda delay: waits.append(delay) or len(waits) >= 4),
                                     _serve=mock.Mock(side_effect=RuntimeError("down")))
        with mock.patch.object(livekit_server, "enabled", return_value=True), \
                mock.patch.object(state, "audit", side_effect=DISK_FULL):
            watch = next(v for k, v in vars(livekit_server).items()
                         if isinstance(v, type) and "_watch" in vars(v)).__dict__["_watch"]
            watch(fake)
        self.assertEqual(len(waits), 4)


if __name__ == "__main__":
    unittest.main()
