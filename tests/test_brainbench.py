"""Brain benchmark harness: rails, one-at-a-time, always-unload, scoring, sandbox and the report, all with fakes."""
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from jarvis_core.agent import brainbench as bb


class FakeMonitor:
    def __init__(self, free_ram=16000, gpu_used=800):
        self.free_ram, self.gpu_used, self.ollama_ram = free_ram, gpu_used, 500

    def ram_free_mb(self):
        return self.free_ram

    def gpu_used_mb(self):
        return self.gpu_used

    def ollama_ram_mb(self):
        return self.ollama_ram


class MemoryGrowthTests(unittest.TestCase):
    """The three local runs of 2026-12-21 ran out of memory and their records could not say which program took it."""

    def test_the_program_that_grew_is_named_at_the_lowest_free_memory(self):
        monitor = FakeMonitor(free_ram=9000)
        monitor.programs, monitor.reads = {"chrome.exe": {"ram": 900.0, "reserved": 1000.0, "n": 9}}, 0

        def programs_mb():
            monitor.reads += 1
            return {name: dict(entry) for name, entry in monitor.programs.items()}

        monitor.programs_mb = programs_mb
        watch = bb.Watch(monitor, on_abort=lambda: None)
        watch.sample()
        watch.sample()  # nothing changed: the process list is not read again
        self.assertEqual(monitor.reads, 1)
        monitor.programs["vmmemwsl"] = {"ram": 7000.0, "reserved": 7100.0, "n": 1}
        monitor.free_ram = 1100
        watch.sample()
        monitor.free_ram, monitor.programs = 9000, {}
        watch.sample()
        self.assertEqual(watch.memory_growth()[0], {"program": "vmmemwsl", "n": 1, "ram_mb": 7000, "grew_mb": 7000,
                                                    "reserved_mb": 7100, "reserved_grew_mb": 7100})
        self.assertTrue(watch.abort.is_set())

    def test_a_monitor_without_a_process_list_still_works(self):
        watch = bb.Watch(FakeMonitor(), on_abort=lambda: None)
        watch.sample()
        self.assertEqual(watch.memory_growth(), [])

    def test_the_real_list_has_this_process_and_no_paths(self):
        programs = bb.SystemMonitor().programs_mb()
        self.assertTrue(any(name.startswith("python") and entry["ram"] > 5 for name, entry in programs.items()), programs)
        self.assertFalse([name for name in programs if "\\" in name or "/users/" in name])


class FakeEngine:
    def __init__(self, rows, monitor=None, answers=None, fail_load=(), on_chat=None):
        self.rows, self.monitor, self.answers = rows, monitor, answers or {}
        self.fail_load, self.on_chat = set(fail_load), on_chat
        self.resident, self.events, self.max_resident, self.chat_calls = [], [], 0, 0

    def list_models(self):
        return self.rows

    def loaded(self):
        return [{"name": tag, "size": 4 * 2**30, "size_vram": 4 * 2**30, "context_length": 4096} for tag in self.resident]

    def load(self, tag, options):
        self.events.append(("load", tag))
        if tag in self.fail_load:
            raise RuntimeError("cannot load")
        self.resident.append(tag)
        self.max_resident = max(self.max_resident, len(self.resident))
        return 1.5

    def unload(self, tag):
        self.events.append(("unload", tag))
        if tag in self.resident:
            self.resident.remove(tag)

    def chat(self, tag, messages, options, *, tools=None, fmt=None, abort=None, timeout=1):
        self.chat_calls += 1
        if self.on_chat:
            self.on_chat(self, tag)
        if abort is not None and abort.is_set():
            return bb.ChatResult(aborted=True)
        prompt = messages[-1]["content"]
        text = self.answers.get(tag, lambda p, t: "391")(prompt, tools)
        calls = []
        if tools:
            calls = [{"name": "get_weather", "arguments": {"city": "Chennai"}}]
        return bb.ChatResult(text=text, tool_calls=calls, ttft_s=0.2, total_s=1.0, prompt_tokens=300, prompt_eval_s=0.1,
                             gen_tokens=100, gen_s=2.0)


def rows(*items):
    return [{"name": tag, "size": int(gb * 1e9), "details": {"parameter_size": f"{gb}B", "quantization_level": "Q4"},
             "capabilities": list(caps)} for tag, gb, caps in items]


def answer(prompt, tools):
    table = {"17 * 23": "391", "48 + 79": "127", "60 km/h": "150", "three words": "calm blue waves",
             "1 to 5": "1,2,3,4,5", "prime": "YES", "வணக்கம், நீங்கள்": "வணக்கம், நீங்கள் எப்படி இருக்கிறீர்கள்?",
             "quick brown fox": "The quick brown fox.", "Good morning": "காலை வணக்கம்", "தண்ணீர்": "Water",
             "is_palindrome": "```python\ndef is_palindrome(s):\n    t=[c.lower() for c in s if c.isalnum()]\n    return t==t[::-1]\n```",
             "fizzbuzz": "```python\ndef fizzbuzz(n):\n    return ['FizzBuzz' if i%15==0 else 'Fizz' if i%3==0 else 'Buzz' if i%5==0 else str(i) for i in range(1,n+1)]\n```",
             "Chennai right now": '{"tool": "get_weather", "arguments": {"city": "Chennai"}}',
             "Asha": '{"name": "Asha", "age": 31}'}
    for key, value in table.items():
        if key in prompt:
            return value
    return "?"


def runner(engine, monitor, **limits):
    return bb.Runner(engine, monitor, limits=bb.Limits(sample_every_s=0.01, runs=2, **limits), log=lambda *_: None,
                     unload_wait_s=0.2, sleep=lambda s: None)


class RailTests(unittest.TestCase):
    def test_models_run_one_at_a_time_smallest_first_and_are_always_unloaded(self):
        monitor = FakeMonitor()
        engine = FakeEngine(rows(("big", 6.5, ["tools"]), ("small", 2.0, ["tools"]), ("mid", 3.3, ["tools"])), monitor,
                            {t: answer for t in ("big", "small", "mid")})
        result = runner(engine, monitor).run()
        self.assertEqual([e["tag"] for e in result["models"]], ["small", "mid", "big"])
        self.assertEqual(engine.max_resident, 1)
        self.assertEqual(engine.resident, [])
        self.assertEqual(engine.events, [("load", "small"), ("unload", "small"), ("load", "mid"), ("unload", "mid"),
                                         ("load", "big"), ("unload", "big")])
        self.assertTrue(all(e["status"] == "ran" and e["unloaded"] for e in result["models"]))

    def test_low_free_ram_skips_records_and_stops_without_loading(self):
        monitor = FakeMonitor(free_ram=2400)
        engine = FakeEngine(rows(("a", 1, []), ("b", 2, [])), monitor)
        result = runner(engine, monitor).run()
        self.assertEqual(result["models"][0]["status"], "skipped: resources")
        self.assertIn("free RAM", result["models"][0]["reason"])
        self.assertTrue(result["models"][1]["status"].startswith("not run"))
        self.assertEqual(engine.events, [])
        self.assertTrue(result["stopped"])

    def test_exactly_the_minimum_free_ram_is_allowed(self):
        monitor = FakeMonitor(free_ram=2500)
        engine = FakeEngine(rows(("a", 1, [])), monitor)
        self.assertEqual(runner(engine, monitor).run()["models"][0]["status"], "ran")

    def test_gpu_busy_with_other_processes_skips(self):
        monitor = FakeMonitor(gpu_used=3000)
        engine = FakeEngine(rows(("a", 1, [])), monitor)
        entry = runner(engine, monitor).run()["models"][0]
        self.assertEqual(entry["status"], "skipped: resources")
        self.assertIn("GPU", entry["reason"])
        self.assertEqual(engine.events, [])

    def test_unreadable_ram_counts_as_busy(self):
        monitor = FakeMonitor(free_ram=None)
        engine = FakeEngine(rows(("a", 1, [])), monitor)
        self.assertEqual(runner(engine, monitor).run()["models"][0]["status"], "skipped: resources")

    def test_a_model_held_by_another_client_is_never_evicted(self):
        monitor = FakeMonitor()
        engine = FakeEngine(rows(("a", 1, [])), monitor)
        engine.resident = ["owners-model"]
        result = runner(engine, monitor).run()
        self.assertEqual(engine.events, [])
        self.assertEqual(engine.resident, ["owners-model"])
        self.assertEqual(result["models"][0]["status"], "skipped: resources")

    def test_ram_collapse_aborts_and_unloads(self):
        monitor = FakeMonitor()

        def squeeze(engine, tag):
            monitor.free_ram = 900
            time.sleep(0.15)

        engine = FakeEngine(rows(("a", 1, []), ("b", 2, [])), monitor, on_chat=squeeze)
        result = runner(engine, monitor).run()
        self.assertTrue(result["models"][0]["status"].startswith("aborted"))
        self.assertEqual(engine.resident, [])
        self.assertIn(("unload", "a"), engine.events)
        self.assertTrue(result["models"][1]["status"].startswith("not run"))  # the run stops after an abort
        self.assertLess(result["models"][0]["min_free_ram_mb"], bb.ABORT_FREE_RAM_MB)

    def test_unload_happens_after_a_crash_and_after_a_failed_load(self):
        monitor = FakeMonitor()

        def boom(engine, tag):
            raise RuntimeError("engine died")

        engine = FakeEngine(rows(("a", 1, [])), monitor, on_chat=boom)
        result = runner(engine, monitor).run()
        self.assertEqual(result["models"][0]["status"], "failed: error")
        self.assertIn("engine died", result["models"][0]["reason"])
        self.assertEqual(engine.resident, [])
        self.assertIn(("unload", "a"), engine.events)
        engine2 = FakeEngine(rows(("a", 1, []), ("b", 2, [])), monitor, fail_load=["a"])
        result = runner(engine2, monitor).run()
        self.assertEqual(result["models"][0]["status"], "failed: load")
        self.assertIn(("unload", "a"), engine2.events)
        self.assertEqual(engine2.resident, [])

    def test_global_time_limit_stops_the_run(self):
        monitor = FakeMonitor()
        now = [0.0]
        engine = FakeEngine(rows(("a", 1, []), ("b", 2, [])), monitor,
                            on_chat=lambda e, t: now.__setitem__(0, now[0] + 100))
        r = bb.Runner(engine, monitor, limits=bb.Limits(global_limit_s=150, runs=2, sample_every_s=0.01),
                      clock=lambda: now[0], log=lambda *_: None, unload_wait_s=0.2, sleep=lambda s: None)
        result = r.run()
        self.assertTrue(result["models"][0]["status"].startswith("stopped"))
        self.assertTrue(result["models"][1]["status"].startswith("not run"))
        self.assertEqual(engine.resident, [])

    def test_unrunnable_entries_and_cloud_rows_are_ignored(self):
        monitor = FakeMonitor()
        listing = rows(("a", 1, [])) + [{"name": "ghost", "size": 0}, {"name": "remote", "size": 5, "remote_host": "x"}]
        engine = FakeEngine(listing, monitor)
        self.assertEqual([e["tag"] for e in runner(engine, monitor).run()["models"]], ["a"])

    def test_only_filter(self):
        monitor = FakeMonitor()
        engine = FakeEngine(rows(("a", 1, []), ("b", 2, [])), monitor)
        self.assertEqual([e["tag"] for e in runner(engine, monitor).run(only={"b"})["models"]], ["b"])


class MeasurementTests(unittest.TestCase):
    def run_one(self, caps=("tools",)):
        monitor = FakeMonitor()
        engine = FakeEngine(rows(("m", 3.3, list(caps))), monitor, {"m": answer})
        return runner(engine, monitor).run()["models"][0]

    def test_speed_numbers_come_from_the_engine_counters(self):
        entry = self.run_one()
        self.assertEqual(entry["speed"]["gen_tps_median"], 50.0)
        self.assertEqual(entry["speed"]["prompt_tps_median"], 3000.0)
        self.assertEqual(entry["speed"]["ttft_s_median"], 0.2)
        self.assertEqual(entry["load_seconds"], 1.5)
        self.assertEqual(entry["gpu_offload_pct"], 100.0)
        self.assertEqual(entry["peak_gpu_delta_mb"], 0)
        self.assertEqual(entry["peak_ollama_ram_mb"], 500)

    def test_a_perfect_model_scores_one_and_probes_have_multiple_runs(self):
        entry = self.run_one()
        self.assertEqual(bb.summarise(entry)["overall"], 1.0)
        self.assertTrue(all(p["runs"] == 2 for p in entry["probes"].values() if p["status"] == "ran"))
        self.assertGreaterEqual(len(entry["probes"]), 14)

    def test_no_tool_capability_is_unsupported_not_failed(self):
        entry = self.run_one(caps=())
        self.assertEqual(entry["probes"]["tool_native_weather"]["status"], "unsupported")
        self.assertEqual(bb.summarise(entry)["overall"], 1.0)

    def test_wrong_answers_lower_the_score(self):
        monitor = FakeMonitor()
        engine = FakeEngine(rows(("m", 3.3, [])), monitor, {"m": lambda p, t: "no idea"})
        entry = runner(engine, monitor).run()["models"][0]
        self.assertEqual(bb.summarise(entry)["overall"], 0.0)


class ProbeCheckTests(unittest.TestCase):
    def probe(self, pid):
        return next(p for p in bb.PROBES if p.id == pid)

    def check(self, pid, text, calls=None):
        p = self.probe(pid)
        return bool(p.check(bb.ChatResult(text=text, tool_calls=calls or []), p))

    def test_exact_checks(self):
        self.assertTrue(self.check("arith_product", "391"))
        self.assertTrue(self.check("arith_product", "The answer is 391."))
        self.assertFalse(self.check("arith_product", "392"))
        self.assertTrue(self.check("arith_product", "<think>x 5</think>391"))
        self.assertFalse(self.check("format_three_words", "Calm blue waves"))
        self.assertFalse(self.check("format_three_words", "calm waves"))
        self.assertTrue(self.check("format_yes_no", "yes".upper() + "."))
        self.assertFalse(self.check("lang_ta_to_en", "Water is wet"))
        self.assertFalse(self.check("tool_json_weather", '{"tool": "get_weather", "arguments": {"city": "Delhi"}}'))
        self.assertTrue(self.check("tool_native_weather", "", [{"name": "get_weather", "arguments": '{"city": "chennai"}'}]))

    def test_code_probe_runs_the_tests(self):
        good = "```python\ndef is_palindrome(s):\n    t=[c.lower() for c in s if c.isalnum()]\n    return t==t[::-1]\n```"
        bad = "```python\ndef is_palindrome(s):\n    return s == s[::-1]\n```"
        self.assertTrue(self.check("code_palindrome", good))
        self.assertFalse(self.check("code_palindrome", bad))
        self.assertFalse(self.check("code_palindrome", "no code here"))

    def test_sandbox_rejects_dangerous_code_and_times_out(self):
        for src in ("import os\ndef f(): return os.getcwd()", "def f(): return open('x').read()",
                    "def f(): return eval('1')", "import subprocess", "def f(): return ().__class__"):
            ok, why = bb.run_code_tests(src, "assert True")
            self.assertFalse(ok, src)
            self.assertTrue(why.startswith("rejected"), why)
        ok, why = bb.run_code_tests("def f():\n    while True: pass", "f()", timeout=1)
        self.assertEqual((ok, why), (False, "timeout"))
        self.assertTrue(bb.run_code_tests("import math\ndef f(): return math.pi", "assert f() > 3")[0])

    def test_sandbox_runs_in_a_throwaway_directory(self):
        with tempfile.TemporaryDirectory() as root:
            bb.run_code_tests("x = 1", "assert x == 1", sandbox_root=root)
            self.assertEqual(list(Path(root).iterdir()), [])


class ReportTests(unittest.TestCase):
    def result(self):
        def entry(tag, tps, quality, gpu=100.0):
            probes = {"a": {"category": "tool_json", "status": "ran", "passed": 3, "runs": 3},
                      "r": {"category": "reasoning", "status": "ran", "passed": int(3 * quality), "runs": 3},
                      "c": {"category": "coding", "status": "ran", "passed": int(3 * quality), "runs": 3}}
            return {"tag": tag, "status": "ran", "size_gb": 3.0, "speed": {"gen_tps_median": tps, "ttft_s_median": 0.3,
                    "prompt_tps_median": 900.0}, "gpu_offload_pct": gpu, "peak_gpu_delta_mb": 4000, "probes": probes,
                    "load_seconds": 2.0, "peak_ollama_ram_mb": 900, "min_free_ram_mb": 5000}

        meta = {"date": "2026-12-18", "commit": "abc", "gpu": "RTX", "gpu_total_mb": 8188, "driver": "1", "ram_total_mb": 32000,
                "ram_free_at_start_mb": 9000, "cpu": "cpu", "ollama_version": "0.40", "ollama_url": "u", "num_ctx": 4096,
                "limits": {"min_free_ram_mb": 2500, "abort_free_ram_mb": 1200, "max_other_gpu_mb": 3000, "runs": 3},
                "file": "brainbench-2026-12-18.json", "real_run": True}
        return {"meta": meta, "stopped": "", "models": [entry("fastone", 90.0, 0.67), entry("deepone", 30.0, 1.0),
                {"tag": "skipped1", "status": "skipped: resources", "reason": "free RAM 2000 MiB < 2500 MiB"}]}

    def test_recommendations_cite_measured_models_only(self):
        rows = {role: (model, why) for role, model, why in bb.recommendations(self.result())}
        self.assertEqual(rows["fast"][0], "fastone")
        self.assertEqual(rows["chat"][0], "deepone")
        self.assertEqual(rows["deep"][0], "deepone")
        self.assertEqual(rows["vision"][0], "not measured")
        self.assertIn("90.0 tok/s", rows["fast"][1])
        self.assertNotIn("skipped1", json.dumps(rows))

    def test_nothing_measured_means_nothing_recommended(self):
        res = {"meta": self.result()["meta"], "models": [{"tag": "x", "status": "skipped: resources"}], "stopped": "s"}
        self.assertTrue(all(model == "not measured" for _, model, _ in bb.recommendations(res)))

    def test_markdown_table_and_unmeasured_settings_are_labelled(self):
        md = bb.render_markdown(self.result())
        self.assertIn("| fastone | ran |", md)
        self.assertIn("skipped: resources (free RAM 2000 MiB < 2500 MiB)", md)
        self.assertIn("NOT measured", md)
        self.assertIn("OLLAMA_KV_CACHE_TYPE", md)

    def test_results_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            first = bb.write_results(self.result(), d, date="2026-12-18")
            second = bb.write_results(self.result(), d, date="2026-12-18")
            self.assertNotEqual(first, second)
            self.assertEqual(json.loads(first.read_text(encoding="utf-8"))["meta"]["real_run"], True)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.end_headers()
        chunks = [{"message": {"content": "He"}}, {"message": {"content": "llo"}},
                  {"message": {"content": ""}, "done": True, "prompt_eval_count": 50, "prompt_eval_duration": 5 * 10**8,
                   "eval_count": 20, "eval_duration": 10**9, "load_duration": 2 * 10**9}]
        for chunk in chunks:
            self.wfile.write((json.dumps(chunk) + "\n").encode())
            self.wfile.flush()


class OllamaEngineTests(unittest.TestCase):
    def test_streaming_parse_reads_ollama_counters(self):
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            engine = bb.OllamaEngine(f"http://127.0.0.1:{server.server_port}")
            result = engine.chat("m", [{"role": "user", "content": "x"}], {})
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(result.text, "Hello")
        self.assertEqual((result.prompt_tokens, result.gen_tokens), (50, 20))
        self.assertEqual(bb._rate(result.gen_tokens, result.gen_s), 20.0)
        self.assertEqual(bb._rate(result.prompt_tokens, result.prompt_eval_s), 100.0)
        self.assertEqual(result.load_s, 2.0)
        self.assertIsNotNone(result.ttft_s)
        self.assertEqual(result.error, "")


if __name__ == "__main__":
    unittest.main()
