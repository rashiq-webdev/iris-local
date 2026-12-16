"""Simple commands without a model (Jarvis 2.0 milestone 5.2: jarvis_core/router.py)."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import router, state  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


class MatchTests(unittest.TestCase):
    def test_simple_commands_are_recognised(self):
        cases = {
            "volume up": ("media_key", {"key": "volume_up", "times": 1}),
            "Turn the volume up by 5": ("media_key", {"key": "volume_up", "times": 5}),
            "volume down by three": ("media_key", {"key": "volume_down", "times": 3}),
            "make it louder please": ("media_key", {"key": "volume_up", "times": 1}),
            "turn it quieter": ("media_key", {"key": "volume_down", "times": 1}),
            "mute": ("media_key", {"key": "mute"}),
            "unmute the sound": ("media_key", {"key": "mute"}),
            "pause the music": ("media_key", {"key": "play_pause"}),
            "resume": ("media_key", {"key": "play_pause"}),
            "play": ("media_key", {"key": "play_pause"}),
            "next song": ("media_key", {"key": "next_track"}),
            "skip this song": ("media_key", {"key": "next_track"}),
            "previous track": ("media_key", {"key": "previous_track"}),
            "lock the PC": ("lock_computer", {}),
            "Hey Iris, lock my computer.": ("lock_computer", {}),
            "how much disk space is free?": ("disk_space", {}),
            "how much space do I have": ("disk_space", {}),
            "free disk space": ("disk_space", {}),
            "what's the GPU temperature?": ("gpu_metrics", {}),
            "how hot is my GPU": ("gpu_metrics", {}),
            "Check my GPU temperature": ("gpu_metrics", {}),
            "show me the GPU usage": ("gpu_metrics", {}),
            "check disk space": ("disk_space", {}),
            "open Spotify": ("open_app", {"name": "Spotify"}),
            "launch VS Code": ("open_app", {"name": "VS Code"}),
            "please open notepad++": ("open_app", {"name": "notepad++"}),
            "can you start Microsoft Edge": ("open_app", {"name": "Microsoft Edge"}),
            "open youtube.com": ("open_website", {"url": "youtube.com"}),
            "go to https://github.com/ollama/ollama": ("open_website", {"url": "https://github.com/ollama/ollama"}),
        }
        for text, (tool, args) in cases.items():
            found = router.match(text)
            self.assertIsNotNone(found, text)
            self.assertEqual(found[:2], (tool, args), text)

    def test_anything_more_goes_to_the_model(self):
        for text in (
            "open Spotify and play my liked songs",       # a second clause
            "lock the PC, then remind me in 10 minutes",
            "open the file report.pdf",                    # not an app
            "open my email",
            "open the settings for bluetooth",
            "open the project in VS Code",
            "what does the volume up key do on Linux",     # a question about it
            "why is my GPU so hot when gaming",
            "play kesariya on youtube",                     # play something specific
            "pause for a second and think about it",
            "next week's meetings",
            "mute Ali in the group chat",
            "how much space does the Downloads folder use",
            "write a poem about opening spotify every morning while the volume goes up slowly",
            "",
        ):
            self.assertIsNone(router.match(text), text)


class HandleTests(unittest.TestCase):
    """The router's calls go through the broker like the model's."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()
        self.pressed, self.opened = [], []
        self.tools = [
            ToolDef("media_key", "m", lambda key, times=1: self.pressed.append((key, times)) or {"ok": True, "key": key},
                    {"key": {"type": "string"}, "times": {"type": "integer"}}, ("key",), "routine"),
            ToolDef("open_app", "o", self.open_app, {"name": {"type": "string"}}, ("name",), "routine"),
            ToolDef("lock_computer", "l", lambda: {"ok": True}, risk=lambda args: Assessment("consequential", "Lock")),
            ToolDef("disk_space", "d", lambda: {"drive": "C:\\", "total_gib": 951.6, "free_gib": 212.3}),
        ]

    def open_app(self, name):
        if name.casefold() == "spotify":
            self.opened.append(name)
            return {"ok": True, "app": "Spotify"}
        raise LookupError(f"No installed app matches '{name}'")

    def handle(self, text, channel="phone", **kwargs):
        return router.handle(text, channel, tools=self.tools, **kwargs)

    def test_handled_without_a_model_and_spoken_plainly(self):
        self.assertEqual(self.handle("volume up by 3")[0], "Volume up.")
        self.assertEqual(self.pressed, [("volume_up", 3)])
        self.assertEqual(self.handle("open spotify")[0], "Opened Spotify.")
        self.assertEqual(self.handle("how much disk space is free")[0], "212 GB free of 952 GB on C:.")
        self.assertIn('"fast_command"', state.AUDIT.read_text(encoding="utf-8"))

    def test_what_the_tool_cant_do_goes_to_the_model(self):
        self.assertIsNone(self.handle("open Garageband"))     # no such app: the model may know what was meant
        self.assertIsNone(self.handle("tell me a joke"))      # not a simple command at all

    def test_the_brokers_rules_still_apply(self):
        asked = []
        reply = self.handle("lock the PC", confirmer=lambda summary: asked.append(summary) or False)
        self.assertEqual(asked, ["Lock"])                     # consequential: the user is asked, as always
        self.assertIn("declined", reply[0])
        state.pause()
        try:
            reply = self.handle("volume up")
            self.assertIn("paused", reply[0])
            self.assertEqual(self.pressed, [])                 # nothing pressed while paused
        finally:
            state.resume()
        state.save_settings({"mode": "safe"})
        self.assertIn("safe mode", self.handle("mute")[0])
        state.save_settings({"mode": "assistant"})
        stopped = state.start_request("phone")
        stopped.cancel()
        self.assertIn("stopped", self.handle("mute", cancel=stopped)[0])

    def test_it_can_be_turned_off(self):
        state.save_settings({"fast_commands": False})
        self.assertIsNone(self.handle("volume up"))


class AssistantTests(unittest.TestCase):
    def test_run_request_answers_simple_commands_without_building_a_model(self):
        import assistant

        with mock.patch.object(assistant.runtime, "build", side_effect=AssertionError("no model for this")), \
                mock.patch("jarvis_core.router.handle", return_value=("Volume up.", [{"name": "media_key",
                                                                                     "success": True,
                                                                                     "content": "{}"}])), \
                mock.patch.object(assistant.conversation, "add"):
            content, trace, groups = assistant.run_request("volume up", "m", "phone")
        self.assertEqual((content, groups), ("Volume up.", ["fast"]))


if __name__ == "__main__":
    unittest.main()


class InstantScreenCommandTests(unittest.TestCase):
    """Scroll, tabs, zoom, shortcuts and "again" run without a model on the window in front."""

    def setUp(self):
        patches = (mock.patch.object(router, "_front_window", return_value="4242"),
                   mock.patch.object(router, "_last_scroll", None))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.clock = [1000.0]
        patch = mock.patch.object(router, "_now", lambda: self.clock[0])
        patch.start()
        self.addCleanup(patch.stop)

    def test_scroll_press_and_zoom_phrases(self):
        cases = {
            "scroll down": ("scroll_window", {"window": "4242", "direction": "down", "amount": 3}),
            "Scroll up 7 please": ("scroll_window", {"window": "4242", "direction": "up", "amount": 7}),
            "scroll down a bit": ("scroll_window", {"window": "4242", "direction": "down", "amount": 2}),
            "hey iris scroll down a lot": ("scroll_window", {"window": "4242", "direction": "down", "amount": 8}),
            "page down": ("press_shortcut", {"window": "4242", "keys": "pagedown"}),
            "next tab": ("press_shortcut", {"window": "4242", "keys": "ctrl+tab"}),
            "previous tab": ("press_shortcut", {"window": "4242", "keys": "ctrl+shift+tab"}),
            "zoom in": ("press_shortcut", {"window": "4242", "keys": "ctrl+plus"}),
            "zoom out": ("press_shortcut", {"window": "4242", "keys": "ctrl+minus"}),
            "press ctrl+t": ("press_shortcut", {"window": "4242", "keys": "ctrl+t"}),
            "press Control + L": ("press_shortcut", {"window": "4242", "keys": "ctrl+l"}),
        }
        for text, expected in cases.items():
            found = router.match(text)
            self.assertIsNotNone(found, text)
            self.assertEqual((found[0], found[1]), expected, text)

    def test_media_next_is_not_taken_by_next_tab(self):
        self.assertEqual(router.match("next")[0], "media_key")
        self.assertEqual(router.match("next tab")[0], "press_shortcut")

    def test_only_allowed_keys_and_whole_simple_requests(self):
        for text in ("press alt+f4", "press delete", "press win+r", "press play", "scroll down and click login",
                     "scroll down the page to the pricing section", "zoom in on the chart and tell me the value"):
            self.assertIsNone(router.match(text), text)

    def test_no_window_in_front_goes_to_the_model(self):
        with mock.patch.object(router, "_front_window", return_value=None):
            for text in ("scroll down", "next tab", "press ctrl+t"):
                self.assertIsNone(router.match(text), text)

    def test_again_repeats_the_last_scroll_for_fifteen_seconds(self):
        self.assertIsNone(router.match("again"))                       # nothing to repeat: the normal "continue" path
        found = router.match("scroll down 6")
        self.assertEqual(found[2]({"ok": True, "scrolled": "down", "amount": 6}), "Scrolled.")
        self.clock[0] += 10
        again = router.match("again")
        self.assertEqual(again[:2], ("scroll_window", {"window": "4242", "direction": "down", "amount": 6}))
        self.assertEqual(router.match("a little more")[1]["amount"], 3)
        self.clock[0] += 6                                             # 16 s after the scroll
        self.assertIsNone(router.match("again"))
        self.assertIsNone(router.match("a little more"))

    def test_a_failed_scroll_is_not_remembered(self):
        found = router.match("scroll up")
        self.assertIsNone(found[2]({"ok": False}))
        self.assertIsNone(router.match("again"))

    def test_repeat_keeps_direction(self):
        router.match("scroll up 4")[2]({"ok": True, "scrolled": "up", "amount": 4})
        self.assertEqual(router.match("once more")[1], {"window": "4242", "direction": "up", "amount": 4})
