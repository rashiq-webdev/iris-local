"""WCAG contrast of the desktop theme tokens (desktop/src/styles.css): small text needs 4.5:1 on every surface it sits on."""
import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "desktop" / "src" / "styles.css").read_text(encoding="utf-8")
SURFACES = ("--bg", "--panel", "--panel-2", "--panel-3")
TEXT_TOKENS = ("--text", "--muted", "--faint", "--accent-text", "--accent-soft", "--ok", "--warn", "--danger")
TINTED = (("--accent-text", "--accent-tint"), ("--ok", "--ok-tint"), ("--warn", "--warn-tint"), ("--danger", "--danger-tint"))
MIN = 4.5


def block(start):
    """The declarations of the first rule that begins with `start` (a selector text), as {token: value}."""
    index = CSS.index(start)
    body = CSS[CSS.index("{", index) + 1:CSS.index("}", index)]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))


def rgba(value):
    value = value.strip()
    if value.startswith("#"):
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5)) + (1.0,)
    m = re.match(r"rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\s*\)", value)
    return (int(m[1]), int(m[2]), int(m[3]), float(m[4]) if m[4] else 1.0)


def over(top, bottom):
    r, g, b, a = rgba(top)
    br, bg, bb, _ = rgba(bottom)
    return "#%02x%02x%02x" % tuple(round(c * a + d * (1 - a)) for c, d in ((r, br), (g, bg), (b, bb)))


def luminance(hex_color):
    channels = []
    for value in rgba(hex_color)[:3]:
        c = value / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def ratio(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def themes():
    root = block(":root {")
    dark = dict(root)
    light = {**root, **block(':root[data-theme="light"]')}
    system_text = CSS[CSS.index("@media (prefers-color-scheme: light)"):CSS.index(':root[data-theme="light"]')]
    system = {**root, **dict(re.findall(r"(--[\w-]+):\s*([^;]+);", system_text))}
    amoled = {**root, **block(':root[data-theme="amoled"]')}
    return {"dark": dark, "light": light, "system-light": system, "amoled": amoled}


class ThemeContrast(unittest.TestCase):
    def test_every_text_token_reaches_aa_on_every_surface_in_every_theme(self):
        for name, tokens in themes().items():
            for text in TEXT_TOKENS:
                for surface in SURFACES:
                    self.assertGreaterEqual(ratio(tokens[text], tokens[surface]), MIN, f"{name}: {text} on {surface}")

    def test_tinted_chips_reach_aa(self):
        for name, tokens in themes().items():
            for text, tint in TINTED:
                for surface in ("--panel", "--panel-2"):
                    background = over(tokens[tint], tokens[surface])
                    self.assertGreaterEqual(ratio(tokens[text], background), MIN, f"{name}: {text} on {tint} over {surface}")

    def test_the_accent_is_iris_cyan_on_dark_and_deep_cyan_on_light_with_readable_ink(self):
        for name, tokens in themes().items():
            light = name in ("light", "system-light")
            self.assertEqual(tokens["--accent"].lower(), "#0e7490" if light else "#22d3ee", name)
            self.assertGreaterEqual(ratio(tokens["--accent-ink"], tokens["--accent"]), MIN, name)
            self.assertGreaterEqual(ratio(tokens["--accent-ink"], tokens["--accent-hover"]), MIN, name)
            if not light:
                self.assertLess(luminance(tokens["--accent-ink"]), 0.05, f"{name}: ink on the accent must be dark")

    def test_white_text_on_the_danger_fill_reaches_aa(self):
        for name in ("light", "system-light"):
            self.assertGreaterEqual(ratio("#ffffff", themes()[name]["--danger-fill"]), MIN, name)

    def test_the_two_light_blocks_agree(self):
        t = themes()
        light_tokens = {k: v for k, v in t["light"].items() if k.startswith("--")}
        for key, value in t["system-light"].items():
            if key in light_tokens:
                self.assertEqual(value.strip().lower(), light_tokens[key].strip().lower(), key)

    def test_no_css_uses_the_fill_accent_as_text(self):
        css_dir = Path(__file__).resolve().parents[1] / "desktop" / "src"
        bad = []
        for path in list(css_dir.glob("*.css")) + list(css_dir.glob("views/*.css")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"(?<![-\w])color:\s*var\(--accent\)", line) or re.search(r"outline[^;{}]*var\(--accent\)", line):
                    bad.append(f"{path.name}:{number}")
        self.assertEqual(bad, [], "text and focus outlines must use --accent-text (the fill accent is too light on Light)")


if __name__ == "__main__":
    unittest.main()
