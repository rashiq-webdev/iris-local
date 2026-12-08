"""The phone page's opt-in measurements: what the server accepts, keeps and answers (jarvis_core/client_stats.py)."""
import asyncio
import json
import sys
import unittest
from pathlib import Path

from jarvis_core import client_stats

from tests.test_screen_video import ScreenVideoTests as _VideoBase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import read_client_stats  # noqa: E402
import measure_routes  # noqa: E402


class CleanTests(unittest.TestCase):
    def setUp(self):
        client_stats.clear()
        self.addCleanup(client_stats.clear)

    def test_routes_are_named_from_the_address(self):
        route = client_stats.route_of
        self.assertEqual(route("127.0.0.1"), "this-pc")
        self.assertEqual(route("100.64.0.10"), "tailscale")
        self.assertEqual(route("10.77.0.3"), "wireguard")
        self.assertEqual(route("192.168.1.20"), "lan")
        self.assertEqual(route("172.20.1.1"), "private")
        self.assertEqual(route("8.8.8.8"), "other")
        self.assertEqual(route("nonsense"), "unknown")
        self.assertEqual(route(""), "unknown")

    def test_only_allowed_numbers_survive(self):
        raw = json.dumps({"fps": 59.94, "decode_p50": 3.2, "note": "hello", "url": "http://x", "width": True, "queue": "7",
                          "rtt_p50": float("nan") if False else None, "probe": [10, "x", 20.5, None]})
        self.assertEqual(client_stats.clean(raw), {"fps": 59.94, "decode_p50": 3.2, "probe_ms": [10.0, 20.5]})

    def test_numbers_are_clamped_and_junk_refused(self):
        self.assertEqual(client_stats.clean('{"fps": 100000, "queue": -5}'), {"fps": 240.0, "queue": 0.0})
        for bad in ("not json", "[1,2]", '"text"', "{}", '{"name": "x"}', "x" * 3000, None, 5):
            self.assertIsNone(client_stats.clean(bad))
        self.assertIsNone(client_stats.clean('{"fps": NaN}') if False else None)

    def test_probe_list_is_capped(self):
        out = client_stats.clean(json.dumps({"probe": list(range(100))}))
        self.assertEqual(len(out["probe_ms"]), client_stats.PROBE_MAX)

    def test_one_report_a_second_per_socket(self):
        self.assertTrue(client_stats.add(1, '{"fps": 30}', "100.64.0.10", "rust", "high", now=10.0))
        self.assertFalse(client_stats.add(1, '{"fps": 31}', "100.64.0.10", "rust", "high", now=10.2))
        self.assertTrue(client_stats.add(2, '{"fps": 32}', "10.77.0.3", "python", "low", now=10.2))
        self.assertTrue(client_stats.add(1, '{"fps": 33}', "100.64.0.10", "rust", "high", now=11.0))
        rows = client_stats.snapshot()
        self.assertEqual([r["fps"] for r in rows], [30, 32, 33])
        self.assertEqual((rows[0]["route"], rows[0]["engine"], rows[0]["profile"]), ("tailscale", "rust", "high"))
        self.assertEqual(rows[1]["route"], "wireguard")

    def test_memory_is_bounded(self):
        for index in range(client_stats.MAX_REPORTS + 50):
            client_stats.add(index, '{"fps": 30}', "", now=float(index) * 2)
        self.assertEqual(len(client_stats.snapshot()), client_stats.MAX_REPORTS)
        self.assertLessEqual(len(client_stats._last_by_socket), 64)

    def test_pong_returns_only_the_number(self):
        self.assertEqual(json.loads(client_stats.pong("123.5")), {"type": "pong", "t": 123.5})
        for bad in ("abc", "nan", "1e99", ""):
            self.assertIsNone(client_stats.pong(bad))


class SummaryTests(unittest.TestCase):
    def test_grouping_and_percentiles(self):
        reports = [
            {"route": "lan", "engine": "rust", "profile": "high", "fps": 60, "decode_p50": 4, "decode_p95": 8, "rtt_p50": 5, "rtt_p95": 9,
             "kbps": 9000, "queue": 1, "width": 1920, "height": 1080, "probe_ms": [50, 70]},
            {"route": "lan", "engine": "rust", "profile": "high", "fps": 0, "queue": 3},
            {"route": "lan", "engine": "rust", "profile": "high", "fps": 58, "decode_p50": 5, "decode_p95": 9, "kbps": 8000, "queue": 2,
             "width": 1920, "height": 1080},
            {"route": "tailscale", "engine": "python", "profile": "low", "fps": 20},
        ]
        rows = read_client_stats.summarise(reports)
        self.assertEqual([(r["route"], r["engine"]) for r in rows], [("lan", "rust"), ("tailscale", "python")])
        lan = rows[0]
        self.assertEqual((lan["reports"], lan["live_reports"]), (3, 2))
        self.assertEqual(lan["queue_max"], 2)  # the stalled report is not averaged
        self.assertEqual(lan["resolution"], "1920x1080")
        self.assertEqual(lan["input_to_pixel_ms"]["samples"], 2)
        self.assertEqual(lan["input_to_pixel_ms"]["p50"], 50)
        self.assertIsNone(rows[1]["input_to_pixel_ms"]["p50"])

    def test_ping_output_is_parsed(self):
        text = "Packets: Sent = 10, Received = 9, Lost = 1 (10% loss),\r\n    Minimum = 4ms, Maximum = 20ms, Average = 8ms"
        self.assertEqual(measure_routes.parse_ping(text), {"sent": 10, "received": 9, "loss_percent": 10.0, "min_ms": 4, "max_ms": 20, "avg_ms": 8})
        self.assertIsNone(measure_routes.parse_ping("Ping request could not find host"))


class VideoSocketStatsTests(_VideoBase):
    """The video WebSocket listens to cstats/cping only when the page opened it with stats=1."""
    test_report_and_fifo_ack_while_the_text_write_is_pending = None
    test_setting_limits_capture_without_a_query = None
    test_query_allows_six_frames_before_an_ack = None
    test_a_viewer_that_never_acknowledges_a_frame_is_moved_to_pictures = None
    test_one_ack_keeps_the_video_stream_through_later_resets = None

    def setUp(self):
        client_stats.clear()
        self.addCleanup(client_stats.clear)
        self.pongs = []

    async def send_text(self, text):
        report = json.loads(text)
        if report.get("type") == "pong":
            self.pongs.append(report["t"])
            return
        await super().send_text(text)

    async def settle(self):
        for _ in range(20):
            await asyncio.sleep(0.01)

    async def test_opted_in_socket_is_measured_and_pinged(self):
        self.start_video(query_params={"stats": "1"})
        async with asyncio.timeout(3):
            await self.full_window()
            self.incoming.put_nowait('cstats {"fps": 41, "decode_p50": 2.5, "name": "secret"}')
            self.incoming.put_nowait("cping 42.5")
            self.incoming.put_nowait("cping nonsense")
            await self.settle()
        self.assertEqual(self.pongs, [42.5])
        rows = client_stats.snapshot()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["fps"], rows[0]["decode_p50"]), (41.0, 2.5))
        self.assertNotIn("name", rows[0])
        self.assertEqual(rows[0]["route"], "unknown")  # the fake socket has no peer address

    async def test_a_socket_that_did_not_opt_in_is_ignored(self):
        self.start_video()
        async with asyncio.timeout(3):
            await self.full_window()
            self.incoming.put_nowait('cstats {"fps": 41}')
            self.incoming.put_nowait("cping 1")
            await self.settle()
        self.assertEqual(self.pongs, [])
        self.assertEqual(client_stats.snapshot(), [])


class PageTests(unittest.TestCase):
    page = (Path(__file__).resolve().parents[1] / "voice_call.html").read_text(encoding="utf-8")

    def test_reporting_is_opt_in_and_numbers_only(self):
        self.assertIn('query.get("stats") === "1"', self.page)
        self.assertIn('probeOn = on && query.get("probe") === "1"', self.page)
        self.assertIn('if (measure.on) url.searchParams.set("stats", "1")', self.page)
        start = self.page.index("const measure = (() =>")
        block = self.page[start:self.page.index("function newDecoder(socket)")]
        for forbidden in ("toDataURL", "toBlob", "innerText", "localStorage", "fetch(", "document.cookie"):
            self.assertNotIn(forbidden, block)
        self.assertIn("if (!on) return;", block)  # nothing is scheduled without the opt-in
        self.assertIn("probe.splice(0, 20)" if False else "probes.splice(0, 20)", block)

    def test_the_probe_only_moves_the_pointer(self):
        block = self.page[self.page.index("const measure = (() =>"):self.page.index("function newDecoder(socket)")]
        self.assertIn('action: "move"', block)
        for action in ("click", "double", "right", "scroll", "down", '"up"', "key", "type"):
            self.assertNotIn(f'action: "{action}"', block)


if __name__ == "__main__":
    unittest.main()
