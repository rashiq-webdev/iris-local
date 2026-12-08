"""Prompts and spoken text use the assistant-name constants (IRIS program P2a), and the strings that Python and Android
match word for word are pinned so one side cannot change without the other."""
from pathlib import Path
import sys
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import branding, speech  # noqa: E402

ANDROID = PROJECT / "android/app/src/main/java/com/jarvis/local"


def read(relative):
    return (PROJECT / relative).read_text(encoding="utf-8")


class ServerAndPhoneStrings(unittest.TestCase):
    def test_the_lock_screen_sentences_match_on_both_sides(self):
        kotlin = (ANDROID / "LockControl.kt").read_text(encoding="utf-8")
        api = read("jarvis_server/api_v1.py")
        # server (api_v1) f-strings, Android templates: the same words once the constants are filled in
        desktop = branding.DESKTOP_APP_NAME
        self.assertEqual(desktop, f"{branding.ASSISTANT_NAME} Desktop")
        for sentence in ("Controlling the lock screen is off. Turn it on in {d} > Settings.",
                         "Viewing the lock screen is off. Turn it on in {d} > Settings."):
            server = sentence.replace("{d}", "{ASSISTANT_NAME} Desktop")
            phone = sentence.replace("{d}", "${Branding.DESKTOP_APP}")
            self.assertIn(server, api)
            self.assertIn(phone, kotlin)
        self.assertIn('Paused("${Branding.ASSISTANT} is paused.")', kotlin)
        self.assertIn('return _error(f"{ASSISTANT_NAME} is paused.", 409)', api)

    def test_the_phone_still_recognises_the_paused_sentence_of_a_pc_that_was_not_updated(self):
        kotlin = (ANDROID / "LockControl.kt").read_text(encoding="utf-8")
        self.assertIn('error == "${Branding.ASSISTANT} is paused." || error == "${Branding.LEGACY_NAME} is paused."', kotlin)
        self.assertIn("status == 409 && !isPausedMessage(error)", kotlin)
        self.assertEqual(branding.LEGACY_NAME, "Jarvis")

    def test_phone_prompts_take_the_name_from_branding(self):
        self.assertIn('baseSystem = """You are ${Branding.ASSISTANT}, the user', (ANDROID / "PhoneBrain.kt").read_text(encoding="utf-8"))
        share = (ANDROID / "companion/access/ShareRequest.kt").read_text(encoding="utf-8")
        self.assertIn('SYSTEM_LINE = "You are ${Branding.ASSISTANT}. ', share)
        self.assertIn("import com.jarvis.local.Branding", share)


class PythonPrompts(unittest.TestCase):
    def test_the_system_prompts_use_the_constant(self):
        runtime = read("jarvis_core/runtime.py")
        self.assertIn('f"You are {ASSISTANT_NAME}, a local assistant', runtime)
        self.assertIn('f"You are {ASSISTANT_NAME}, the user', runtime)
        self.assertNotIn("You are Jarvis", runtime)

    def test_spoken_lines_and_greetings(self):
        from jarvis_live import agent

        self.assertEqual(agent.greeting("en", 9), f"Good morning, {branding.ASSISTANT_NAME} here. How can I help?")
        tamil = agent.greeting("ta", 9)
        self.assertIn(branding.ASSISTANT_NAME_TAMIL, tamil)
        self.assertNotIn(branding.LEGACY_NAME_TAMIL, tamil)
        from jarvis_server import live_voice

        self.assertEqual(live_voice.TAMIL_GREETING, tamil)     # the ready audio and the live greeting must be the same text

    def test_the_paused_message_is_one_sentence_everywhere(self):
        self.assertEqual(f"{branding.ASSISTANT_NAME} is paused.", "Iris is paused.")
        for module in ("jarvis_core/models.py", "jarvis_core/tooling.py", "jarvis_server/audio.py", "jarvis_server/screen.py"):
            self.assertIn("{ASSISTANT_NAME} is paused", read(module), module)

    def test_standalone_scripts_use_the_literal_name_and_import_nothing_from_jarvis_core(self):
        # these run outside the project folder (as SYSTEM, from ProgramData, or inside a hook): they cannot import branding
        for module, needle in (("unlock_agent.py", "Iris's helper"), ("claude_code_hook.py", "(Iris)"),
                               ("skills/android-adb-caller/scripts/make_call.py", '"Iris is paused"')):
            if not (PROJECT / module).exists():  # the unlock helper is in the owner's private build only
                continue
            text = read(module)
            self.assertIn(needle, text, module)
            self.assertNotIn("jarvis_core.branding", text, module)
        self.assertEqual(branding.ASSISTANT_NAME, "Iris")      # if the name changes, these three literals change with it


class OutboundText(unittest.TestCase):
    def test_the_retry_message_is_recognised_by_its_start_which_has_no_name_in_it(self):
        from jarvis_core import claude_retry

        head = claude_retry.MESSAGE[:30]       # claude_retry matches the prompt box against this prefix
        for name in (branding.ASSISTANT_NAME, branding.LEGACY_NAME):
            self.assertNotIn(name, head)
        self.assertIn(branding.ASSISTANT_NAME, claude_retry.MESSAGE)


class HudPage(unittest.TestCase):
    def test_the_page_names_come_from_placeholders_and_render_cleanly(self):
        from jarvis_server import pages

        raw = read("voice_call.html")
        self.assertIn("<title>@@ASSISTANT@@</title>", raw)
        self.assertIn("<h1>@@ASSISTANT_UPPER@@</h1>", raw)
        rendered = pages.render_brand(raw)
        self.assertNotIn("@@", rendered)
        self.assertIn(f"<h1>{branding.ASSISTANT_NAME.upper()}</h1>", rendered)
        self.assertNotIn("JARVIS", rendered)
        self.assertIn(f"<title>{branding.ASSISTANT_NAME}</title>", rendered)
        from tests.test_branding_guard import count_legacy

        self.assertEqual(count_legacy(PROJECT / "voice_call.html"), 0,
                         "the call page shows the old name outside the wake phrase (comments are exempt)")
        # the Tamil enrolment sample phrase says the new name, and so does the wake phrase
        self.assertIn(f'"{branding.ASSISTANT_NAME_TAMIL}, ', rendered)
        self.assertIn('start with "Hey Iris"', rendered)

    def test_the_service_worker_default_title(self):
        worker = read("static/sw.js")
        self.assertEqual(worker.count(f'"{branding.ASSISTANT_NAME}"'), 2)


class TamilName(unittest.TestCase):
    def test_python_and_desktop_agree(self):
        ts = read("desktop/src/branding.ts")
        self.assertIn(f'assistantTamil: "{branding.ASSISTANT_NAME_TAMIL}"', ts)

    def test_the_tamil_voice_reads_the_latin_name_as_the_tamil_spelling(self):
        # the MMS voice drops Latin letters, so a Tamil reply that says "Iris" would be silent at that word
        self.assertEqual(speech.TAMIL_LOANWORDS[branding.ASSISTANT_NAME.casefold()], branding.ASSISTANT_NAME_TAMIL)
        self.assertEqual(speech.TAMIL_LOANWORDS[branding.LEGACY_NAME.casefold()], branding.LEGACY_NAME_TAMIL)  # the wake word
        segments = speech.tamil_segments(f"நான் {branding.ASSISTANT_NAME}")
        self.assertEqual(segments, [("ta", f"நான் {branding.ASSISTANT_NAME_TAMIL}")])   # one Tamil run, nothing left to the English voice

    def test_the_tamil_wake_regexes_hear_the_new_name_only(self):
        # "Hey Iris" is the only wake phrase (2026-12-08): the Tamil spelling of Jarvis is gone from wakeword.py
        self.assertIn(branding.ASSISTANT_NAME_TAMIL, read("jarvis_core/wakeword.py"))
        self.assertNotIn(branding.LEGACY_NAME_TAMIL, read("jarvis_core/wakeword.py"))

    @unittest.skipUnless((speech.MMS_TAMIL_DIR / "config.json").exists(), "the Tamil voice is not installed here")
    def test_every_letter_of_the_tamil_name_is_known_to_the_voice(self):
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(str(speech.MMS_TAMIL_DIR), local_files_only=True)
        vocab = tokenizer.get_vocab()
        self.assertEqual([c for c in branding.ASSISTANT_NAME_TAMIL if c not in vocab], [])
        self.assertGreater(len(tokenizer(branding.ASSISTANT_NAME_TAMIL)["input_ids"]), 0)


if __name__ == "__main__":
    unittest.main()
