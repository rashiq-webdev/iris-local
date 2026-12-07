"""The Iris logo (Google Stitch design, owner-approved) is applied on every platform.

Checks files, sizes and geometry only; nothing here starts Edge. Rebuild with scripts/build_iris_logo_assets.py.
"""
import json
import math
import re
import struct
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "desktop" / "src-tauri" / "icons"
STATIC = ROOT / "static" / "icons"
RES = ROOT / "android" / "app" / "src" / "main" / "res"
BRAND = ROOT / "brand" / "iris"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
ICO_SIZES = {16, 24, 32, 48, 64, 128, 256}


def ico_entries(path: Path):
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1)
    sizes = set()
    for i in range(count):
        w, h = struct.unpack_from("<BB", data, 6 + 16 * i)
        sizes.add((w or 256, h or 256))
    return sizes


class MastersAndFiles(unittest.TestCase):
    def test_masters_present_and_unchanged_in_shape(self):
        for name in ("iris-mark.svg", "iris-mark-mono.svg", "iris-mark-small.svg"):
            root = ET.fromstring((BRAND / name).read_text(encoding="utf-8"))
            self.assertEqual(root.get("viewBox"), "0 0 512 512", name)
        self.assertNotIn("<text", (BRAND / "iris-mark.svg").read_text(encoding="utf-8"))

    def test_required_files_exist(self):
        required = [
            *(ICONS / n for n in ("32x32.png", "64x64.png", "128x128.png", "128x128@2x.png", "icon.png", "icon.ico",
                                  "icon.icns", "StoreLogo.png")),
            *(STATIC / n for n in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "badge-96.png", "jarvis.ico",
                                   "favicon.ico", "favicon.svg", "apple-touch-icon.png")),
            *(RES / "drawable" / n for n in ("ic_launcher_foreground.xml", "ic_launcher_monochrome.xml", "ic_stat_jarvis.xml",
                                             "ic_iris_mark.xml", "ic_iris_mark_small.xml")),
            *(RES / f"mipmap-{d}" / "ic_launcher.png" for d in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi")),
            RES / "mipmap-anydpi-v26" / "ic_launcher.xml",
            ROOT / "website" / "app" / "icon.svg", ROOT / "website" / "app" / "favicon.ico",
            ROOT / "website" / "app" / "apple-icon.png", ROOT / "website" / "public" / "iris-mark.svg",
            ROOT / "desktop" / "src" / "ui" / "IrisMark.tsx",
        ]
        self.assertEqual([str(p) for p in required if not p.is_file()], [])


class RasterSizes(unittest.TestCase):
    def test_ico_files_have_every_size(self):
        for path in (ICONS / "icon.ico", STATIC / "jarvis.ico"):
            self.assertEqual({w for w, _ in ico_entries(path)}, ICO_SIZES, path.name)
        self.assertEqual({w for w, _ in ico_entries(STATIC / "favicon.ico")}, {16, 32, 48})
        self.assertEqual({w for w, _ in ico_entries(ROOT / "website" / "app" / "favicon.ico")}, {16, 32, 48})

    def test_png_dimensions_and_alpha(self):
        expect = {ICONS / "32x32.png": 32, ICONS / "64x64.png": 64, ICONS / "128x128.png": 128,
                  ICONS / "128x128@2x.png": 256, ICONS / "icon.png": 512, ICONS / "StoreLogo.png": 50,
                  STATIC / "icon-192.png": 192, STATIC / "icon-512.png": 512, STATIC / "icon-maskable-512.png": 512,
                  STATIC / "badge-96.png": 96, STATIC / "apple-touch-icon.png": 180,
                  ROOT / "website" / "app" / "apple-icon.png": 180}
        for n in (30, 44, 71, 89, 107, 142, 150, 284, 310):
            expect[ICONS / f"Square{n}x{n}Logo.png"] = n
        for d, px in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
            expect[RES / f"mipmap-{d}" / "ic_launcher.png"] = px
        for path, px in expect.items():
            with Image.open(path) as im:
                self.assertEqual(im.size, (px, px), path.name)
                self.assertEqual(im.mode, "RGBA", path.name)  # Tauri requires RGBA PNGs

    def test_icns_is_an_icns_container(self):
        self.assertEqual((ICONS / "icon.icns").read_bytes()[:4], b"icns")

    def test_badge_is_white_on_transparent(self):
        with Image.open(STATIC / "badge-96.png") as im:
            raw = im.tobytes()
        px = [tuple(raw[i:i + 4]) for i in range(0, len(raw), 4) if raw[i + 3] > 200]
        self.assertTrue(px)
        self.assertTrue(all(p[:3] == (255, 255, 255) for p in px))

    def test_maskable_is_full_bleed_with_mark_in_safe_zone(self):
        with Image.open(STATIC / "icon-maskable-512.png") as im:
            self.assertEqual(im.getpixel((0, 0))[3], 255)  # corners are painted, not transparent
            self.assertEqual(im.getpixel((511, 511))[3], 255)
            bg = im.getpixel((0, 0))[:3]
            far = 0.0
            for y in range(0, 512, 2):
                for x in range(0, 512, 2):
                    p = im.getpixel((x, y))
                    if sum(abs(a - b) for a, b in zip(p[:3], bg)) > 90:
                        far = max(far, math.hypot(x - 256, y - 256))
        self.assertLessEqual(far, 0.4 * 512)  # the maskable safe zone is a circle of 80% of the width

    def test_manifest_points_at_real_files(self):
        text = (ROOT / "jarvis_server" / "pages.py").read_text(encoding="utf-8")
        for src in re.findall(r'"src": "/static/icons/([^"]+)"', text):
            self.assertTrue((STATIC / src).is_file(), src)
        self.assertIn('"purpose": "maskable"', text)
        html = (ROOT / "voice_call.html").read_text(encoding="utf-8")
        for src in re.findall(r'href="/static/icons/([^"]+)"', html):
            self.assertTrue((STATIC / src).is_file(), src)


def _flatten_points(d: str):
    nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", d)]
    return list(zip(nums[0::2], nums[1::2]))


class AndroidVectors(unittest.TestCase):
    def _group(self, name):
        root = ET.fromstring((RES / "drawable" / name).read_text(encoding="utf-8"))
        group = root.find("group")
        self.assertIsNotNone(group)
        g = lambda k: float(group.get(ANDROID_NS + k))  # noqa: E731
        return root, group, g("scaleX"), g("translateX"), g("translateY")

    def test_adaptive_layers_stay_inside_the_safe_zone(self):
        for name in ("ic_launcher_foreground.xml", "ic_launcher_monochrome.xml"):
            _root, group, scale, tx, ty = self._group(name)
            self.assertEqual(float(_root.get(ANDROID_NS + "viewportWidth")), 108)
            far = 0.0
            for path in group.iter("path"):
                d = path.get(ANDROID_NS + "pathData")
                half = float(path.get(ANDROID_NS + "strokeWidth", 0)) / 2
                if "a" in d:  # a circle: M x,y a r,r ...
                    x0, y0, r = _flatten_points(d)[0] + (float(re.findall(r"a(-?[\d.]+)", d)[0]),)
                    cx, cy = x0 + r, y0
                    far = max(far, (math.hypot(cx * scale + tx - 54, cy * scale + ty - 54)) + (r + half) * scale)
                else:
                    for x, y in _flatten_points(d):
                        far = max(far, math.hypot(x * scale + tx - 54, y * scale + ty - 54) + half * scale)
            self.assertLessEqual(far, 33.0, f"{name} reaches {far:.1f} dp from the centre (safe zone radius 33 dp)")
            self.assertGreater(far, 25.0, f"{name} is too small to read")

    def test_launcher_wiring_keeps_names(self):
        root = ET.fromstring((RES / "mipmap-anydpi-v26" / "ic_launcher.xml").read_text(encoding="utf-8"))
        self.assertEqual(root.find("background").get(ANDROID_NS + "drawable"), "@color/jarvis_icon_background")
        self.assertEqual(root.find("foreground").get(ANDROID_NS + "drawable"), "@drawable/ic_launcher_foreground")
        self.assertEqual(root.find("monochrome").get(ANDROID_NS + "drawable"), "@drawable/ic_launcher_monochrome")
        self.assertIn("#080F1D", (RES / "values" / "colors.xml").read_text(encoding="utf-8").upper())
        manifest = (ROOT / "android/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:icon="@mipmap/ic_launcher"', manifest)
        self.assertIn('android:icon="@drawable/ic_stat_jarvis"', manifest)

    def test_notification_icon_is_pure_white(self):
        text = (RES / "drawable" / "ic_stat_jarvis.xml").read_text(encoding="utf-8")
        colours = set(re.findall(r'(?:fillColor|strokeColor|color)="(#[0-9A-Fa-f]{6,8})"', text))
        self.assertEqual({c.upper() for c in colours}, {"#FFFFFFFF"})
        self.assertNotIn("gradient", text)

    def test_in_app_vectors_are_full_colour_gradients(self):
        self.assertIn("gradient", (RES / "drawable" / "ic_iris_mark.xml").read_text(encoding="utf-8"))
        self.assertIn("#FF22D3EE", (RES / "drawable" / "ic_iris_mark_small.xml").read_text(encoding="utf-8"))


class DesktopComponent(unittest.TestCase):
    def test_react_component_paths_match_the_masters(self):
        tsx = (ROOT / "desktop" / "src" / "ui" / "IrisMark.tsx").read_text(encoding="utf-8")
        for name in ("iris-mark.svg", "iris-mark-small.svg"):
            for d in re.findall(r' d="([^"]+)"', (BRAND / name).read_text(encoding="utf-8")):
                self.assertIn(d, tsx, f"{name} path missing from IrisMark.tsx")
        self.assertNotRegex(tsx, r'(?:fill|stroke)=["{]\W*currentColor')

    def test_tauri_icon_list_still_references_existing_files(self):
        conf = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
        for icon in conf["bundle"]["icon"]:
            self.assertTrue((ROOT / "desktop/src-tauri" / icon).is_file(), icon)
        self.assertEqual(conf["identifier"], "local.jarvis.desktop")


if __name__ == "__main__":
    unittest.main()
