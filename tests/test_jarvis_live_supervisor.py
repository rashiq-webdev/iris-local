"""Jarvis Live worker supervision with fake children and a simulated clock."""
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jarvis_core import livekit_server as lk


class AgentSupervisor(unittest.TestCase):
    def setUp(self):
        self.terminated = []
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = root / "livekit"
        self.folder.mkdir()
        self.supervisor = lk.Supervisor(root)
        self.python = self.folder / "venv" / "Scripts" / "python.exe"
        self.server = self.child(101, "server")
        self.now = 0
        self.enabled = self.enterContext(patch.object(lk, "enabled", return_value=True))
        self.spawn = self.enterContext(patch.object(lk.subprocess, "Popen", return_value=self.server))
        self.enterContext(patch.object(lk, "_children_job", return_value=None))  # fake children: no real job
        self.enterContext(patch.object(lk, "warm_up"))  # never load real models in tests
        self.signal = self.enterContext(patch.object(lk, "_run"))
        self.health = self.enterContext(patch.object(lk, "healthy", side_effect=lambda: self.spawn.called))
        self.enterContext(patch.object(lk, "prepare", return_value=lk.Config(
            "127.0.0.1", "test-key", "test-secret", "test-agent")))
        self.enterContext(patch.object(lk, "time", SimpleNamespace(monotonic=lambda: self.now)))
        self.wait = self.enterContext(patch.object(self.supervisor._stop, "wait"))

    def child(self, pid, log):
        child = Mock(pid=pid, stdout=io.StringIO(log + "\n"))
        child.poll.return_value = None
        child.terminate.side_effect = lambda: self.terminated.append(pid)  # how a child is stopped off Windows
        return child

    def install_voice_environment(self):
        self.python.parent.mkdir(parents=True)
        self.python.touch()

    def signaled_pids(self):
        if sys.platform != "win32":  # Windows: a Ctrl+C helper per child; elsewhere: SIGTERM (terminate), same order
            return list(self.terminated)
        return [int(call.args[0][-1]) for call in self.signal.call_args_list]

    def test_waits_for_health_and_stops_worker_first_when_disabled(self):
        self.install_voice_environment()
        worker = self.child(201, "worker started")
        launches = []

        def launch(*args, **kwargs):
            launches.append(self.now)
            return self.server if len(launches) == 1 else worker

        def tick(seconds):
            self.now += seconds
            if self.now >= 2:
                self.enabled.return_value = False

        self.spawn.side_effect = launch
        self.health.side_effect = [False, False, True]
        self.wait.side_effect = tick
        self.supervisor._serve()
        self.assertEqual(launches, [0, 1])
        agent = self.spawn.call_args
        self.assertEqual(agent.args[0], [str(self.python), "-m", "jarvis_live.agent", "start"])
        self.assertEqual(agent.kwargs["cwd"], Path(lk.__file__).resolve().parent.parent)
        if sys.platform == "win32":  # a hidden private console, so Ctrl+C can be delivered
            self.assertTrue(agent.kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
            self.assertTrue(agent.kwargs["creationflags"] & subprocess.CREATE_NEW_CONSOLE)
            self.assertEqual(agent.kwargs["startupinfo"].wShowWindow, subprocess.SW_HIDE)
        else:
            self.assertEqual(agent.kwargs["creationflags"], 0)
            self.assertIsNone(agent.kwargs["startupinfo"])
        self.assertEqual((self.folder / "agent.log").read_text(encoding="utf-8"), "worker started\n")
        self.assertEqual(self.signaled_pids(), [201, 101])

    def test_missing_environment_leaves_server_running_without_worker(self):
        self.assertEqual(self.supervisor.agent_status(), "Iris Live needs its voice environment")
        self.health.side_effect = [False, True, False]
        self.supervisor._serve()
        self.spawn.assert_called_once()
        self.assertFalse((self.folder / "agent.log").exists())

    def test_worker_crashes_back_off_without_restarting_server(self):
        self.install_voice_environment()
        workers = [self.child(pid, "worker") for pid in (201, 202, 203)]
        launches = []

        def launch(*args, **kwargs):
            launches.append(self.now)
            return ([self.server] + workers)[len(launches) - 1]

        def tick(seconds):
            self.now += seconds
            if self.now in (1, 3):
                workers[(self.now - 1) // 2].poll.return_value = 1
            if self.now >= 6:
                self.supervisor._stop.set()

        self.spawn.side_effect = launch
        self.wait.side_effect = tick
        self.supervisor._serve()
        self.assertEqual(launches, [0, 0, 2, 5])
        self.assertEqual(self.signaled_pids(), [203, 101])

    def test_server_health_loss_stops_worker(self):
        self.install_voice_environment()
        worker = self.child(201, "worker")
        self.spawn.side_effect = [self.server, worker]
        self.health.side_effect = [False, True, False]
        self.supervisor._serve()
        self.assertEqual(self.signaled_pids(), [201, 101])


if __name__ == "__main__":
    unittest.main()
