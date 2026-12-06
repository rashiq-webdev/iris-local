import importlib.util
import json
import pathlib
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "live_stage_report", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "live_stage_report.py")
report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report)


def line(turn, metric, value):
    return json.dumps({"message": f"turn={turn} {metric}={value}", "level": "INFO", "name": "jarvis_live.timing"})


class StageReportTests(unittest.TestCase):
    def log(self):
        lines = []
        for turn, stt, total in (("aaaaaa11", 440, 1360), ("bbbbbb22", 5141, 9758)):
            lines += [line(turn, "speech_end_to_vad_end_ms", 320), line(turn, "stt_request_ms", stt),
                      line(turn, "stt_to_first_token_ms", 3281), line(turn, "first_token_to_first_audio_ms", 1016),
                      line(turn, "speech_end_to_first_frame_ms", total),
                      json.dumps({"message": f"turn={turn} event=first_audio_frame monotonic_s=1.5"}), "not json at all"]
        lines.append(line("cccccc33", "stt_request_ms", 90))  # a turn that never reached reply audio
        return lines

    def test_groups_by_turn_and_skips_unfinished_and_noise(self):
        table = report.rows(report.parse(self.log()))
        self.assertEqual([row["turn"] for row in table], ["aaaaaa", "bbbbbb"])
        self.assertEqual(table[1]["stt"], 5141)
        self.assertEqual(table[1]["total"], 9758)
        self.assertEqual(table[0]["brain"], 3281)

    def test_last_limits_rows_and_missing_stage_is_none(self):
        turns = report.parse([line("dddddd44", "speech_end_to_first_frame_ms", 800)])
        self.assertEqual(report.rows(turns)[0]["stt"], None)
        self.assertEqual(len(report.rows(report.parse(self.log()), last=1)), 1)

    def test_render_and_main_read_only_the_log(self):
        self.assertIn("5141", report.render(report.rows(report.parse(self.log()))))
        self.assertEqual(report.render([]), "No finished turns in the log.")
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "agent.log"
            path.write_text("\n".join(self.log()), encoding="utf-8")
            self.assertEqual(report.main(["--log", str(path), "--json"]), 0)
            self.assertEqual(report.main(["--log", str(pathlib.Path(folder) / "missing.log")]), 1)


if __name__ == "__main__":
    unittest.main()
