"""Brain roles: routing, privacy and consent, trust, context-budget math, loading rules, verifier, flag-off regression."""
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import brain_profiles, model_trust, runtime, state, strict_local
from jarvis_core.agent import orchestrator as orch
from tests.test_core import IsolatedState

MIB = 2**20
GIB = 2**30


def row(tag, size_gb, params, quant="Q4_K_M", caps=("completion", "tools"), **info):
    out = {"name": tag, "size": int(size_gb * 1e9), "digest": "d-" + tag,
           "details": {"family": "qwen35", "parameter_size": f"{params}B", "quantization_level": quant},
           "capabilities": list(caps)}
    if info:
        out["model_info"] = info
    return out


QWEN_ARCH = {"general.architecture": "qwen35", "qwen35.block_count": 32, "qwen35.attention.head_count": 16,
             "qwen35.attention.head_count_kv": 4, "qwen35.attention.key_length": 256,
             "qwen35.attention.value_length": 256, "qwen35.full_attention_interval": 4,
             "qwen35.context_length": 262144}
FULL = ("completion", "vision", "tools", "thinking")
INSTALLED = [row("qwen3.5:2b", 2.68, 1.9, "Q8_0", FULL, **QWEN_ARCH), row("qwen3.5:4b", 3.32, 4.2, caps=FULL, **QWEN_ARCH),
             row("qwen3.5:9b", 6.55, 9.0, caps=FULL, **QWEN_ARCH), row("dolphin-llama3:8b", 4.66, 8, "Q4_0", ("completion",))]
HW = {"vram_gb": 8, "ram_available_gb": 20}


class ContextBudgetMath(unittest.TestCase):
    def test_kv_bytes_use_the_architecture_and_hybrid_interval(self):
        info = orch.coerce_model(INSTALLED[1])
        # ceil(32/4)=8 attention layers * 4 kv heads * (256+256) * 2 bytes
        self.assertEqual(orch.kv_bytes_per_token(info), (8 * 4 * 512 * 2, "architecture"))
        self.assertEqual(orch.kv_bytes_per_token(info, "q8_0")[0], 8 * 4 * 512 * 1.0625)

    def test_unknown_architecture_uses_the_conservative_default(self):
        info = orch.ModelInfo("x:8b", 5 * GIB, 8.0)
        per_token, source = orch.kv_bytes_per_token(info)
        self.assertEqual(source, "default")
        self.assertEqual(per_token, 20 * 1024 * 8)  # 160 KiB per token for an 8B model

    def test_snap_down_to_allowed_context_sizes(self):
        self.assertEqual(orch.snap_context(10000), 8192)
        self.assertEqual(orch.snap_context(2048), 2048)
        self.assertIsNone(orch.snap_context(512))
        self.assertTrue(set(orch.CONTEXT_CHOICES) == set(brain_profiles.CONTEXT_CHOICES))

    def test_small_model_gets_a_large_context_and_the_formula_is_respected(self):
        info = orch.coerce_model(INSTALLED[1])
        b = orch.context_budget(info, 8192, 20000)
        avail = 8192 - 700
        fixed = info.size_bytes / MIB + 300 + 0.06 * info.size_bytes / MIB
        tokens = (avail - fixed) * 0.85 * MIB / (8 * 4 * 512 * 2)
        self.assertTrue(b.fits_vram and b.usable)
        self.assertEqual(b.num_ctx, orch.snap_context(min(tokens, 32768)))
        self.assertGreaterEqual(b.num_ctx, 16384)

    def test_default_kv_estimate_limits_a_big_model_more(self):
        info = orch.ModelInfo("big:9b", int(6.2e9), 9.0)  # no architecture known
        b = orch.context_budget(info, 8192, 20000)
        self.assertTrue(b.fits_vram)
        self.assertLessEqual(b.num_ctx, 4096)
        self.assertEqual(b.kv_source, "default")

    def test_kv_cache_quantisation_buys_context(self):
        info = orch.ModelInfo("big:9b", int(6.2e9), 9.0)
        f16 = orch.context_budget(info, 8192, 20000, kv_type="f16")
        q8 = orch.context_budget(info, 8192, 20000, kv_type="q8_0")
        self.assertGreater(q8.num_ctx, f16.num_ctx)

    def test_model_larger_than_vram_offloads_partially_when_ram_allows(self):
        info = orch.ModelInfo("huge:27b", int(16e9), 27.0, n_layers=64, n_kv_heads=8, key_len=128, value_len=128)
        b = orch.context_budget(info, 8192, 30000)
        self.assertFalse(b.fits_vram)
        self.assertTrue(b.usable)
        self.assertEqual(b.num_ctx, orch.MIN_CTX)
        self.assertTrue(0 <= b.num_gpu < 64)

    def test_not_usable_when_ram_cannot_hold_the_rest(self):
        info = orch.ModelInfo("huge:27b", int(16e9), 27.0, n_layers=64)
        b = orch.context_budget(info, 8192, 6000)
        self.assertFalse(b.usable)
        self.assertIsNone(b.num_ctx)

    def test_model_native_limit_caps_context(self):
        info = orch.ModelInfo("tiny:1b", int(0.5e9), 1.0, n_layers=8, n_kv_heads=1, key_len=64, value_len=64, max_ctx=8192)
        self.assertEqual(orch.context_budget(info, 8192, 20000).num_ctx, 8192)

    def test_unknown_memory_computes_nothing(self):
        b = orch.context_budget(orch.coerce_model(INSTALLED[1]), None, None)
        self.assertIsNone(b.num_ctx)
        self.assertFalse(b.usable)

    def test_memory_budget_reads_an_inventory_snapshot(self):
        hw = {"gpus": [{"dedicated_vram_gb": 8, "free_vram_gb": 6.5}], "primary_gpu": 0,
              "memory": {"available_gb": 12.0, "total_gb": 32}}
        self.assertEqual(orch.memory_budget(hw), (8192, 6.5 * 1024, 12288))


class LoadingRules(unittest.TestCase):
    def setUp(self):
        self.small = orch.coerce_model(INSTALLED[1])   # 3.3 GB
        self.big = orch.coerce_model(INSTALLED[2])     # 6.5 GB
        self.tiny = orch.coerce_model(INSTALLED[0])    # 2.7 GB

    def test_loading_a_different_big_model_unloads_the_resident_big_one(self):
        other = orch.ModelInfo("other:8b", int(5e9), 8.0)
        plan = orch.loading_plan(self.big, [other], 8192)
        self.assertEqual(plan.unload, ("other:8b",))

    def test_small_fast_model_stays_only_if_it_fits(self):
        tiny = orch.ModelInfo("tiny:0.8b", int(1.0e9), 0.8)
        self.assertEqual(orch.loading_plan(tiny, [self.small], 8192).keep, (self.small.tag,))
        plan = orch.loading_plan(self.big, [self.small], 8192)  # 6.5 GB + 3.3 GB cannot share 8 GB
        self.assertEqual(plan.unload, (self.small.tag,))

    def test_already_loaded_and_unknown_memory(self):
        self.assertEqual(orch.loading_plan(self.big, [self.big], 8192).unload, ())
        self.assertEqual(orch.loading_plan(self.big, [self.small], None).unload, (self.small.tag,))


class Routing(IsolatedState):
    def route(self, kind, prompt="hello", settings=None, **kw):
        return orch.route(kind, prompt, settings if settings is not None else {}, HW, INSTALLED, **kw)

    def test_fast_is_the_largest_small_resident_model(self):
        s = self.route("fast")
        self.assertEqual((s.role, s.model, s.engine, s.local), ("fast", "qwen3.5:4b", "ollama", True))
        self.assertEqual(s.options["keep_alive"], orch.KEEP_ALIVE_SMALL)
        self.assertIn("num_ctx", s.engine_kwargs())

    def test_chat_uses_the_everyday_model_and_deep_uses_thinking(self):
        self.assertEqual(self.route("chat").model, "qwen3.5:9b")
        deep = self.route("deep")
        self.assertEqual(deep.model, "qwen3.5:9b")
        self.assertTrue(deep.options["think"])
        self.assertEqual(deep.options["keep_alive"], orch.KEEP_ALIVE_BIG)

    def test_vision_needs_a_vision_model_and_never_picks_dolphin(self):
        self.assertIn(self.route("vision").model, {"qwen3.5:9b", "qwen3.5:4b", "qwen3.5:2b"})
        s = orch.route("vision", "x", {}, HW, [INSTALLED[3]])
        self.assertIsNone(s.model)
        self.assertEqual(s.engine, "none")

    def test_non_official_model_is_never_chosen_automatically_and_is_chat_only(self):
        only_dolphin = orch.route("chat", "hi", {}, HW, [INSTALLED[3]])
        self.assertIsNone(only_dolphin.model)
        self.assertEqual(model_trust.level("dolphin-llama3:8b", ""), model_trust.CHAT_ONLY)

    def test_pinned_community_model_is_used_chat_only_and_keeps_everything_local(self):
        pin = {"community_ollama_model": "dolphin-llama3:8b", "brain_external": "claude_code",
               "brain_external_consent": {"provider": "claude_code", "since": "2026-12-01"}}
        s = self.route("chat", settings=pin)
        self.assertEqual(s.model, "dolphin-llama3:8b")
        self.assertFalse(s.tools_allowed)
        c = self.route("coder", "write a python function", settings=pin)
        self.assertTrue(c.local)  # a pin never lets a request leave
        self.assertNotIn(c.engine, ("claude_code", "codex"))

    def test_unknown_task_kind_is_classified_from_the_prompt(self):
        self.assertEqual(self.route("whatever", "debug this python function").role, "coder")
        self.assertEqual(self.route("whatever", "tell me a joke").role, "chat")

    def test_user_profile_choice_is_respected(self):
        settings = {"active_brain_profile": "auto", "brain_profiles": {"deep": {"model": "qwen3.5:4b"}}}
        self.assertEqual(self.route("deep", settings=settings).model, "qwen3.5:4b")

    def test_tool_need_excludes_models_without_tool_support(self):
        s = orch.route("chat", "hi", {"community_ollama_model": "dolphin-llama3:8b"}, HW, INSTALLED, needs_tools=True)
        self.assertEqual(s.model, "dolphin-llama3:8b")  # the owner's pin is honoured ...
        self.assertTrue(s.warnings)                      # ... with a warning, and tools stay off
        self.assertFalse(s.tools_allowed)

    def test_selection_marks_what_make_engine_applies(self):
        s = self.route("deep")
        self.assertEqual(set(s.applied) - {"num_ctx", "keep_alive", "think"}, set())
        self.assertNotIn("num_gpu", s.engine_kwargs())

    def test_routing_failure_stays_local_and_chooses_nothing(self):
        with mock.patch.object(orch, "_route", side_effect=RuntimeError("boom")):
            s = self.route("coder")
        self.assertIsNone(s.model)
        self.assertEqual(s.engine, "none")

    def test_unload_list_is_filled_from_the_resident_models(self):
        resident = [orch.ModelInfo("qwen3.5:4b", int(3.32e9), 4.2)]
        s = self.route("deep", loaded=resident)
        self.assertEqual(s.unload, ("qwen3.5:4b",))

    def test_colibri_deep_brain_only_when_ready(self):
        with mock.patch("jarvis_core.models.deep_brain_ready", return_value=True):
            self.assertEqual(self.route("deep", settings={"deep_brain": "colibri"}).engine, "colibri")
        with mock.patch("jarvis_core.models.deep_brain_ready", return_value=False):
            self.assertEqual(self.route("deep", settings={"deep_brain": "colibri"}).engine, "ollama")


class ExternalAgentPrivacy(IsolatedState):
    CONSENT = {"brain_external": "codex", "brain_external_consent": {"provider": "codex", "since": "2026-12-18"}}

    def coder(self, prompt="write a python function that sorts a list", settings=None, **kw):
        return orch.route("coder", prompt, {**self.CONSENT, **(settings or {})}, HW, INSTALLED, **kw)

    def test_default_is_local_and_needs_no_paid_api(self):
        s = orch.route("coder", "write a python function", {}, HW, INSTALLED)
        self.assertTrue(s.local)
        self.assertEqual(s.engine, "ollama")

    def test_explicit_selection_plus_consent_routes_a_clean_coding_task_out(self):
        s = self.coder()
        self.assertEqual((s.engine, s.local, s.model), ("codex", False, None))

    def test_consent_for_another_provider_or_none_stays_local(self):
        for consent in ({}, {"provider": "claude_code", "since": "x"}, {"provider": "codex"}):
            s = self.coder(settings={"brain_external_consent": consent})
            self.assertTrue(s.local, consent)

    def test_not_selected_stays_local_even_with_consent(self):
        self.assertTrue(self.coder(settings={"brain_external": ""}).local)

    def test_private_hints_never_leave(self):
        for prompt in ("fix the bug where my password is stored in plain text", "refactor code that reads my files",
                       "write a function using this api key", "என் கோப்பு பற்றிய code"):
            self.assertTrue(runtime.PRIVATE_HINTS.search(prompt), prompt)
            s = self.coder(prompt=prompt)
            self.assertTrue(s.local, prompt)
            self.assertIn("private", s.reason)

    def test_private_context_flag_and_unsafe_tools_stay_local(self):
        self.assertTrue(self.coder(private_context=True).local)
        self.assertTrue(self.coder(tools=("read_file",)).local)
        self.assertNotIn("read_file", runtime.CLOUD_SAFE_TOOLS)
        self.assertFalse(self.coder(tools=("web_search",)).local)  # a CLOUD_SAFE tool alone does not block

    def test_strict_local_mode_blocks_it(self):
        s = self.coder(settings={"local_only_mode": True})
        self.assertTrue(s.local)
        self.assertEqual(strict_local.SENTENCE in s.reason, True)

    def test_a_pinned_local_model_blocks_it(self):
        self.assertTrue(self.coder(settings={"community_ollama_model": "dolphin-llama3:8b"}).local)

    def test_only_the_coder_role_can_go_external(self):
        for role in ("fast", "chat", "deep", "vision", "verifier"):
            s = orch.route(role, "plain request", dict(self.CONSENT), HW, INSTALLED)
            self.assertTrue(s.local, role)

    def test_garbage_settings_fail_closed(self):
        for settings in (None, "x", {"brain_external": ["codex"], "brain_external_consent": "yes"}):
            self.assertTrue(orch.route("coder", "write code", settings, HW, INSTALLED).local)


class VerifierRole(unittest.TestCase):
    def test_deterministic_checks_decide_without_a_model(self):
        calls = []
        ok = orch.verify_output('{"a": 1}', [{"kind": "json"}, {"kind": "json_keys", "value": ["a"]}],
                                lambda q, o: calls.append(q) or True)
        self.assertEqual((ok.passed, ok.decided_by), (True, "deterministic"))
        bad = orch.verify_output("not json", [{"kind": "json"}, {"kind": "judge", "question": "ok?"}],
                                 lambda q, o: calls.append(q) or True)
        self.assertEqual((bad.passed, bad.decided_by), (False, "deterministic"))
        self.assertEqual(calls, [])

    def test_model_asked_only_when_rules_cannot_decide(self):
        asked = []
        result = orch.verify_output("a summary", [{"kind": "nonempty"}, {"kind": "judge", "question": "faithful?"}],
                                    lambda q, o: asked.append(q) or True)
        self.assertEqual((result.passed, result.decided_by, asked), (True, "model", ["faithful?"]))
        no_model = orch.verify_output("a summary", [{"kind": "judge", "question": "faithful?"}])
        self.assertIsNone(no_model.passed)
        self.assertEqual(no_model.decided_by, "undecided")

    def test_other_rules_and_bad_checks(self):
        self.assertTrue(orch.verify_output("def f(): return 1", [{"kind": "python_syntax"}]).passed)
        self.assertFalse(orch.verify_output("def f(", [{"kind": "python_syntax"}]).passed)
        self.assertFalse(orch.verify_output("abc", [{"kind": "max_chars", "value": 2}]).passed)
        self.assertTrue(orch.verify_output("Answer: 42", [{"kind": "regex", "value": r"\b42\b"}]).passed)
        self.assertFalse(orch.verify_output("x", [{"kind": "nope"}]).passed)

    def test_verifier_route_is_deterministic_first(self):
        s = orch.route("verify", "check this", {}, HW, INSTALLED)
        self.assertEqual((s.role, s.engine, s.deterministic_first), ("verifier", "deterministic", True))
        self.assertEqual(s.model, "qwen3.5:4b")


class FlagOffRegression(IsolatedState):
    def test_flag_defaults_off_and_maybe_route_does_nothing(self):
        self.assertIs(state.DEFAULTS["brain_roles"], False)
        self.assertEqual(state.DEFAULTS["brain_external"], "")
        self.assertIsNone(orch.maybe_route("chat", "hi", {}, HW, INSTALLED))
        self.assertIsNone(orch.maybe_route("chat", "hi", {"brain_roles": False}, HW, INSTALLED))
        self.assertIsNotNone(orch.maybe_route("chat", "hi", {"brain_roles": True}, HW, INSTALLED))

    def test_existing_resolution_is_unchanged_by_the_new_settings(self):
        before = brain_profiles.resolve(prompt="hello")
        state.save_settings({"brain_roles": False, "brain_external": ""})
        after = brain_profiles.resolve(prompt="hello")
        self.assertEqual(before, after)

    def test_runtime_does_not_import_the_orchestrator(self):
        code = ("import sys; import jarvis_core.runtime, jarvis_core.models, jarvis_core.brain_profiles; "
                "sys.exit(1 if 'jarvis_core.agent.orchestrator' in sys.modules else 0)")
        root = Path(__file__).resolve().parents[1]
        done = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
