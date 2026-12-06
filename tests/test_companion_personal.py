"""Jarvis Companion personalization: preferences, memory, monitoring rules, briefings, the tick and the routes."""
import json
import math
import sys
from datetime import datetime, timedelta
from unittest import mock

from starlette.testclient import TestClient

from jarvis_core import app_devices, state
from jarvis_core import companion_briefing as briefing
from jarvis_core import companion_memory as memory
from jarvis_core import companion_prefs as prefs
from jarvis_core import companion_rules as rules
from jarvis_core.permissions import Caller
from tests.test_core import IsolatedState

ONE, TWO = "phone:dev1", "phone:dev2"


def turn_on():
    state.save_settings({"companion_enabled": True})


class PrefsTests(IsolatedState):
    def test_defaults_are_conservative_and_nothing_is_written_by_reading(self):
        data = prefs.get(ONE)
        self.assertEqual(data["update_categories"], [])
        self.assertEqual(data["authorized_sources"], [])
        self.assertFalse(data["briefings"]["morning"]["enabled"])
        self.assertFalse(data["briefings"]["speak"])
        self.assertFalse(data["briefings"]["polish"])
        self.assertFalse(prefs.folder().exists())  # reading never creates anything

    def test_off_by_default(self):
        self.assertFalse(prefs.enabled())
        self.assertIs(state.DEFAULTS["companion_enabled"], False)
        state.save_settings({"companion_enabled": "yes"})
        self.assertFalse(prefs.enabled())  # only a real true counts

    def test_validation_bounds_and_cleaning(self):
        saved, ignored = prefs.update(ONE, {"preferred_name": "  Rashi\x00‮  ", "language": "ta", "personality": "friendly",
                                            "important_projects": ["Alpha", "alpha ", "Beta"], "bogus": 1, "version": 99})
        self.assertEqual(saved["preferred_name"], "Rashi")
        self.assertEqual((saved["language"], saved["personality"]), ("ta", "friendly"))
        self.assertEqual(saved["important_projects"], ["Alpha", "alpha", "Beta"][:3])
        self.assertEqual(ignored, ["bogus"])
        for bad in ({"language": "fr"}, {"personality": "rude"}, {"preferred_name": "x" * 41}, {"preferred_name": 5},
                    {"assistant_name": ""}, {"important_projects": ["p"] * 11}, {"important_projects": [1]},
                    {"update_categories": ["spyware"]}, {"update_categories": "development"},
                    {"notification_frequency": "constantly"}, {"quiet_hours": {"enabled": True, "start": "25:00", "end": "07:00"}},
                    {"working_hours": {"enabled": True, "start": "09:00", "end": "18:00", "days": [7]}},
                    {"working_hours": {"days": [True]}}, {"authorized_sources": ["keylogger"]},
                    {"task_priorities": [{"name": "x", "priority": "urgent"}]}, {"task_priorities": [{"name": ""}]},
                    {"briefings": {"morning": {"enabled": True, "time": "8am"}}},
                    {"briefings": {"custom": [{"name": "a", "enabled": True, "time": "10:00", "sections": ["tasks"]}] * 4}},
                    {"briefings": {"speak": "true"}}, "not an object"):
            with self.assertRaises(prefs.Invalid, msg=str(bad)):
                prefs.update(ONE, bad)

    def test_a_partial_briefing_change_keeps_the_rest(self):
        prefs.update(ONE, {"briefings": {"morning": {"enabled": True, "time": "07:30"}}})
        prefs.update(ONE, {"briefings": {"evening": {"enabled": True}}})
        data = prefs.get(ONE)["briefings"]
        self.assertEqual((data["morning"]["enabled"], data["morning"]["time"]), (True, "07:30"))
        self.assertTrue(data["evening"]["enabled"])

    def test_two_phones_never_see_each_other_and_files_are_not_named_after_the_device(self):
        prefs.update(ONE, {"preferred_name": "One"})
        prefs.update(TWO, {"preferred_name": "Two"})
        self.assertEqual((prefs.get(ONE)["preferred_name"], prefs.get(TWO)["preferred_name"]), ("One", "Two"))
        names = [path.name for path in prefs.folder().glob("*")]
        self.assertEqual(len(names), 2)
        self.assertFalse(any("dev1" in name or "dev2" in name for name in names))
        self.assertEqual(prefs.owners(), [ONE, TWO])

    def test_a_document_swapped_to_another_owners_file_is_not_trusted(self):
        prefs.update(ONE, {"preferred_name": "One"})
        prefs.update(TWO, {"preferred_name": "Two"})
        prefs._path(TWO).write_text(prefs._path(ONE).read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(prefs.get(TWO)["preferred_name"], "")  # the file says it belongs to ONE: ignored
        prefs._path(ONE).write_text("{not json", encoding="utf-8")
        self.assertEqual(prefs.get(ONE)["language"], "en")  # unreadable: defaults, no crash

    def test_the_pc_may_only_set_the_shared_fields_of_a_phone_and_never_spoken_delivery(self):
        prefs.update(ONE, {"briefings": {"speak": True, "polish": True}, "preferred_name": "Own"})
        prefs.update(ONE, {"update_categories": ["development", "pc_health"], "notification_frequency": "digest"}, by_pc_for_phone=True)
        for blocked in ({"preferred_name": "x"}, {"authorized_sources": ["notifications"]}, {"language": "ta"},
                        {"important_projects": ["x"]}, {"quiet_hours": {"enabled": True, "start": "20:00", "end": "06:00"}}):
            with self.assertRaises(prefs.Invalid):
                prefs.update(ONE, blocked, by_pc_for_phone=True)
        prefs.update(ONE, {"briefings": {"morning": {"enabled": True}, "speak": False, "polish": False}}, by_pc_for_phone=True)
        data = prefs.get(ONE)
        self.assertTrue(data["briefings"]["morning"]["enabled"])
        self.assertTrue(data["briefings"]["speak"] and data["briefings"]["polish"])  # untouched by the PC
        self.assertEqual(data["preferred_name"], "Own")

    def test_export_and_import_round_trip_and_refuse_hostile_data(self):
        prefs.update(ONE, {"preferred_name": "Rashi", "update_categories": ["tasks"]})
        exported = prefs.export(ONE)
        self.assertEqual(exported["version"], prefs.SCHEMA_VERSION)
        json.dumps(exported)
        prefs.import_prefs(TWO, exported)
        self.assertEqual(prefs.get(TWO)["preferred_name"], "Rashi")
        for bad in (None, [], {"prefs": "x"}, {"version": 99, "prefs": {}}, {"prefs": {"language": "xx"}}):
            with self.assertRaises(prefs.Invalid):
                prefs.import_prefs(TWO, bad)

    def test_quiet_hours_wrap_midnight(self):
        data = {"quiet_hours": {"enabled": True, "start": "22:00", "end": "07:00"}}
        self.assertTrue(prefs.in_quiet_hours(data, datetime(2026, 12, 6, 23, 0)))
        self.assertTrue(prefs.in_quiet_hours(data, datetime(2026, 12, 6, 6, 59)))
        self.assertFalse(prefs.in_quiet_hours(data, datetime(2026, 12, 6, 12, 0)))
        self.assertFalse(prefs.in_quiet_hours({"quiet_hours": {"enabled": False}}, datetime(2026, 12, 6, 23, 0)))


class MemoryTests(IsolatedState):
    def test_add_list_change_delete_and_export(self):
        entry = memory.edit(ONE, kind="preference", key="summary_length", value="short")
        self.assertEqual(memory.listing(ONE)[0]["value"], "short")
        again = memory.edit(ONE, kind="preference", key="summary_length", value="very short")  # same kind+key replaces
        self.assertEqual((again["id"], len(memory.listing(ONE))), (entry["id"], 1))
        changed = memory.edit(ONE, kind="style", key="tone", value="calm", entry_id=entry["id"])
        self.assertEqual((changed["id"], changed["key"]), (entry["id"], "tone"))
        memory.edit(ONE, kind="project", key="alpha", value="the website")
        exported = memory.export(ONE)
        self.assertEqual(len(exported["memory"]), 2)
        json.loads(memory.dumps(exported))
        self.assertEqual(memory.delete_one(ONE, entry["id"]), 1)
        self.assertEqual(memory.delete_one(ONE, entry["id"]), 0)
        self.assertEqual(memory.delete_all(ONE), 1)
        self.assertEqual(memory.listing(ONE), [])

    def test_sensitive_and_hostile_entries_are_refused(self):
        for value in ("I have depression", "my religion is private", "I vote for a party", "my salary is high", "my password is hunter2",
                      "4111 1111 1111 1111", "sk-" + "a" * 20, "x" * 201, "", 5):
            with self.assertRaises(memory.Refused, msg=str(value)):
                memory.edit(ONE, kind="preference", key="k", value=value)
        for key in ("Bad Key", "", "a" * 41, "../x", "health", "medical_history"):
            with self.assertRaises(memory.Refused, msg=key):
                memory.edit(ONE, kind="preference", key=key, value="fine")
        with self.assertRaises(memory.Refused):
            memory.edit(ONE, kind="secrets", key="k", value="v")
        with self.assertRaises(memory.Refused):
            memory.edit(ONE, kind="preference", key="k", value="v", source="inferred")  # nothing is learned silently
        with self.assertRaises(memory.Refused):
            memory.edit(ONE, kind="preference", key="k", value="v", entry_id="../../x")
        with self.assertRaises(LookupError):
            memory.edit(ONE, kind="preference", key="k", value="v", entry_id="0" * 12)
        self.assertEqual(memory.listing(ONE), [])

    def test_the_size_cap(self):
        for index in range(memory.MAX_ENTRIES):
            memory.edit(ONE, kind="preference", key=f"k{index}", value="v")
        with self.assertRaises(memory.Refused):
            memory.edit(ONE, kind="preference", key="one_more", value="v")
        memory.edit(ONE, kind="preference", key="k0", value="changed")  # changing an existing one is still fine

    def test_controls_are_stripped_from_values(self):
        entry = memory.edit(ONE, kind="style", key="tone", value="calm\x00 ‮and\nkind")
        self.assertEqual(entry["value"], "calm and kind")

    def test_owners_are_isolated_and_the_audit_holds_kinds_only(self):
        memory.edit(ONE, kind="preference", key="private_key_name", value="the purple notebook")
        self.assertEqual(memory.listing(TWO), [])
        self.assertEqual(memory.delete_all(TWO), 0)
        self.assertEqual(len(memory.listing(ONE)), 1)
        memory.export(ONE)
        memory.delete_all(ONE)
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertNotIn("purple notebook", audit)
        self.assertNotIn("private_key_name", audit)
        kinds = {json.loads(line)["outcome"] for line in audit.splitlines() if json.loads(line)["kind"] == "companion_memory"}
        self.assertTrue({"edit", "export", "delete_all"} <= kinds)

    def test_forget_everything_removes_the_document(self):
        prefs.update(ONE, {"preferred_name": "x"})
        memory.edit(ONE, kind="style", key="tone", value="calm")
        self.assertTrue(memory.forget_everything(ONE))
        self.assertEqual((prefs.get(ONE)["preferred_name"], memory.listing(ONE), prefs.owners()), ("", [], []))
        self.assertFalse(memory.forget_everything(ONE))

    def test_import_checks_every_entry(self):
        added, refused = memory.import_entries(ONE, {"memory": [
            {"kind": "style", "key": "tone", "value": "calm"}, {"kind": "style", "key": "x", "value": "my religion"}, "junk", None]})
        self.assertEqual((added, refused), (1, 3))
        with self.assertRaises(memory.Refused):
            memory.import_entries(ONE, {"memory": "no"})


class RulesTests(IsolatedState):
    def test_only_the_closed_vocabulary_is_accepted(self):
        rule = rules.add(ONE, {"metric": "pc_battery_percent", "op": "below", "threshold": 20})
        self.assertEqual((rule["metric"], rule["threshold"], rule["enabled"]), ("pc_battery_percent", 20, True))
        for bad in ({"metric": "run", "op": "below", "threshold": 1}, {"metric": "pc_battery_percent", "op": "equals", "threshold": 5},
                    {"metric": "pc_battery_percent", "op": "below", "threshold": 0}, {"metric": "pc_battery_percent", "op": "below", "threshold": 100},
                    {"metric": "pc_battery_percent", "op": "below", "threshold": 20.5},
                    {"metric": "pc_battery_percent", "op": "below", "threshold": "20"}, {"metric": "pc_battery_percent", "op": "below", "threshold": True},
                    {"metric": "pc_battery_percent", "op": "below", "threshold": math.nan},
                    {"metric": "pc_battery_percent", "op": "below", "threshold": math.inf}, {"metric": "pc_disk_free_gb", "op": "above", "threshold": 5},
                    {"metric": "pending_approvals", "op": "above", "threshold": 1, "name": 5}, {"metric": "pending_approvals", "op": "above", "threshold": 1, "enabled": "yes"},
                    "rm -rf", None):
            with self.assertRaises(rules.Invalid, msg=str(bad)):
                rules.add(ONE, bad)
        injected = rules.add(ONE, {"metric": "pending_approvals", "op": "above", "threshold": 1, "name": "`calc`\x00 $(x)", "command": "calc.exe"})
        self.assertNotIn("command", injected)

    def test_cap_change_remove_and_isolation(self):
        for _ in range(rules.MAX_RULES):
            rules.add(ONE, {"metric": "pending_approvals", "op": "above", "threshold": 1})
        with self.assertRaises(rules.Invalid):
            rules.add(ONE, {"metric": "pending_approvals", "op": "above", "threshold": 1})
        self.assertEqual(rules.listing(TWO), [])
        first = rules.listing(ONE)[0]["id"]
        self.assertEqual(rules.change(ONE, first, {"threshold": 3})["threshold"], 3)
        self.assertEqual(rules.remove(TWO, first), 0)
        self.assertEqual(rules.remove(ONE, first), 1)
        with self.assertRaises(LookupError):
            rules.change(ONE, first, {"threshold": 3})
        with self.assertRaises(rules.Invalid):
            rules.remove(ONE, "../x")

    def test_edge_triggered_deduplicated_and_unknown_is_not_false(self):
        rules.add(ONE, {"metric": "pc_battery_percent", "op": "below", "threshold": 20})
        sent = []
        announce = lambda rule, text: sent.append(text)  # noqa: E731
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": 50}, announce), 0)
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": 19}, announce), 1)
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": 18}, announce), 0)  # still true: no repeat
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": None}, announce), 0)  # unknown: no alert ...
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": 15}, announce), 0)  # ... and no re-arm
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": 80}, announce), 0)  # false: re-armed
        self.assertEqual(rules.evaluate(ONE, {"pc_battery_percent": 10}, announce), 1)
        self.assertEqual(len(sent), 2)
        self.assertIn("19", sent[0])
        self.assertEqual(rules.evaluate(ONE, {}, announce), 0)
        self.assertEqual(rules.evaluate(TWO, {"pc_battery_percent": 1}, announce), 0)  # another owner has no such rule

    def test_a_restart_does_not_repeat_an_alert_and_a_failed_delivery_is_retried(self):
        rules.add(ONE, {"metric": "pending_approvals", "op": "above", "threshold": 0})
        calls = []

        def broken(rule, text):
            calls.append("try")
            raise OSError("event store down")

        self.assertEqual(rules.evaluate(ONE, {"pending_approvals": 2}, broken), 0)
        self.assertEqual(rules.evaluate(ONE, {"pending_approvals": 2}, lambda rule, text: calls.append("ok")), 1)  # retried
        self.assertEqual(rules.evaluate(ONE, {"pending_approvals": 2}, lambda rule, text: calls.append("again")), 0)
        self.assertEqual(calls, ["try", "ok"])  # the state is on disk: a new process would not repeat it either

    def test_disabled_rules_do_nothing(self):
        rule = rules.add(ONE, {"metric": "pending_approvals", "op": "above", "threshold": 0, "enabled": False})
        self.assertEqual(rules.evaluate(ONE, {"pending_approvals": 9}, lambda *_: self.fail("fired")), 0)
        self.assertFalse(rule["enabled"])


NOW = datetime(2026, 12, 6, 8, 5, tzinfo=state.IST)


def sources(**overrides):
    base = dict(tasks=lambda: [{"kind": "claude_retry", "state": "queued"}, {"kind": "x", "state": "done"}],
                reminders=lambda now: [{"message": "Call the bank", "due": "2026-12-06T10:00:00+05:30"}],
                development=lambda: [{"name": "web", "state": "running"}],
                claude_codex=lambda: {"claude": [{"project": "Secret Project", "state": "needs_you"}], "codex": []},
                pc=lambda: {"battery_percent": 64, "charging": False, "disk_free_gb": 120.4},
                approvals=lambda: [{"agent": "Claude", "project": "Secret Project"}],
                downloads=lambda since: [{"name": "Qwen 9B", "outcome": "done"}],
                notifications=lambda device: [{"app": "Messages"}, {"app": "Messages"}, {"app": "Calendar"}],
                allowed=lambda device, capability: True)
    base.update(overrides)
    return briefing.Sources(**base)


def authorized(*names, speak=False, name="Rashi"):
    data = prefs.defaults()
    data.update(authorized_sources=list(names), preferred_name=name)
    data["briefings"]["speak"] = speak
    return data


class BriefingTests(IsolatedState):
    ALL = list(prefs.SECTIONS)

    def test_every_line_comes_from_the_sources(self):
        result = briefing.build(ONE, authorized(*self.ALL), self.ALL, sources(), NOW, slot="morning")
        text = result["text"]
        self.assertIn("Good morning, Rashi.", text)
        for expected in ("1 task pending", "Call the bank", "Running: web", "Claude Code: Secret Project (needs_you)", "Battery 64%",
                         "120 GB free", "Claude in Secret Project is waiting", "Qwen 9B", "Messages: 2 notifications"):
            self.assertIn(expected, text)
        self.assertEqual(result["skipped"], [])

    def test_nothing_is_invented_when_a_source_is_unknown_or_empty(self):
        empty = sources(tasks=lambda: [], reminders=lambda now: [], approvals=lambda: [], downloads=lambda since: [],
                        development=lambda: None, claude_codex=lambda: (_ for _ in ()).throw(RuntimeError("boom")),
                        pc=None, notifications=lambda device: [])
        result = briefing.build(ONE, authorized(*self.ALL), self.ALL, empty, NOW)
        ids = [item["id"] for item in result["sections"]]
        self.assertEqual(ids, ["tasks", "reminders", "approvals", "downloads", "notifications"])  # unknown ones are left out
        self.assertEqual({item["id"] for item in result["skipped"]}, {"development", "claude_codex", "pc"})
        self.assertTrue(result["empty"])
        self.assertIn("Nothing new.", result["text"])
        self.assertNotIn("battery", result["text"].lower())
        none_at_all = briefing.build(ONE, authorized(*self.ALL), self.ALL, briefing.Sources(), NOW)
        self.assertEqual(none_at_all["sections"], [])
        self.assertIn("Nothing to report", none_at_all["text"])

    def test_only_authorized_sources_and_granted_capabilities_are_read(self):
        read = []
        spy = sources(tasks=lambda: read.append("tasks") or [], approvals=lambda: read.append("approvals") or [],
                      allowed=lambda device, capability: capability != "notifications")
        result = briefing.build(ONE, authorized("tasks", "notifications"), ["tasks", "approvals", "notifications"], spy, NOW)
        self.assertEqual(read, ["tasks"])  # approvals were never authorized: not even read
        reasons = {item["id"]: item["why"] for item in result["skipped"]}
        self.assertEqual(reasons, {"approvals": "not authorized", "notifications": "this device isn't allowed"})

    def test_notifications_come_only_from_that_device(self):
        seen = []
        spy = sources(notifications=lambda device: seen.append(device) or [{"app": device}])
        briefing.build(ONE, authorized("notifications"), ["notifications"], spy, NOW)
        briefing.build(TWO, authorized("notifications"), ["notifications"], spy, NOW)
        self.assertEqual(seen, ["dev1", "dev2"])
        self.assertEqual(briefing.build(prefs.PC, authorized("notifications"), ["notifications"], spy, NOW)["sections"], [])  # no device

    def test_spoken_is_empty_unless_enabled_and_never_contains_private_names(self):
        off = briefing.build(ONE, authorized(*self.ALL), self.ALL, sources(), NOW)
        self.assertEqual(off["spoken"], "")
        on = briefing.build(ONE, authorized(*self.ALL, speak=True), self.ALL, sources(), NOW, slot="morning")
        for private in ("Secret Project", "Call the bank", "Messages", "Calendar", "claude_retry"):
            self.assertNotIn(private, on["spoken"])
        self.assertIn("Good morning, Rashi.", on["spoken"])
        self.assertTrue(on["private"])  # the event is marked private: names are in the text

    def test_a_briefing_with_only_public_sections_is_not_private(self):
        result = briefing.build(ONE, authorized("pc", "downloads"), ["pc", "downloads"], sources(), NOW)
        self.assertFalse(result["private"])

    def test_polish_never_adds_facts(self):
        text = "Good morning.\nThis PC: Battery 64%."
        self.assertEqual(briefing.polish(text, None), text)
        self.assertEqual(briefing.polish(text, lambda t: "Morning! Battery is at 64%, all good."), "Morning! Battery is at 64%, all good.")
        self.assertEqual(briefing.polish(text, lambda t: "Battery is 99%."), text)  # a number that was not there
        self.assertEqual(briefing.polish(text, lambda t: ""), text)
        self.assertEqual(briefing.polish(text, lambda t: "x" * 5000), text)
        self.assertEqual(briefing.polish(text, lambda t: (_ for _ in ()).throw(TimeoutError())), text)
        self.assertEqual(briefing.polish(text, lambda t: 5), text)

    def test_schedule_window_and_once_per_day(self):
        data = prefs.defaults()
        data["briefings"]["morning"].update(enabled=True, time="08:00")
        data["briefings"]["custom"] = [{"name": "Lunch", "enabled": True, "time": "13:00", "sections": ["tasks"]}]
        self.assertEqual([slot[0] for slot in briefing.due(data, NOW, {})], ["morning"])
        self.assertEqual(briefing.due(data, NOW, {"morning": "2026-12-06"}), [])
        self.assertEqual(briefing.due(data, NOW - timedelta(minutes=10), {}), [])  # before its time
        self.assertEqual(briefing.due(data, NOW + timedelta(hours=4), {}), [])  # long past: not delivered late
        self.assertEqual([slot[0] for slot in briefing.due(data, NOW.replace(hour=13, minute=1), {})], ["custom0"])


class Collector:
    def __init__(self):
        self.events = []

    def __call__(self, kind, title, body, *, category, priority="normal", device="", private=False, dedupe_key=None, actions=()):
        self.events.append(dict(kind=kind, title=title, body=body, category=category, priority=priority, device=device,
                                private=private, dedupe_key=dedupe_key))
        return True


class TickTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from jarvis_server import companion_personal

        self.module = companion_personal
        self.out = Collector()

    def tick(self, now=NOW, probe=None, exists=lambda device: True, src=None, llm=None):
        return self.module.tick(now, sources=src or sources(), probe=probe or (lambda metric: None), publish=self.out, exists=exists, llm=llm)

    def setup_phone(self, owner=ONE, **extra):
        data = {"authorized_sources": ["tasks", "pc"], "briefings": {"morning": {"enabled": True, "time": "08:00", "sections": ["tasks", "pc"]}}}
        data.update(extra)
        prefs.update(owner, data)

    def test_off_means_nothing_is_read_stored_or_published(self):
        self.setup_phone()
        probe = mock.Mock()
        src = mock.Mock()
        self.assertEqual(self.tick(probe=probe, src=src), {"enabled": False})
        self.assertEqual(self.out.events, [])
        probe.assert_not_called()
        self.assertEqual(src.method_calls, [])

    def test_a_scheduled_briefing_goes_to_that_phone_once_a_day(self):
        turn_on()
        self.setup_phone()
        self.setup_phone(TWO, briefings={"morning": {"enabled": False}})
        self.assertEqual(self.tick()["briefings"], 1)
        event = self.out.events[0]
        self.assertEqual((event["kind"], event["category"], event["device"]), ("briefing", "briefing", "dev1"))
        self.assertIn("1 task pending", event["body"])
        self.assertTrue(event["private"])
        self.assertEqual(self.tick(NOW + timedelta(minutes=1))["briefings"], 0)  # the same day: not again
        self.assertEqual(len(self.out.events), 1)
        self.assertEqual(self.tick(NOW + timedelta(days=1))["briefings"], 1)  # the next day: again
        self.assertEqual(len({e["dedupe_key"] for e in self.out.events}), 2)

    def test_quiet_hours_and_removed_phones_get_nothing_and_the_pc_document_is_data_only(self):
        turn_on()
        self.setup_phone(quiet_hours={"enabled": True, "start": "07:00", "end": "09:00"})
        self.assertEqual(self.tick()["briefings"], 0)
        self.assertEqual(self.tick(NOW + timedelta(minutes=5))["briefings"], 0)  # the slot was used up, not queued
        self.setup_phone(TWO)
        self.assertEqual(self.tick(exists=lambda device: False)["briefings"], 0)
        self.setup_phone(prefs.PC)
        self.assertEqual(self.tick()["briefings"], 1)  # only dev2 (dev1 is in quiet hours); the PC owner never gets one
        self.assertEqual({e["device"] for e in self.out.events}, {"dev2"})

    def test_a_monitoring_alert_fires_once_per_change_and_only_for_the_phone_that_set_it(self):
        turn_on()
        rules.add(ONE, {"metric": "pc_battery_percent", "op": "below", "threshold": 20})
        rules.add(TWO, {"metric": "pc_battery_percent", "op": "below", "threshold": 10})
        level = {"value": 50}
        probes = []

        def probe(metric):
            probes.append(metric)
            return level["value"]

        self.assertEqual(self.tick(probe=probe)["alerts"], 0)
        level["value"] = 15
        self.assertEqual(self.tick(probe=probe)["alerts"], 1)
        self.assertEqual(self.tick(probe=probe)["alerts"], 0)
        self.assertEqual([(e["category"], e["device"], e["dedupe_key"][:7]) for e in self.out.events], [("custom", "dev1", "rule:de")])
        level["value"] = 5
        self.assertEqual(self.tick(probe=probe)["alerts"], 1)  # dev2's threshold is crossed now
        self.assertEqual(self.out.events[-1]["device"], "dev2")
        self.assertEqual(set(probes), {"pc_battery_percent"})

    def test_a_probe_that_fails_is_unknown_not_an_alert(self):
        turn_on()
        rules.add(ONE, {"metric": "pending_approvals", "op": "above", "threshold": 0})

        def probe(metric):
            raise OSError("cannot read")

        self.assertEqual(self.tick(probe=probe)["alerts"], 0)
        self.assertEqual(self.out.events, [])

    def test_polish_is_used_only_when_the_owner_turned_it_on_and_falls_back_on_failure(self):
        turn_on()
        self.setup_phone(briefings={"morning": {"enabled": True, "time": "08:00", "sections": ["pc"]}, "polish": True})
        self.tick(llm=lambda text: (_ for _ in ()).throw(TimeoutError()))
        self.assertIn("Battery 64%", self.out.events[0]["body"])  # the plain text, the model failed
        self.setup_phone(TWO, briefings={"morning": {"enabled": True, "time": "08:00", "sections": ["pc"]}})
        calls = []
        self.tick(NOW + timedelta(days=1), llm=lambda text: calls.append(text) or text)
        self.assertEqual(len(calls), 1)  # only ONE had polish on

    def test_without_the_events_module_nothing_is_delivered_and_it_says_so(self):
        real = __import__("builtins").__import__

        def refuse(name, *args, **kwargs):
            if name == "jarvis_core" and args and args[2] and "companion_events" in args[2]:
                raise ImportError("no events module")
            return real(name, *args, **kwargs)

        with mock.patch("builtins.__import__", refuse):
            self.assertFalse(self.module.publish_event("briefing", "t", "b", category="briefing"))

    def test_the_real_publish_signature_is_used(self):
        fake = mock.Mock()
        with mock.patch.dict(sys.modules, {"jarvis_core.companion_events": fake}), mock.patch("jarvis_core.companion_events", fake, create=True):
            self.assertTrue(self.module.publish_event("briefing", "t", "b", category="briefing", device="dev1", dedupe_key="k"))
        fake.publish.assert_called_once_with("briefing", "t", "b", category="briefing", priority=1, device="dev1",
                                             private=False, dedupe_key="k", actions=())


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from jarvis_server import web

        self.server, self.web = server, web
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (
            mock.patch.object(server, "LOCAL_TOKEN", token_file),
            mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
            mock.patch.object(server, "pc_locked", return_value=False),
            mock.patch.object(server, "ensure_ollama", return_value=None),
            mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        self.addCleanup(self.client.close)
        session = self.client.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}
        self.granted = True
        grant = mock.patch.object(app_devices, "allowed", side_effect=lambda device, capability: self.granted)
        grant.start()
        self.addCleanup(grant.stop)

    def as_caller(self, channel, device="", this_pc=False):
        return mock.patch.object(self.web, "caller", return_value=Caller(channel, device, this_pc))

    def phone(self, device="dev1"):
        return self.as_caller("phone", device)

    def on(self):
        self.assertTrue(self.client.post("/api/v1/companion/personal/feature", json={"on": True}, headers=self.auth).json()["enabled"])

    def get(self, path, **params):
        return self.client.get(path, params=params or None, headers=self.auth)

    def post(self, path, body=None, **kwargs):
        return self.client.post(path, json=body if body is not None else {}, headers=self.auth, **kwargs)

    # --- the switch
    def test_it_is_off_by_default_and_only_this_pc_turns_it_on(self):
        self.assertFalse(self.get("/api/v1/companion/personal/feature").json()["enabled"])
        with self.phone():
            self.assertEqual(self.post("/api/v1/companion/personal/feature", {"on": True}).status_code, 403)
            self.assertEqual(self.get("/api/v1/companion/personal/feature").status_code, 403)
        self.assertFalse(prefs.enabled())
        self.assertEqual(self.post("/api/v1/companion/personal/feature", {"on": "yes"}).status_code, 400)
        self.on()
        self.assertTrue(prefs.enabled())
        self.assertFalse(self.post("/api/v1/companion/personal/feature", {"on": False}).json()["enabled"])

    def test_off_reads_say_so_writes_are_refused_deletes_still_work_and_nothing_is_stored(self):
        read = self.get("/api/v1/companion/prefs").json()
        self.assertEqual((read["enabled"], read["prefs"]["update_categories"]), (False, []))
        for path, body in (("/api/v1/companion/prefs", {"prefs": {"language": "ta"}}),
                           ("/api/v1/companion/memory/edit", {"kind": "style", "key": "tone", "value": "calm"}),
                           ("/api/v1/companion/rules", {"action": "add", "rule": {"metric": "pending_approvals", "op": "above", "threshold": 1}}),
                           ("/api/v1/companion/briefing/preview", {})):
            refused = self.post(path, body)
            self.assertEqual((refused.status_code, refused.json()["enabled"]), (409, False), path)
        self.assertFalse(prefs.folder().exists())
        prefs.update(ONE, {"preferred_name": "Old"})  # data from before it was turned off
        memory.edit(ONE, kind="style", key="tone", value="calm")
        gone = self.post("/api/v1/companion/memory/delete", {"device": "dev1", "all": True, "confirmed": True})
        self.assertEqual((gone.status_code, gone.json()["deleted"]), (200, 1))

    # --- the PC and a phone
    def test_the_pc_manages_any_device_and_a_phone_only_its_own(self):
        self.on()
        self.assertEqual(self.post("/api/v1/companion/prefs", {"device": "dev1", "prefs": {"update_categories": ["development"]}}).status_code, 200)
        self.assertEqual(self.post("/api/v1/companion/prefs", {"device": "dev2", "prefs": {"update_categories": ["tasks"]}}).status_code, 200)
        self.assertEqual(self.get("/api/v1/companion/prefs", device="dev2").json()["prefs"]["update_categories"], ["tasks"])
        with self.phone("dev1"):
            own = self.get("/api/v1/companion/prefs")
            self.assertEqual(own.json()["prefs"]["update_categories"], ["development"])
            self.assertEqual(self.get("/api/v1/companion/prefs", device="dev1").status_code, 200)
            self.assertEqual(self.post("/api/v1/companion/prefs", {"prefs": {"preferred_name": "Mine"}}).status_code, 200)
        self.assertEqual(self.get("/api/v1/companion/prefs", device="dev1").json()["prefs"]["preferred_name"], "Mine")
        self.assertEqual(self.get("/api/v1/companion/prefs", device="dev2").json()["prefs"]["preferred_name"], "")

    def test_a_phone_naming_another_device_is_refused_on_every_route(self):
        self.on()
        prefs.update(TWO, {"preferred_name": "Two"})
        memory.edit(TWO, kind="style", key="tone", value="calm")
        entry = memory.listing(TWO)[0]["id"]
        rules.add(TWO, {"metric": "pending_approvals", "op": "above", "threshold": 1})
        with self.phone("dev1"):
            for method, path, body in (
                    ("get", "/api/v1/companion/prefs?device=dev2", None), ("get", "/api/v1/companion/prefs?device=dev2&export=1", None),
                    ("get", "/api/v1/companion/memory?device=dev2", None), ("get", "/api/v1/companion/memory/export?device=dev2", None),
                    ("get", "/api/v1/companion/rules?device=dev2", None),
                    ("post", "/api/v1/companion/prefs", {"device": "dev2", "prefs": {"language": "ta"}}),
                    ("post", "/api/v1/companion/memory/edit", {"device": "dev2", "kind": "style", "key": "x", "value": "y"}),
                    ("post", "/api/v1/companion/memory/delete", {"device": "dev2", "id": entry}),
                    ("post", "/api/v1/companion/memory/delete", {"device": "dev2", "all": True, "confirmed": True}),
                    ("post", "/api/v1/companion/memory/delete", {"device": "dev2", "everything": True, "confirmed": True}),
                    ("post", "/api/v1/companion/rules", {"device": "dev2", "action": "remove", "id": rules.listing(TWO)[0]["id"]}),
                    ("post", "/api/v1/companion/briefing/preview", {"device": "dev2"}),
                    ("get", "/api/v1/companion/memory?device=pc", None), ("get", "/api/v1/companion/prefs?device=pc", None)):
                reply = self.get(path) if method == "get" else self.post(path, body)
                self.assertEqual(reply.status_code, 403, path)
        self.assertEqual((prefs.get(TWO)["preferred_name"], len(memory.listing(TWO)), len(rules.listing(TWO))), ("Two", 1, 1))

    def test_unidentified_and_remote_callers_are_refused(self):
        self.on()
        for caller in (self.as_caller("phone", ""), self.as_caller("web", "", False)):
            with caller:
                for path in ("/api/v1/companion/prefs", "/api/v1/companion/memory", "/api/v1/companion/memory/export", "/api/v1/companion/rules"):
                    self.assertEqual(self.get(path).status_code, 403, path)
                self.assertEqual(self.post("/api/v1/companion/prefs", {"prefs": {}}).status_code, 403)
                self.assertEqual(self.post("/api/v1/companion/memory/delete", {"all": True, "confirmed": True}).status_code, 403)
        with self.as_caller("web", "", True):  # the HUD on this PC is the PC
            self.assertEqual(self.get("/api/v1/companion/prefs").status_code, 200)

    def test_sign_in_and_device_grants_are_required(self):
        for path in ("/api/v1/companion/prefs", "/api/v1/companion/memory", "/api/v1/companion/rules", "/api/v1/companion/personal/overview"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        for path in ("/api/v1/companion/prefs", "/api/v1/companion/memory/edit", "/api/v1/companion/memory/delete", "/api/v1/companion/rules",
                     "/api/v1/companion/briefing/preview", "/api/v1/companion/personal/feature", "/api/v1/companion/personal/history/clear"):
            self.assertEqual(self.client.post(path, json={}).status_code, 401, path)
        self.on()
        self.granted = False  # the owner took the assistant grant away from the phone
        with self.phone("dev1"):
            self.assertEqual(self.get("/api/v1/companion/prefs").status_code, 403)
            self.assertEqual(self.post("/api/v1/companion/prefs", {"prefs": {}}).status_code, 403)
            self.assertEqual(self.post("/api/v1/companion/memory/delete", {"id": "0" * 12}).status_code, 403)

    def test_pc_only_routes_refuse_phones(self):
        self.on()
        with self.phone("dev1"):
            self.assertEqual(self.get("/api/v1/companion/personal/overview").status_code, 403)
            self.assertEqual(self.get("/api/v1/companion/personal/history").status_code, 403)
            self.assertEqual(self.post("/api/v1/companion/personal/history/clear", {}).status_code, 403)

    def test_the_pc_cannot_set_a_phones_private_choices_or_add_to_its_memory(self):
        self.on()
        self.assertEqual(self.post("/api/v1/companion/prefs", {"device": "dev1", "prefs": {"authorized_sources": ["notifications"]}}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/prefs", {"device": "dev1", "prefs": {"briefings": {"speak": True}}}).status_code, 200)
        self.assertFalse(prefs.get(ONE)["briefings"]["speak"])
        self.assertEqual(self.post("/api/v1/companion/memory/edit", {"device": "dev1", "kind": "style", "key": "tone", "value": "calm"}).status_code, 403)
        self.assertEqual(self.post("/api/v1/companion/rules", {"device": "dev1", "action": "add",
                                                               "rule": {"metric": "pending_approvals", "op": "above", "threshold": 2}}).status_code, 200)
        self.assertEqual(len(rules.listing(ONE)), 1)

    # --- memory
    def test_memory_edit_list_export_and_delete_over_the_routes(self):
        self.on()
        with self.phone("dev1"):
            made = self.post("/api/v1/companion/memory/edit", {"kind": "preference", "key": "summary_length", "value": "short"})
            self.assertEqual(made.status_code, 200)
            entry = made.json()["entry"]["id"]
            self.assertEqual([e["key"] for e in self.get("/api/v1/companion/memory").json()["entries"]], ["summary_length"])
            exported = self.get("/api/v1/companion/memory/export")
            self.assertIn("attachment", exported.headers["content-disposition"])
            self.assertEqual(exported.json()["memory"][0]["value"], "short")
            self.assertEqual(self.post("/api/v1/companion/memory/edit", {"kind": "preference", "key": "k", "value": "my religion"}).status_code, 400)
            self.assertEqual(self.post("/api/v1/companion/memory/delete", {"all": True}).status_code, 400)  # needs confirmed
            self.assertEqual(self.post("/api/v1/companion/memory/delete", {"id": entry}).json()["deleted"], 1)
            self.post("/api/v1/companion/memory/edit", {"kind": "preference", "key": "a", "value": "b"})
            self.assertEqual(self.post("/api/v1/companion/memory/delete", {"all": True, "confirmed": True}).json()["deleted"], 1)
        memory.edit(ONE, kind="style", key="tone", value="calm")
        self.assertEqual(self.post("/api/v1/companion/memory/delete", {"device": "dev1", "everything": True}).status_code, 400)
        done = self.post("/api/v1/companion/memory/delete", {"device": "dev1", "everything": True, "confirmed": True})
        self.assertEqual((done.json()["deleted"], prefs.owners()), (1, []))

    def test_hostile_bodies_fail_closed(self):
        self.on()
        self.assertEqual(self.post("/api/v1/companion/memory/delete", [1, 2]).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/memory/delete", {"all": "true", "confirmed": True}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/memory/delete", {"all": 1, "confirmed": True}).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/companion/memory/delete", content=b"{oops", headers=self.auth).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/companion/prefs", content=b"x" * 70000, headers=self.auth).status_code, 413)
        self.assertEqual(self.post("/api/v1/companion/prefs", {"device": "../../etc", "prefs": {}}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/prefs", {"device": 5, "prefs": {}}).status_code, 200)  # not a text: the PC's own
        self.assertEqual(self.post("/api/v1/companion/prefs", {"prefs": "x"}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/rules", {"action": "run", "rule": {}}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/rules", {"action": "add", "rule": {"metric": "shell", "op": "below", "threshold": 1}}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/briefing/preview", {"slot": "noon"}).status_code, 400)
        self.assertEqual(self.post("/api/v1/companion/briefing/preview", {"sections": ["tasks", "rm"]}).status_code, 400)
        self.assertEqual(prefs.owners(), [prefs.PC])  # only the one valid write above; no hostile id ever became a file

    def test_prefs_export_import_over_the_routes(self):
        self.on()
        self.post("/api/v1/companion/prefs", {"prefs": {"preferred_name": "Rashi", "language": "ta"}})
        exported = self.get("/api/v1/companion/prefs", export="1").json()
        self.assertEqual(exported["version"], prefs.SCHEMA_VERSION)
        bad = self.post("/api/v1/companion/prefs", {"device": "dev9", "import": {"prefs": {"language": "xx"}}})
        self.assertEqual(bad.status_code, 400)
        ok = self.post("/api/v1/companion/prefs", {"device": "dev9", "import": {"version": 1, "prefs": exported["prefs"]}})
        self.assertEqual(ok.status_code, 400)  # the PC may not import a phone's private fields
        ok = self.post("/api/v1/companion/prefs", {"import": {"version": 1, "prefs": exported["prefs"]}})
        self.assertEqual(ok.json()["prefs"]["preferred_name"], "Rashi")

    # --- rules and briefing preview
    def test_rules_over_the_routes(self):
        self.on()
        with self.phone("dev1"):
            added = self.post("/api/v1/companion/rules", {"action": "add", "rule": {"metric": "pc_battery_percent", "op": "below", "threshold": 20}})
            self.assertEqual(added.status_code, 200)
            listing = self.get("/api/v1/companion/rules").json()
            self.assertIn("pc_battery_percent", listing["vocabulary"])
            rule_id = listing["rules"][0]["id"]
            self.assertEqual(self.post("/api/v1/companion/rules", {"action": "change", "id": rule_id, "rule": {"threshold": 30}}).json()["rule"]["threshold"], 30)
            self.assertEqual(self.post("/api/v1/companion/rules", {"action": "change", "id": "00000000", "rule": {}}).status_code, 404)
            self.assertEqual(self.post("/api/v1/companion/rules", {"action": "remove", "id": rule_id}).json()["removed"], 1)

    def test_preview_returns_text_and_publishes_nothing(self):
        self.on()
        prefs.update(ONE, {"authorized_sources": ["pc", "tasks"], "preferred_name": "Rashi"})
        with self.phone("dev1"), mock.patch("jarvis_server.companion_personal.real_sources", return_value=sources()), \
                mock.patch("jarvis_server.companion_personal.publish_event") as publish:
            reply = self.post("/api/v1/companion/briefing/preview", {"slot": "morning", "sections": ["pc", "tasks", "approvals"]})
        data = reply.json()
        self.assertEqual(reply.status_code, 200)
        self.assertIn("Battery 64%", data["text"])
        self.assertEqual(data["skipped"], [{"id": "approvals", "why": "not authorized"}])
        self.assertEqual((data["published"], data["spoken"]), (False, ""))
        publish.assert_not_called()

    # --- the dashboard
    def test_the_overview_lists_paired_phones_and_leftover_data_of_removed_ones(self):
        self.on()
        with mock.patch.object(app_devices, "devices", return_value=[
                {"id": "dev1", "name": "Pixel", "type": "phone", "online": True, "grants": ["assistant"]},
                {"id": "tab1", "name": "Tab", "type": "tablet", "online": False, "grants": []},
                {"id": "pc2", "name": "Laptop", "type": "pc", "online": True, "grants": []}]):
            prefs.update(ONE, {"update_categories": ["tasks"]})
            prefs.update("phone:gone", {"preferred_name": "Old"})
            data = self.get("/api/v1/companion/personal/overview").json()
        ids = {item["id"]: item for item in data["devices"]}
        self.assertEqual(set(ids), {"dev1", "tab1", "gone"})
        self.assertEqual(ids["dev1"]["prefs"]["update_categories"], ["tasks"])
        self.assertFalse(ids["gone"]["paired"])
        self.assertIn("pc_battery_percent", data["vocabulary"]["metrics"])
        self.assertEqual(self.post("/api/v1/companion/memory/delete", {"device": "gone", "everything": True, "confirmed": True}).json()["deleted"], 1)

    def test_history_degrades_when_the_event_store_is_not_there(self):
        self.on()
        with mock.patch("jarvis_server.companion_personal._events_api", lambda name: None):
            self.assertEqual(self.get("/api/v1/companion/personal/history").json(), {"supported": False, "events": []})
            self.assertEqual(self.post("/api/v1/companion/personal/history/clear", {}).json(), {"ok": False, "supported": False})

    def test_history_uses_the_event_store_when_present(self):
        self.on()
        store = mock.Mock(history=mock.Mock(return_value=[{"title": "x"}]), clear=mock.Mock())
        with mock.patch.dict(sys.modules, {"jarvis_core.companion_events": store}), mock.patch("jarvis_core.companion_events", store, create=True):
            self.assertEqual(self.get("/api/v1/companion/personal/history", device="dev1").json()["events"], [{"title": "x"}])
            self.assertTrue(self.post("/api/v1/companion/personal/history/clear", {"device": "dev1"}).json()["ok"])
        store.history.assert_called_once_with("dev1")
        store.clear.assert_called_once_with("dev1")
        self.assertEqual(self.post("/api/v1/companion/personal/history/clear", {"device": "../x"}).status_code, 400)
