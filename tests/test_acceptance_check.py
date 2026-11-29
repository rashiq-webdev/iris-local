import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import acceptance_check


class AcceptanceCheckTests(unittest.TestCase):
    def run_acceptance(self, statuses):
        with TemporaryDirectory() as folder:
            report = Path(folder) / "report.md"
            output = StringIO()
            with (
                patch.object(acceptance_check, "run_command", return_value=statuses[0]) as python,
                patch.object(acceptance_check, "desktop_check", side_effect=statuses[1:3]) as desktop,
                patch.object(acceptance_check, "android_check", return_value=statuses[3]) as android,
                patch.object(acceptance_check, "privacy_check", return_value=statuses[4]) as privacy,
                patch.object(acceptance_check, "version_check", return_value=statuses[5]) as version,
                redirect_stdout(output),
            ):
                exit_code = acceptance_check.main(["--report", str(report), "candidate.apk"])
            python.assert_called_once()
            self.assertEqual([call.args for call in desktop.call_args_list], [("vitest", "run"), ("tsc", "--noEmit")])
            android.assert_called_once_with()
            privacy.assert_called_once_with([Path("candidate.apk").absolute()], None)
            version.assert_called_once_with()
            return exit_code, output.getvalue(), report.read_text(encoding="utf-8")

    def test_failed_and_skipped_checks_appear_in_table_and_report(self):
        statuses = ("passed", "failed (exit code 1)", "passed", "skipped (Gradle wrapper is missing)", "passed", "passed")
        exit_code, output, report = self.run_acceptance(statuses)
        self.assertEqual(exit_code, 1)
        table = (
            "| Check | Result |\n"
            "| --- | --- |\n"
            "| Python suite | passed |\n"
            "| Desktop Vitest | failed (exit code 1) |\n"
            "| Desktop TypeScript | passed |\n"
            "| Android unit tests | skipped (Gradle wrapper is missing) |\n"
            "| Release privacy scan | passed |\n"
            "| Version alignment | passed |\n"
        )
        self.assertEqual(output, table)
        self.assertEqual(report, "# Release candidate acceptance\n\n" + table)

    def test_skipped_check_alone_yields_unsuccessful_exit(self):
        exit_code, _, _ = self.run_acceptance(("passed",) * 5 + ("skipped (tool unavailable)",))
        self.assertEqual(exit_code, 1)

    def test_all_checks_passing_yields_successful_exit(self):
        exit_code, _, _ = self.run_acceptance(("passed",) * 6)
        self.assertEqual(exit_code, 0)
