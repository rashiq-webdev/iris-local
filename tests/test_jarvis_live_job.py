"""LiveKit's children live in a kill-on-close job, so they can't outlive Jarvis (2026-11-30 orphan bug)."""
import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import livekit_server as lk


class ChildJobTests(unittest.TestCase):
    def spawn(self, job, adopt_error=None):
        if job is not None:
            job.adopt.side_effect = adopt_error
        child = mock.Mock(stdout=io.StringIO(""))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(lk, "_children_job", return_value=job), \
                mock.patch.object(lk.subprocess, "Popen", return_value=child) as popen:
            try:
                logged = lk._LoggedChild(["x"], tmp, Path(tmp) / "x.log")
                logged._reader.join()
            except OSError:
                logged = None
        return popen.call_args.kwargs["creationflags"], child, logged

    def test_children_start_suspended_and_join_the_job(self):
        job = mock.Mock()
        flags, child, _ = self.spawn(job)
        self.assertTrue(flags & lk._Job._CREATE_SUSPENDED)
        if sys.platform == "win32":  # the flag is 0 elsewhere
            self.assertTrue(flags & subprocess.CREATE_NO_WINDOW)
        job.adopt.assert_called_once_with(child)

    def test_without_a_job_children_start_normally(self):
        flags, _, logged = self.spawn(None)
        self.assertEqual(flags, getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertIsNotNone(logged)

    def test_a_child_that_cannot_be_adopted_is_not_kept(self):
        _, _, logged = self.spawn(mock.Mock(), adopt_error=OSError("no"))
        self.assertIsNone(logged)


@unittest.skipUnless(sys.platform == "win32", "Windows job objects")
class RealJobTests(unittest.TestCase):
    def test_closing_the_job_kills_the_child_and_its_child(self):
        job = lk._Job()
        script = ("import subprocess, sys, time; "
                  "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                  "print(c.pid, flush=True); time.sleep(60)")
        parent = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | lk._Job._CREATE_SUSPENDED)
        try:
            self.assertTrue(job.adopt(parent))
            grandchild = int(parent.stdout.readline())
            job._kernel.CloseHandle(job.handle)
            self.assertIsNotNone(parent.wait(timeout=10))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and self.alive(grandchild):
                time.sleep(0.1)
            self.assertFalse(self.alive(grandchild))
        finally:
            if parent.poll() is None:
                parent.kill()
            parent.stdout.close()

    @staticmethod
    def alive(pid):
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return str(pid) in out


if __name__ == "__main__":
    unittest.main()
