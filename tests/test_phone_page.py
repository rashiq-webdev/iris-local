"""The phone page (voice_call.html, shown in the Android app): every section belongs to exactly one tab."""
from pathlib import Path
import re
import unittest

PAGE = Path(__file__).resolve().parents[1] / "voice_call.html"


class PhoneTabTests(unittest.TestCase):
    def test_every_section_is_listed_on_a_tab(self):
        page = PAGE.read_text(encoding="utf-8")
        main = page[page.index('<main id="app"'):page.index("</main>")]
        sections = set(re.findall(r'<section class="panel[^"]*"[^>]*aria-label="([^"]+)"', main))
        table = re.search(r"const TAB_OF = \{(.*?)\};", page, re.S).group(1)
        listed = dict(re.findall(r'"([^"]+)":\s*"(home|screen|agents|pc|settings)"', table))
        self.assertTrue(sections)
        missing = sorted(sections - set(listed))
        self.assertEqual(missing, [], "these sections would show on every tab: add them to TAB_OF")


if __name__ == "__main__":
    unittest.main()
