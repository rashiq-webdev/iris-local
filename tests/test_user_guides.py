"""The commands and menu names in the guides people read exist and work as written.

Covers the website, the user part of README.md, and the in-app Help. A person who only has the app has no source
folder and Windows blocks scripts for them, so a command must be complete and must run a file the installer puts there.
"""
import json
import re
import unittest
from pathlib import Path

from scripts import stage_payload

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = (r'powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\OpenJarvisLocal\server\scripts' + "\\",          # in PowerShell
             r'powershell -NoExit -ExecutionPolicy Bypass -File "%LOCALAPPDATA%\OpenJarvisLocal\server\scripts' + "\\")  # Windows key + R


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def guides():
    """{path: text} of what a person without the source code reads."""
    pages = {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
             for pattern in ("*.mdx", "*.tsx", "*.ts") for path in (ROOT / "website/app").rglob(pattern)
             if path.parent.name not in ("building", "changelog")}  # building: for people with the source; changelog: history
    readme = read("README.md")
    pages["README.md"] = readme[:readme.index("## For developers")]
    for path in (ROOT / "help/kb").glob("*.json"):
        pages[f"help/kb/{path.name}"] = path.read_text(encoding="utf-8").replace(r'\"', '"')
    return pages


def kb_text():
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted((ROOT / "help/kb").glob("*.json")))


def sources():
    files = [path for folder, pattern in (("desktop/src", "*.ts*"), ("android/app/src/main/java", "*.kt"),
                                          ("android/app/src/main/res/values", "*.xml"))
             for path in (ROOT / folder).rglob(pattern) if ".test." not in path.name]
    return "\n".join(path.read_text(encoding="utf-8") for path in files).replace("&amp;", "&")


class UserGuidesTests(unittest.TestCase):
    def test_windows_commands_run_on_a_pc_with_only_the_app(self):
        staged = set(stage_payload.selected(stage_payload.tracked()))
        for path, text in guides().items():
            for match in re.finditer(r"[^\s`\"']*?([\w-]+\.ps1)", text):
                with self.subTest(path, script=match[1]):
                    before = text[:match.start(1)].replace("\\\\", "\\")
                    self.assertTrue(before.endswith(INSTALLED), "not a command that works for someone with only the app")
                    self.assertIn(f"scripts/{match[1]}", staged)

    def test_linux_commands_name_real_files_and_options(self):
        for path, text in {**guides(), "docs/linux/INSTALL_UBUNTU.md": read("docs/linux/INSTALL_UBUNTU.md")}.items():
            for script, rest in re.findall(r"scripts/linux/([\w.-]+\.(?:sh|py))([^\n`<;]*)", text):
                with self.subTest(path, script=script):
                    source = read(f"scripts/linux/{script}")
                    for option in re.findall(r"(?<!\S)--[\w-]+", rest):
                        self.assertIn(option, source)

    def test_menu_paths_exist(self):
        nav = read("desktop/src/nav.tsx")
        menu = set(re.findall(r'(?:label|title): "([^"]+)"', nav))
        source = sources()
        for path, text in guides().items():
            for bold in re.findall(r"\*\*([^*\n]+ [>›] [^*\n]+)\*\*", text):
                first, *rest = [part.strip() for part in re.split("[>›]", bold)]
                with self.subTest(path, menu=bold):
                    self.assertIn(first, menu)
                    if rest[0] == "Apps":  # Windows' own Settings, not ours
                        continue
                    for part in rest:
                        self.assertRegex(source, rf'["\'>`]\s*{re.escape(part)}(?:\s*["\'<`]| \()', part)
            for name in re.findall(r"(?:[Oo]pen|(?:^|[.\n] ?)In) \*\*([^*>›\n]+)\*\*", text):
                with self.subTest(path, menu=name):
                    self.assertIn(name, menu | {"Iris Desktop", "Iris"})

    def test_links_to_a_part_of_a_page_have_a_target(self):
        """The site gives headings no id by itself, so the target needs one written out."""
        site = ROOT / "website/app"
        for path, text in guides().items():
            for page, anchor in re.findall(r"\]\(/([\w/-]+)/#([\w-]+)\)", text):
                with self.subTest(path, link=f"/{page}/#{anchor}"):
                    target = next(file for file in (site / page).glob("page.*")).read_text(encoding="utf-8")
                    self.assertRegex(target, rf'id="{anchor}"')

    def test_help_says_nothing_only_the_source_code_has(self):
        text = kb_text()
        for wrong in ("No public release has been published", "பொது வெளியீடு இன்னும்", "settings script", "diagnostics command",
                      "uninstall script"):
            with self.subTest(wrong):
                self.assertNotIn(wrong, text)

    def test_help_buttons_name_real_screens(self):
        """The screen names in Help steps ("Open X", "In X") that the app does not have."""
        for path in sorted((ROOT / "help/kb").glob("*.json")):
            for article in json.loads(path.read_text(encoding="utf-8")).get("articles", []):
                for step in article["content"]["en"].get("steps", []):
                    with self.subTest(article["id"], step=step):
                        self.assertNotRegex(step, r"\b(?:[Oo]pen|[Ii]n) (?:the )?(?:Overview|Chat|Models|About|dashboard)\b(?! >)")


if __name__ == "__main__":
    unittest.main()
