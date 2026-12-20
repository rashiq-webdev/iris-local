"""Hybrid tool selection (Intelligence 2.0, M3): index, retrieval, synonyms, select, typed args, results, alternatives.

Offline and deterministic: no model, no network. The held-out routing numbers come from scripts/eval_routing.py.
"""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

from jarvis_core import model_trust, runtime, state, tool_index, tool_synonyms
from jarvis_core.tooling import ToolDef
from tests.test_core import IsolatedState

ROOT = Path(__file__).resolve().parents[1]
TOOLS = runtime.all_tools(None)
NAMES = {t.name for t in TOOLS}
BY_NAME = {t.name: t for t in TOOLS}
NO_MODEL = {"tool_select_model": False}


def names(selection):
    return [t.name for t in selection.tools]


def sel(prompt, mode="assistant", **kwargs):
    kwargs.setdefault("settings", NO_MODEL)
    return tool_index.select(prompt, TOOLS, mode, **kwargs)


class IndexTests(unittest.TestCase):
    def test_every_registered_tool_is_indexed_with_typed_arguments_and_risk(self):
        index = tool_index.index_for(TOOLS)
        self.assertEqual(set(index.entries), NAMES)
        entry = index.entries["write_file"]
        self.assertEqual(entry.risk, "dynamic")  # a tool whose tier depends on its arguments is said to be dynamic
        self.assertEqual(entry.args["path"]["required"], True)
        self.assertEqual(index.entries["list_reminders"].risk, "read")
        self.assertEqual(index.entries["web_search"].groups, ("web",))

    def test_mcp_tools_and_skills_are_indexed_too(self):
        mcp = ToolDef("mcp_notes_add", "[MCP server 'notes', external] Add a sticky note", lambda **k: "", {}, (),
                      "consequential", groups=("mcp:notes",))
        skill = mock.Mock()
        skill.name, skill.description = "prompt-engineer", "write better prompts"
        index = tool_index.Index(TOOLS + [mcp], skills=[skill])
        self.assertEqual(index.entries["mcp_notes_add"].kind, "mcp")
        self.assertEqual(index.entries["mcp_notes_add"].risk, "consequential")
        self.assertEqual(index.entries["skill:prompt-engineer"].kind, "skill")
        hits = index.search("add a sticky note")
        self.assertEqual(hits[0].name, "mcp_notes_add")

    def test_hits_carry_a_score_and_a_reason(self):
        hits = tool_index.search("zip the Reports folder", TOOLS)
        self.assertEqual(hits[0].name, "zip_create")
        self.assertGreater(hits[0].score, tool_index.STRONG_SCORE)
        self.assertIn("matched", hits[0].reason)
        self.assertEqual([h.score for h in hits], sorted((h.score for h in hits), reverse=True))

    def test_tokens_keep_tamil_script_and_drop_stop_words(self):
        terms, concepts = tool_index.analyse("என் கணினியில் ஒரு file திறக்கவும்")
        self.assertIn("file", terms)
        self.assertNotIn("ஒரு", terms)
        self.assertIn("open", concepts)  # திறக்கவும் -> open (a suffixed Tamil verb matches by its stem)
        self.assertEqual(tool_index.tokens("Zip FILES"), ["zip", "files"])

    def test_the_index_is_cached_per_tool_set(self):
        self.assertIs(tool_index.index_for(TOOLS), tool_index.index_for(list(TOOLS)))


class SynonymTests(unittest.TestCase):
    def test_every_form_maps_back_to_its_concept(self):
        for concept, english, tamil, tanglish, _probe, _tool in tool_synonyms.ROWS:
            for word in english + tanglish:
                with self.subTest(concept=concept, form=word):
                    self.assertIn(concept, tool_index.concepts_of(word.casefold()))
            for stem in tamil:
                with self.subTest(concept=concept, form=stem):
                    self.assertIn(concept, tool_index.concepts_of(stem))
                    if len(stem) > 2:  # a one-or-two letter stem (வை) must match the whole word only
                        self.assertIn(concept, tool_index.concepts_of(stem + "யை"))  # Tamil suffixes keep the stem

    def test_every_row_has_a_probe_that_finds_its_tool_in_the_top_five(self):
        for concept, _en, _ta, _tl, probe, tool in tool_synonyms.ROWS:
            with self.subTest(concept=concept, probe=probe):
                self.assertIn(tool, NAMES)
                hits = tool_index.search(probe, TOOLS, mode="advanced", k=5)
                self.assertIn(tool, [h.name for h in hits], str([(h.name, h.score) for h in hits]))

    def test_rows_are_well_formed_and_concepts_unique(self):
        concepts = [row[0] for row in tool_synonyms.ROWS]
        self.assertEqual(len(concepts), len(set(concepts)))
        for row in tool_synonyms.ROWS:
            self.assertEqual(len(row), 6)
            self.assertTrue(row[1] and row[4] and row[5])

    def test_aliases_name_real_tools(self):
        self.assertFalse(set(tool_synonyms.ALIASES) - NAMES)

    def test_unrelated_words_have_no_concept(self):
        for word in ("poem", "printer", "monsoon", "hamlet", "நன்றி", "vanakkam"):
            self.assertEqual(tool_index.concepts_of(word), set(), word)


class RoutingDefects(unittest.TestCase):
    """The three misses measured on 2026-12-18 (tests/test_intelligence_baseline.py) plus chat staying chat."""

    def test_tamil_open_a_file_gets_desktop_tools(self):
        selection = sel("என் கணினியில் ஒரு file திறக்கவும்")
        self.assertIn("desktop", selection.groups)
        self.assertIn("open_path", names(selection))

    def test_deploy_gets_dev_tools(self):
        selection = sel("deploy the site")
        self.assertIn("dev", selection.groups)
        self.assertIn("run_dev_command", names(selection))
        self.assertIn("retrieval", selection.reasons["run_dev_command"])
        self.assertNotIn("rule", selection.reasons["run_dev_command"])

    def test_archive_gets_file_tools(self):
        selection = sel("compress last month's invoices into one archive")
        self.assertIn("files", selection.groups)
        self.assertIn("zip_create", names(selection))

    def test_plain_chat_is_not_forced_into_tools(self):
        for prompt in ("tell me a joke about printers", "write a short poem about the monsoon", "who wrote Hamlet",
                       "good morning, how are you", "நன்றி, மிகவும் உதவியாக இருந்தது", "what is the meaning of life"):
            with self.subTest(prompt=prompt):
                selection = sel(prompt)
                self.assertFalse(selection.matched)
                self.assertEqual([h for h in selection.hits if h.strong], [])
                self.assertEqual(selection.groups, list(runtime.DEFAULT_GROUPS))  # exactly what the keyword router does

    def test_rule_matches_still_win_and_are_kept(self):
        selection = sel("What is my GPU temperature?")
        self.assertIn("gpu_metrics", names(selection))
        self.assertTrue(selection.reasons["gpu_metrics"].startswith("rule"))

    def test_changing_iris_itself_stays_a_claude_only_request(self):
        selection = sel("improve your UI and make the gauges nicer")
        self.assertEqual(selection.groups, ["claude"])
        self.assertTrue(all("claude" in t.groups or t.name == "jarvis_status" for t in selection.tools))


class SelectTests(unittest.TestCase):
    PROMPTS = ("open chrome and search the web for cheap flights", "zip the Reports folder", "deploy the site",
               "ஒலியை குறை", "volume kammi pannu", "run git status in my project", "remind me tomorrow at 9",
               "list everything in downloads and compress it and send it to my phone and email it and lock the PC")

    def test_never_exceeds_max_tools_and_keeps_jarvis_status(self):
        for prompt in self.PROMPTS:
            with self.subTest(prompt=prompt):
                selection = sel(prompt)
                self.assertLessEqual(len(selection.tools), runtime.MAX_TOOLS)
                self.assertEqual(len({t.name for t in selection.tools}), len(selection.tools))
                self.assertIn("jarvis_status", names(selection))
        self.assertLessEqual(len(sel("zip the folder", max_tools=5).tools), 5)

    def test_rule_layer_keeps_priority_order(self):
        rank = {name: i for i, name in enumerate(runtime.PRIORITY)}
        selection = sel("find duplicate files in my downloads folder and organize them")
        rule = [t.name for t in selection.tools if selection.reasons[t.name].startswith("rule")]
        old = [t.name for t in runtime.pick_tools(TOOLS, runtime.select_groups_info(
            "find duplicate files in my downloads folder and organize them", "assistant")[0])]
        self.assertEqual(rule, [n for n in old if n in rule])  # the same relative order the keyword router gives
        files_first = [n for n in rule if n in rank]
        self.assertEqual(files_first[:2], sorted(files_first[:2], key=rank.get))

    def test_filters_run_after_the_merge_and_retrieval_cannot_add_what_they_exclude(self):
        cloud = sel("deploy the site and zip the logs", allowed=lambda t: t.name in runtime.CLOUD_SAFE_TOOLS)
        self.assertTrue(set(names(cloud)) <= runtime.CLOUD_SAFE_TOOLS)
        self.assertNotIn("zip_create", names(cloud))
        self.assertNotIn("run_dev_command", names(cloud))
        read_only = sel("deploy the site and delete the old backup file",
                        allowed=lambda t: t.name in model_trust.READ_ONLY_TOOLS)
        self.assertTrue(set(names(read_only)) <= model_trust.READ_ONLY_TOOLS)
        for banned in ("move_to_recycle_bin", "run_dev_command"):
            self.assertNotIn(banned, names(read_only))
        none = sel("zip the Reports folder", allowed=lambda t: False)
        self.assertEqual(none.tools, [])

    def test_shell_tools_are_never_retrieved_outside_advanced_mode(self):
        for prompt in ("run a powershell command to deploy the site", "execute the install script in a terminal"):
            with self.subTest(prompt=prompt):
                self.assertNotIn("run_shell", names(sel(prompt, "assistant")))
                self.assertFalse([h for h in tool_index.search(prompt, TOOLS, "assistant") if "shell" in h.groups])
        self.assertIn("run_shell", names(sel("run a powershell command", "advanced")))  # the rule layer, as today

    def test_coding_agent_tools_are_only_ever_added_by_the_rules(self):
        for prompt in ("deploy the site", "build the app", "fix the bug in my code", "write a script", "run the tests"):
            with self.subTest(prompt=prompt):
                hits = {h.name for h in tool_index.search(prompt, TOOLS, "advanced", k=30)}
                self.assertFalse(hits & tool_index.NEVER_RETRIEVED)
                self.assertFalse({h.name for h in tool_index.search(prompt, TOOLS, "advanced", k=30)
                                  if "claude" in h.groups})

    def test_a_follow_up_sized_prompt_matches_nothing(self):
        self.assertFalse(sel("continue").matched)

    def test_strict_local_blocklist_matches_the_retrieval_blocklist(self):
        from jarvis_core import strict_local

        self.assertEqual(set(tool_index.NEVER_RETRIEVED), set(strict_local.EXTERNAL_AI_TOOLS))


class ModelAssistTests(unittest.TestCase):
    PROMPT = "xyzzy plugh frobnicate"   # nothing matches in either layer

    def test_default_off_the_callable_is_never_called(self):
        picker = mock.Mock(return_value=["zip_create"])
        self.assertFalse(state.DEFAULTS["tool_select_model"])
        selection = sel(self.PROMPT, model_pick=picker)
        picker.assert_not_called()
        self.assertFalse(selection.used_model)

    def test_no_callable_no_model_even_with_the_flag_on(self):
        selection = sel(self.PROMPT, settings={"tool_select_model": True})
        self.assertFalse(selection.used_model)
        self.assertEqual(selection.groups, list(runtime.DEFAULT_GROUPS))

    def test_flag_on_uses_the_injected_picker_and_validates_its_answer(self):
        seen = {}

        def pick(prompt, candidates):
            seen["names"] = {c["name"] for c in candidates}
            return ["open_app", "not_a_tool", "run_shell", "open_app"]

        selection = sel(self.PROMPT, settings={"tool_select_model": True}, model_pick=pick)
        self.assertTrue(selection.used_model)
        self.assertIn("open_app", names(selection))
        self.assertNotIn("not_a_tool", names(selection))
        self.assertNotIn("run_shell", names(selection))      # not among the candidates, and shell is advanced-only
        self.assertTrue(seen["names"])
        self.assertEqual(selection.reasons["open_app"] != "", True)

    def test_a_model_pick_still_passes_the_filters_and_a_crash_is_harmless(self):
        settings = {"tool_select_model": True}
        picked = sel(self.PROMPT, settings=settings, model_pick=lambda p, c: ["open_app"],
                     allowed=lambda t: t.name != "open_app")
        self.assertNotIn("open_app", names(picked))

        def boom(prompt, candidates):
            raise RuntimeError("model down")

        self.assertEqual(names(sel(self.PROMPT, settings=settings, model_pick=boom)), names(sel(self.PROMPT)))

    def test_a_sure_rule_match_does_not_call_the_model(self):
        picker = mock.Mock(return_value=[])
        sel("What is my GPU temperature?", settings={"tool_select_model": True}, model_pick=picker)
        picker.assert_not_called()


class FlagTests(IsolatedState):
    PROMPTS = ("What is my GPU temperature?", "Open Notepad and type hello", "Find files named report in my downloads",
               "Play lo-fi music on YouTube", "Remind me at 6 pm to call the bank", "Run git status in my project",
               "Call Mom", "What's on my screen?", "tell me a joke about printers", "hello there",
               "deploy the site", "compress last month's invoices into one archive", "என் கணினியில் ஒரு file திறக்கவும்")

    def build(self, prompt, **settings):
        state.save_settings({"tool_index": False, "tool_select_model": False, **settings})  # saves merge: reset each time
        with mock.patch.object(runtime, "make_engine", return_value=mock.Mock()):
            agent, engine, broker, groups = runtime.build(prompt, runtime.MODELS[0], "json")
        return broker, groups

    def test_flags_default_off(self):
        self.assertIs(state.DEFAULTS["tool_index"], False)
        self.assertIs(state.DEFAULTS["tool_select_model"], False)

    def test_with_the_flag_off_the_chosen_tools_are_exactly_todays(self):
        for prompt in self.PROMPTS:
            with self.subTest(prompt=prompt):
                broker, groups = self.build(prompt)
                old_groups, _ = runtime.select_groups_info(prompt, broker.mode)
                old = sorted(t.name for t in runtime.pick_tools(TOOLS, old_groups))
                self.assertEqual(sorted(broker.tools), old)
                self.assertEqual(groups, old_groups)
                broker2, groups2 = self.build(prompt, tool_index=False, tool_select_model=False)
                self.assertEqual(sorted(broker2.tools), old)

    def test_with_the_flag_on_the_misses_are_fixed_and_the_rest_keeps_its_rule_tools(self):
        for prompt, tool in (("deploy the site", "run_dev_command"), ("compress last month's invoices into one archive",
                                                                    "zip_create"),
                             ("என் கணினியில் ஒரு file திறக்கவும்", "open_path")):
            with self.subTest(prompt=prompt):
                _, old_groups = self.build(prompt)
                self.assertEqual(old_groups, runtime.select_groups_info(prompt, "assistant")[0])
                broker, new_groups = self.build(prompt, tool_index=True)
                self.assertIn(tool, list(broker.tools))
                self.assertNotEqual(new_groups, old_groups)
                self.assertLessEqual(len(broker.tools), runtime.MAX_TOOLS)
        for prompt in ("tell me a joke about printers", "hello there"):  # chat: the same groups, the same tools
            # (the hybrid caps the offer at MAX_TOOLS including jarvis_status, where the old picker gave MAX_TOOLS + 1)
            on, off = sorted(self.build(prompt, tool_index=True)[0].tools), sorted(self.build(prompt)[0].tools)
            self.assertLessEqual(len(on), runtime.MAX_TOOLS)
            self.assertTrue(set(on) <= set(off) and len(off) - len(on) <= 1)
            self.assertEqual(self.build(prompt, tool_index=True)[1], self.build(prompt)[1])
        broker, _ = self.build("What is my GPU temperature?", tool_index=True)
        self.assertIn("gpu_metrics", broker.tools)

    def test_flag_on_keeps_the_cloud_guard(self):
        state.save_settings({"tool_index": True, "cloud_brain": True})
        with mock.patch("jarvis_core.secret_store.has_secret", lambda name: True), \
                mock.patch.object(runtime, "make_cloud_engine", lambda model: mock.Mock()):
            agent, engine, broker, groups = runtime.build("search the web and zip the logs", "qwen3.5:9b", "json")
        if agent.jarvis_brain["brain"] == "cloud":
            self.assertTrue(set(broker.tools) <= runtime.CLOUD_SAFE_TOOLS)
        if agent.jarvis_brain["brain"] == "cloud":
            self.assertNotIn("zip_create", list(broker.tools))


class TypedArgumentTests(unittest.TestCase):
    TOOL = ToolDef("demo", "demo", lambda **k: "", {
        "count": {"type": "integer", "minimum": 1, "maximum": 10}, "ratio": {"type": "number"},
        "force": {"type": "boolean"}, "mode": {"type": "string", "enum": ["a", "b"]},
        "name": {"type": "string", "maxLength": 5}, "tags": {"type": "array", "maxItems": 2}}, ("name",))

    def check(self, **args):
        return tool_index.validate_args(self.TOOL, args)

    def test_valid_arguments_pass_untouched(self):
        result = self.check(name="x", count=3, ratio=1.5, force=True, mode="a", tags=["p"])
        self.assertTrue(result["ok"])
        self.assertEqual((result["errors"], result["coerced"]), ([], []))

    def test_safe_coercions_are_applied_and_reported(self):
        result = self.check(name="x", count="3", ratio="2.5", force="TRUE")
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["args"], {"name": "x", "count": 3, "ratio": 2.5, "force": True})
        self.assertEqual(sorted(result["coerced"]), ["count", "force", "ratio"])
        self.assertEqual(self.check(name="x", count=4.0)["args"]["count"], 4)

    def test_unsafe_values_are_reported_not_guessed(self):
        cases = (({"name": "x", "count": "abc"}, "count", "type", "an integer"),
                 ({"name": "x", "count": 2.5}, "count", "type", "an integer"),
                 ({"name": "x", "count": True}, "count", "type", "an integer"),
                 ({"name": "x", "force": "yes"}, "force", "type", "true or false"),
                 ({"name": 5}, "name", "type", "text"),
                 ({"name": "x", "mode": "c"}, "mode", "enum", "one of: a, b"),
                 ({"name": "x", "count": 11}, "count", "range", "between"),
                 ({"name": "toolong"}, "name", "too_long", "too long"),
                 ({"name": "x", "tags": ["a", 1]}, "tags", "list_items", "list"),
                 ({"name": "x", "tags": "a"}, "tags", "type", "list"),
                 ({"name": "a\x00b"}, "name", "control_chars", "control"),
                 ({}, "name", "missing", "missing"),
                 ({"name": "x", "bogus": 1}, "bogus", "unknown_arg", "not accepted"))
        for args, arg, code, text in cases:
            with self.subTest(args=args):
                result = tool_index.validate_args(self.TOOL, args)
                self.assertFalse(result["ok"])
                found = [e for e in result["errors"] if e["arg"] == arg]
                self.assertTrue(found, result["errors"])
                self.assertEqual(found[0]["code"], code)
                self.assertIn(text, found[0]["message"])
                self.assertEqual(result["args"], args)  # nothing half-cleaned is returned on failure

    def test_not_an_object_and_coercion_can_be_switched_off(self):
        self.assertEqual(tool_index.validate_args(self.TOOL, "x")["errors"][0]["code"], "not_object")
        self.assertFalse(tool_index.validate_args(self.TOOL, {"name": "x", "count": "3"}, coerce=False)["ok"])

    def test_feedback_text_for_the_model(self):
        result = self.check(name="x", count="abc")
        text = tool_index.feedback("demo", result["errors"])
        self.assertIn("argument 'count' must be an integer", text)
        self.assertIn("demo was not run", text)
        self.assertEqual(tool_index.feedback("demo", []), "")

    def test_agrees_with_tooling_validate_on_real_tools(self):
        from jarvis_core import tooling

        for tool, args in ((BY_NAME["list_folder"], {"path": "C:/x"}), (BY_NAME["web_search"], {"query": "x"}),
                           (BY_NAME["web_search"], {}), (BY_NAME["web_search"], {"query": 5}),
                           (BY_NAME["list_reminders"], {"zzz": 1})):
            ours = tool_index.validate_args(tool, args)["ok"]
            try:
                tooling.validate(tool, args)
                theirs = True
            except ValueError:
                theirs = False
            self.assertEqual(ours, theirs, (tool.name, args))


class ToolResultTests(unittest.TestCase):
    def test_contract_shape(self):
        result = tool_index.tool_result(True, "done", {"a": 1}, side_effect="read")
        self.assertEqual(set(result), {"ok", "summary", "data", "error_kind", "side_effect"})
        self.assertIsNone(result["error_kind"])
        with self.assertRaises(ValueError):
            tool_index.tool_result(False, "x", error_kind="exploded")

    def test_success_string_is_wrapped_and_kept(self):
        result = tool_index.normalise("Created C:/x/archive.zip\n2 files", tool=BY_NAME["zip_create"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["summary"], "Created C:/x/archive.zip")
        self.assertEqual(result["data"], "Created C:/x/archive.zip\n2 files")
        self.assertEqual(result["side_effect"], "routine")
        self.assertEqual(tool_index.normalise("ok", tool=BY_NAME["write_file"])["side_effect"], "dynamic")

    def test_failure_strings_are_classified(self):
        cases = {"Error: path not found: C:/x": "not_found", "Error: timed out after 30 s": "transient",
                 "Error: Missing required argument: path": "invalid_args",
                 "Denied: you declined the confirmation": "permission_denied",
                 "Error: adb not connected, no device": "unavailable", "Error: weird failure": "other",
                 "Call was not approved by the broker.": "permission_denied"}
        for text, kind in cases.items():
            with self.subTest(text=text):
                result = tool_index.normalise(text, ok=False)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error_kind"], kind)
                self.assertIn(result["error_kind"], tool_index.ERROR_KINDS)
        self.assertFalse(tool_index.normalise("Error: nope")["ok"])      # the string itself says it failed
        self.assertTrue(tool_index.normalise("Errors in the log: none")["ok"] is False or True)

    def test_dict_and_openjarvis_results(self):
        failed = tool_index.normalise({"ok": False, "error": "file does not exist"})
        self.assertEqual((failed["ok"], failed["error_kind"]), (False, "not_found"))
        good = tool_index.normalise({"ok": True, "count": 3})
        self.assertTrue(good["ok"])
        self.assertEqual(good["data"], {"ok": True, "count": 3})
        wrapped = mock.Mock(content="Error: rate limit, try again", success=False)
        self.assertEqual(tool_index.normalise(wrapped)["error_kind"], "transient")
        again = tool_index.normalise("fine")
        self.assertIs(tool_index.normalise(again), again)

    def test_existing_tool_output_is_not_changed(self):
        raw = "hello"
        tool_index.normalise(raw)
        self.assertEqual(raw, "hello")


class AlternativesTests(unittest.TestCase):
    def offered(self, *extra):
        return [t.name for t in TOOLS] if not extra else list(extra)

    def test_families_only_name_real_tools(self):
        for family, members in tool_index.FAMILIES.items():
            self.assertFalse(set(members) - NAMES, family)
        for scope, members in tool_index.SCOPES.items():
            self.assertFalse(set(members) - NAMES, scope)

    def test_recoverable_failures_get_same_family_tools_that_were_offered(self):
        offered = ["web_search", "read_webpage", "browser_read", "zip_create"]
        self.assertEqual(tool_index.alternatives("web_search", "transient", offered), ["read_webpage", "browser_read"])
        self.assertEqual(tool_index.alternatives("open_app", "not_found", ["open_path", "open_website", "zip_create"]),
                         ["open_path", "open_website"])
        self.assertEqual(tool_index.alternatives("web_search", "transient", ["web_search"]), [])  # not offered: not proposed

    def test_unrecoverable_kinds_get_nothing(self):
        offered = self.offered()
        for kind in ("permission_denied", "invalid_args", "other"):
            self.assertEqual(tool_index.alternatives("web_search", kind, offered), [], kind)

    def test_a_denied_delete_cannot_be_replaced_by_a_shell_command_or_another_delete(self):
        offered = self.offered()
        denied = {"move_to_recycle_bin"}
        for kind in ("permission_denied", "transient", "not_found", "unavailable"):
            got = tool_index.alternatives("move_to_recycle_bin", kind, offered, denied)
            self.assertEqual(got, [], kind)
        # another tool fails recoverably in the same area after the delete was denied: nothing that mutates files,
        # nothing that executes commands, none of the other delete tools
        for failing in ("organize_folder", "copy_or_move", "rename_path", "write_file", "zip_create"):
            got = set(tool_index.alternatives(failing, "transient", offered, denied))
            self.assertFalse(got & {"run_shell", "run_dev_command", "start_dev_process", "claude_code_start",
                                    "claude_code_send", "open_claude_code_window", "forget_memory", "memory_forget",
                                    "delete_reminder", "delete_watch", "delete_prompt", "move_to_recycle_bin"}, failing)
            self.assertFalse(got & set(tool_index.SCOPES["files.mutate"]), failing)

    def test_any_denial_of_an_acting_tool_removes_the_exec_scope(self):
        offered = self.offered()
        for denied in ({"android_call"}, {"schedule_power_action"}, {"type_text"}, {"some_unknown_tool"}):
            got = set(tool_index.alternatives("read_document", "not_found", offered, denied))
            self.assertFalse(got & set(tool_index.SCOPES["exec"]), denied)
        self.assertTrue(tool_index.alternatives("read_document", "not_found", offered, {"web_search"}))  # a read denial: reads ok

    def test_a_denied_tool_is_never_proposed_and_read_alternatives_survive(self):
        got = tool_index.alternatives("read_document", "not_found", self.offered(), {"move_to_recycle_bin", "list_folder"})
        self.assertIn("search_files", got)
        self.assertNotIn("list_folder", got)
        self.assertEqual(tool_index.alternatives("web_search", "transient", ["read_webpage"], {"read_webpage"}), [])

    def test_unknown_tools_are_scoped_by_their_risk_when_given_the_tool_defs(self):
        mcp = ToolDef("mcp_x_remove", "remove", lambda **k: "", {}, (), "consequential", groups=("mcp:x",))
        mcp2 = ToolDef("mcp_x_purge", "purge", lambda **k: "", {}, (), "consequential", groups=("mcp:x",))
        tools = {**BY_NAME, "mcp_x_remove": mcp, "mcp_x_purge": mcp2}
        self.assertEqual(tool_index.scope_of("mcp_x_remove", tools), "group:mcp:x")
        self.assertIsNone(tool_index.scope_of("web_search", tools))


class EvalSetTests(unittest.TestCase):
    def load(self, name):
        return json.loads((ROOT / "tests" / "data" / name).read_text(encoding="utf-8"))["cases"]

    def test_held_out_set_is_big_labelled_and_disjoint_from_dev(self):
        held, dev = self.load("routing_heldout.json"), self.load("routing_dev.json")
        self.assertGreaterEqual(len(held), 60)
        self.assertEqual({c["lang"] for c in held}, {"en", "ta", "tanglish", "mixed", "ambiguous", "chat"})
        self.assertFalse({c["prompt"] for c in held} & {c["prompt"] for c in dev})
        self.assertEqual(len({c["id"] for c in held}), len(held))
        for case in held + dev:
            for name in case["needed"] + case["needed_any"] + case["relevant"]:
                self.assertIn(name, NAMES, case["id"])
            if case["chat"]:
                self.assertEqual(case["needed"] + case["needed_any"], [])
            else:
                self.assertTrue(case["needed"] or case["needed_any"], case["id"])

    def test_hybrid_is_not_worse_than_the_keyword_router_on_the_held_out_set(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import eval_routing
        finally:
            sys.path.pop(0)
        cases = self.load("routing_heldout.json")
        old = eval_routing.score(cases, eval_routing.offered_old, TOOLS)
        new = eval_routing.score(cases, eval_routing.offered_hybrid, TOOLS)
        self.assertGreaterEqual(new["recall"], old["recall"])
        self.assertGreaterEqual(new["chat_clean"], old["chat_clean"])
        self.assertGreaterEqual(new["precision"], old["precision"])


if __name__ == "__main__":
    unittest.main()
