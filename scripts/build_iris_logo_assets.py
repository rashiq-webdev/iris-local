#!/usr/bin/env python3
"""Rebuild every derived Iris logo asset from the owner-approved SVG masters in brand/iris/.

Masters (committed, never edited by this script):
  brand/iris/iris-mark.svg        full colour, 512x512, gradient + soft glow
  brand/iris/iris-mark-small.svg  simplified for 17 to 48 px
  brand/iris/iris-mark-mono.svg   single colour (white), for monochrome uses

Derived by this script (all names the code already references are kept):
  desktop/src-tauri/icons/*       Tauri bundle icons (PNG set, icon.ico, icon.icns)
  android/app/src/main/res/...    launcher (adaptive foreground, monochrome, background colour, legacy mipmaps),
                                  notification icon, in-app mark vectors
  static/icons/*                  web page icons, PWA icons (any + maskable), favicon, badge
  website/app, website/public     favicon, apple icon and the header mark of the static site
  brand/iris/mark/*               PNG exports, tiny/notification/mono-small SVGs, previews, verification.json

Rendering is Microsoft Edge headless (transparent background) reduced with Pillow; no other dependency.
Usage: python scripts/build_iris_logo_assets.py            (run from anywhere; paths are repo-relative)
"""
from __future__ import annotations

import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "brand" / "iris"
MARK = BRAND / "mark"
RES = ROOT / "android" / "app" / "src" / "main" / "res"
ICONS = ROOT / "desktop" / "src-tauri" / "icons"
STATIC = ROOT / "static" / "icons"
SITE = ROOT / "website"
OBSIDIAN = "#080F1D"
OBSIDIAN_RGB = (8, 15, 29)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
SAFE_ZONE_DP = 33.0          # radius of the adaptive icon safe zone (66 dp of 108 dp)
FG_SCALE = 0.14              # SVG units (512) -> adaptive dp (108): the eye tips land at ~32 dp from the centre
SVG_NS = "http://www.w3.org/2000/svg"

TINY_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="Iris mark, 16 px">
  <defs>
    <linearGradient id="t-grad" x1="28" y1="256" x2="484" y2="256" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#22D3EE"/>
      <stop offset="55%" stop-color="#818CF8"/>
      <stop offset="100%" stop-color="#C084FC"/>
    </linearGradient>
  </defs>
  <path d="M 36 256 C 108 124, 200 100, 256 100 C 312 100, 404 124, 476 256 C 404 388, 312 412, 256 412 C 200 412, 108 388, 36 256 Z" fill="none" stroke="url(#t-grad)" stroke-width="44" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="256" cy="256" r="74" fill="#22D3EE"/>
</svg>
"""

# Notification / monochrome-small: eye outline, one ring and the pupil, heavy enough for a 24 dp status bar glyph.
NOTIF_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="Iris mark, notification">
  <path d="M 36 256 C 108 124, 200 100, 256 100 C 312 100, 404 124, 476 256 C 404 388, 312 412, 256 412 C 200 412, 108 388, 36 256 Z" fill="none" stroke="#FFFFFF" stroke-width="40" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="256" cy="256" r="84" fill="none" stroke="#FFFFFF" stroke-width="30"/>
  <circle cx="256" cy="256" r="30" fill="#FFFFFF"/>
</svg>
"""


# ---- file helpers ---------------------------------------------------------------------------------------------
def put(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def save_png(im: Image.Image, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    im.convert("RGBA").save(path, optimize=True)


def ico_bytes(images: list[Image.Image]) -> bytes:
    blobs = []
    for im in images:
        b = BytesIO()
        im.convert("RGBA").save(b, format="PNG", optimize=True)
        blobs.append((im.width, im.height, b.getvalue()))
    off = 6 + 16 * len(blobs)
    ent = b""
    for w, h, d in blobs:
        ent += struct.pack("<BBBBHHII", 0 if w >= 256 else w, 0 if h >= 256 else h, 0, 0, 1, 32, len(d), off)
        off += len(d)
    return struct.pack("<HHH", 0, 1, len(blobs)) + ent + b"".join(d for _, _, d in blobs)


# ---- rendering (Edge headless, transparent) -------------------------------------------------------------------
def find_edge() -> str:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists():
            return p
    found = shutil.which("msedge")
    if not found:
        sys.exit("Microsoft Edge not found: cannot rasterise.")
    return found


def edge_render(svg: Path, px: int, tmp: Path) -> Image.Image:
    html = tmp / "page.html"
    html.write_text('<!doctype html><html><body style="margin:0;background:transparent">'
                    f'<img src="{svg.resolve().as_uri()}" style="display:block;width:{px}px;height:{px}px"></body></html>',
                    encoding="utf-8")
    shot = tmp / "shot.png"
    shot.unlink(missing_ok=True)
    subprocess.run([find_edge(), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                    f"--user-data-dir={tmp / 'profile'}", "--force-device-scale-factor=1",
                    "--default-background-color=00000000", f"--window-size={max(px, 500)},{max(px, 500)}",
                    f"--screenshot={shot}", html.as_uri()], capture_output=True, timeout=120,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not shot.exists():
        sys.exit(f"raster failed for {svg}")
    return Image.open(shot).convert("RGBA").crop((0, 0, px, px))


class Marks:
    """The master renders, made once: full 1024, small 512, tiny 512, notification (white) 512."""

    def __init__(self, tmp: Path):
        put(MARK / "iris-mark-tiny.svg", TINY_SVG)
        put(MARK / "iris-mark-notification.svg", NOTIF_SVG)
        self.full = edge_render(BRAND / "iris-mark.svg", 1024, tmp)
        self.small = edge_render(BRAND / "iris-mark-small.svg", 512, tmp)
        self.tiny = edge_render(MARK / "iris-mark-tiny.svg", 512, tmp)
        self.notif = edge_render(MARK / "iris-mark-notification.svg", 512, tmp)
        self.mono = edge_render(BRAND / "iris-mark-mono.svg", 1024, tmp)

    def at(self, px: int) -> Image.Image:
        """Full colour mark on a transparent px x px canvas; 16 px uses eye + pupil, to 48 px the small variant."""
        src = self.tiny if px <= 16 else self.small if px <= 48 else self.full
        return src.resize((px, px), Image.LANCZOS)


def tile(marks: Marks, px: int, mark_frac=0.94, radius=0.22, bleed=False) -> Image.Image:
    """The mark on the obsidian tile (rounded corners, or a full-bleed square for maskable/touch icons)."""
    ss = 4
    base = Image.new("RGBA", (px * ss, px * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    if bleed:
        d.rectangle((0, 0, px * ss, px * ss), fill=OBSIDIAN_RGB + (255,))
    else:
        d.rounded_rectangle((0, 0, px * ss - 1, px * ss - 1), radius=int(px * ss * radius), fill=OBSIDIAN_RGB + (255,))
    base = base.resize((px, px), Image.LANCZOS)
    m = max(8, round(px * mark_frac))
    base.alpha_composite(marks.at(m), ((px - m) // 2, (px - m) // 2))
    return base


# ---- SVG -> Android vector drawable ---------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _argb(color: str, alpha: float = 1.0) -> str:
    c = color.lstrip("#").upper()
    return f"#{round(alpha * 255):02X}{c}"


def _circle_d(cx, cy, r) -> str:
    g = lambda v: f"{v:g}"  # noqa: E731
    return f"M{g(cx - r)},{g(cy)}a{g(r)},{g(r)} 0 1,0 {g(2 * r)},0a{g(r)},{g(r)} 0 1,0 {g(-2 * r)},0z"


def _gradients(root) -> dict:
    out = {}
    for g in root.iter(f"{{{SVG_NS}}}linearGradient"):
        stops = [(float(s.get("offset", "0").rstrip("%")) / (100 if s.get("offset", "0").endswith("%") else 1),
                  s.get("stop-color")) for s in g.findall(f"{{{SVG_NS}}}stop")]
        out[g.get("id")] = dict(x1=g.get("x1"), y1=g.get("y1"), x2=g.get("x2"), y2=g.get("y2"), stops=stops)
    return out


def svg_shapes(svg: Path, recolor: str | None = None, skip_glow=True) -> list[dict]:
    """Flatten an Iris SVG into shapes {d, fill, stroke, sw, op, cap, join}; g attributes are inherited."""
    root = ET.fromstring(svg.read_text(encoding="utf-8"))
    grads = _gradients(root)
    shapes: list[dict] = []

    def paint(v):
        if v is None or v == "none":
            return None
        if recolor:
            return recolor
        m = re.match(r"url\(#([^)]+)\)", v)
        return grads[m.group(1)] if m else v

    def walk(el, inh):
        for ch in el:
            name = _local(ch.tag)
            a = {**inh, **{k: v for k, v in ch.attrib.items() if k in
                           ("fill", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin")}}
            if name == "g":
                walk(ch, a)
            elif name in ("path", "circle"):
                fill = ch.get("fill", inh.get("fill", "#000000"))
                if skip_glow and fill.startswith("url(#") and "glow" in fill:
                    continue
                d = ch.get("d") if name == "path" else _circle_d(float(ch.get("cx")), float(ch.get("cy")),
                                                                float(ch.get("r")))
                shapes.append(dict(d=d, fill=paint(fill), stroke=paint(a.get("stroke")),
                                   sw=float(a.get("stroke-width", 1)), op=float(a.get("stroke-opacity", 1)),
                                   cap=a.get("stroke-linecap"), join=a.get("stroke-linejoin")))

    walk(root, {})
    return shapes


def _grad_xml(g: dict, attr: str, ind: str) -> str:
    items = "".join(f'\n{ind}        <item android:offset="{o:g}" android:color="{_argb(c)}" />' for o, c in g["stops"])
    return (f'{ind}<aapt:attr name="android:{attr}">\n{ind}    <gradient android:type="linear" '
            f'android:startX="{g["x1"]}" android:startY="{g["y1"]}" android:endX="{g["x2"]}" android:endY="{g["y2"]}">'
            f'{items}\n{ind}    </gradient>\n{ind}</aapt:attr>\n')


def vd_paths(shapes: list[dict], ind: str) -> str:
    out = ""
    for s in shapes:
        attrs = f'android:pathData="{s["d"]}"'
        inner = ""
        for key, val in (("fillColor", s["fill"]), ("strokeColor", s["stroke"])):
            if isinstance(val, dict):
                inner += _grad_xml(val, key, ind + "    ")
            elif val:
                attrs += f' android:{key}="{_argb(val)}"'
        if s["stroke"]:
            attrs += f' android:strokeWidth="{s["sw"]:g}"'
            if s["op"] != 1:
                attrs += f' android:strokeAlpha="{s["op"]:g}"'
            if s["cap"]:
                attrs += f' android:strokeLineCap="{s["cap"]}"'
            if s["join"]:
                attrs += f' android:strokeLineJoin="{s["join"]}"'
        out += (f"{ind}<path {attrs}>\n{inner}{ind}</path>\n" if inner else f"{ind}<path {attrs} />\n")
    return out


VD_HEAD = ('<?xml version="1.0" encoding="utf-8"?>\n<!-- {note} Generated by scripts/build_iris_logo_assets.py from '
           'brand/iris/{src}; do not edit by hand. -->\n<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
           '    xmlns:aapt="http://schemas.android.com/aapt"\n'
           '    android:width="{w}dp" android:height="{w}dp" android:viewportWidth="{vp}" android:viewportHeight="{vp}">\n')


def vd_mark(src: Path, w: int, note: str, recolor=None) -> str:
    return (VD_HEAD.format(note=note, src=src.name, w=w, vp=512) + vd_paths(svg_shapes(src, recolor), "    ")
            + "</vector>\n")


def vd_adaptive(src: Path, note: str, recolor=None) -> str:
    t = 54 - 256 * FG_SCALE
    return (VD_HEAD.format(note=note, src=src.name, w=108, vp=108)
            + f'    <group android:translateX="{t:.3f}" android:translateY="{t:.3f}" '
              f'android:scaleX="{FG_SCALE}" android:scaleY="{FG_SCALE}">\n'
            + vd_paths(svg_shapes(src, recolor), "        ") + "    </group>\n</vector>\n")


# ---- outputs --------------------------------------------------------------------------------------------------
def tauri(marks: Marks):
    for name, px in (("32x32.png", 32), ("64x64.png", 64), ("128x128.png", 128), ("128x128@2x.png", 256),
                     ("icon.png", 512), ("StoreLogo.png", 50)):
        save_png(tile(marks, px), ICONS / name)
    for px in (30, 44, 71, 89, 107, 142, 150, 284, 310):
        save_png(tile(marks, px), ICONS / f"Square{px}x{px}Logo.png")
    ico = [tile(marks, s, mark_frac=1.0 if s <= 32 else 0.94) for s in ICO_SIZES]
    (ICONS / "icon.ico").write_bytes(ico_bytes(ico))
    big = tile(marks, 1024)
    big.save(ICONS / "icon.icns", format="ICNS",
             sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
    (STATIC / "jarvis.ico").parent.mkdir(parents=True, exist_ok=True)
    (STATIC / "jarvis.ico").write_bytes(ico_bytes(ico))  # name kept: scripts/desktop-shortcut.ps1 uses it


def web(marks: Marks):
    save_png(tile(marks, 192), STATIC / "icon-192.png")
    save_png(tile(marks, 512), STATIC / "icon-512.png")
    save_png(tile(marks, 512, mark_frac=0.62, bleed=True), STATIC / "icon-maskable-512.png")
    save_png(tile(marks, 180, bleed=True, mark_frac=0.84), STATIC / "apple-touch-icon.png")
    badge = marks.notif.resize((96, 96), Image.LANCZOS)
    save_png(badge, STATIC / "badge-96.png")
    (STATIC / "favicon.ico").write_bytes(ico_bytes([tile(marks, s, mark_frac=1.0, radius=0.2) for s in (16, 32, 48)]))
    small = (BRAND / "iris-mark-small.svg").read_text(encoding="utf-8")
    inner = re.sub(r"^.*?<defs>", "<defs>", small, flags=re.S).replace("</svg>", "")
    fav = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">\n'
           f'  <rect width="512" height="512" rx="112" fill="{OBSIDIAN}"/>\n  <g transform="translate(14 14) scale(0.945)">\n'
           f'{inner}  </g>\n</svg>\n')
    put(STATIC / "favicon.svg", fav)
    # website (Next.js app-router file conventions + public/)
    put(SITE / "app" / "icon.svg", fav)
    (SITE / "app" / "favicon.ico").write_bytes((STATIC / "favicon.ico").read_bytes())
    save_png(tile(marks, 180, bleed=True, mark_frac=0.84), SITE / "app" / "apple-icon.png")
    (SITE / "public").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BRAND / "iris-mark.svg", SITE / "public" / "iris-mark.svg")


def android(marks: Marks):
    put(RES / "drawable" / "ic_launcher_foreground.xml",
        vd_adaptive(BRAND / "iris-mark.svg", "Adaptive launcher foreground: the Iris eye inside the 66 dp safe zone."))
    put(RES / "drawable" / "ic_launcher_monochrome.xml",
        vd_adaptive(BRAND / "iris-mark-mono.svg", "Themed (monochrome) launcher layer.", recolor="#FFFFFF"))
    put(RES / "drawable" / "ic_iris_mark.xml",
        vd_mark(BRAND / "iris-mark.svg", 48, "In-app Iris mark, full colour."))
    put(RES / "drawable" / "ic_iris_mark_small.xml",
        vd_mark(BRAND / "iris-mark-small.svg", 24, "In-app Iris mark for sizes up to 48 dp."))
    put(RES / "drawable" / "ic_stat_jarvis.xml",
        vd_mark(MARK / "iris-mark-notification.svg", 24,
                "Notification / tile / shortcut icon: pure white on transparent.", recolor="#FFFFFF"))
    put(RES / "mipmap-anydpi-v26" / "ic_launcher.xml",
        '<?xml version="1.0" encoding="utf-8"?>\n<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/jarvis_icon_background" />\n'
        '    <foreground android:drawable="@drawable/ic_launcher_foreground" />\n'
        '    <monochrome android:drawable="@drawable/ic_launcher_monochrome" />\n</adaptive-icon>\n')
    colors = RES / "values" / "colors.xml"
    text = colors.read_text(encoding="utf-8")
    colors.write_text(re.sub(r'(<color name="jarvis_icon_background">)#[0-9A-Fa-f]{6}', rf"\g<1>{OBSIDIAN}", text),
                      encoding="utf-8", newline="\n")
    for dens, px in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
        save_png(tile(marks, px, mark_frac=0.96, radius=0.2), RES / f"mipmap-{dens}" / "ic_launcher.png")


def exports(marks: Marks):
    for px in (1024, 512, 256):
        save_png(marks.full.resize((px, px), Image.LANCZOS), MARK / f"iris-mark-{px}.png")
    save_png(marks.mono.resize((512, 512), Image.LANCZOS), MARK / "iris-mark-mono-512.png")
    save_png(marks.notif, MARK / "iris-mark-notification-512.png")
    sheet(marks)
    adaptive_preview(marks)


def sheet(marks: Marks):
    """Contact sheet of the app icon at every size, on dark and light, for a visual check."""
    sizes = (16, 24, 32, 48, 64, 128, 256)
    pad = 16
    w = sum(sizes) + pad * (len(sizes) + 1)
    h = 2 * (256 + 2 * pad) + 2 * (96 + 2 * pad)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    y = 0
    for bg, mark_only in (((20, 28, 44, 255), False), ((245, 246, 250, 255), False), (OBSIDIAN_RGB + (255,), True),
                          ((245, 246, 250, 255), True)):
        band = 256 + 2 * pad if not mark_only else 96 + 2 * pad
        img.paste(Image.new("RGBA", (w, band), bg), (0, y))
        x = pad
        for s in sizes:
            if mark_only and s > 96:
                continue
            ic = marks.at(s) if mark_only else tile(marks, s)
            img.alpha_composite(ic, (x, y + band - pad - s))
            x += s + pad
        y += band
    save_png(img, MARK / "previews" / "contact-sheet.png")


def adaptive_preview(marks: Marks):
    """The adaptive foreground at 432 px (4x of 108 dp) over the obsidian layer, with the 66 dp safe circle."""
    s = 432
    base = Image.new("RGBA", (s, s), OBSIDIAN_RGB + (255,))
    m = round(512 * FG_SCALE * 4)
    base.alpha_composite(marks.full.resize((m, m), Image.LANCZOS), ((s - m) // 2, (s - m) // 2))
    d = ImageDraw.Draw(base)
    r = SAFE_ZONE_DP * 4
    d.ellipse((s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r), outline=(255, 255, 255, 120), width=2)
    save_png(base, MARK / "previews" / "adaptive-foreground-432.png")


# ---- measurement (also reproduced independently by tests/test_iris_logo_assets.py) ----------------------------
def eye_extent_units() -> float:
    """Furthest painted distance from the mark centre (SVG units) over every shape of the colour master."""
    far = 0.0
    for s in svg_shapes(BRAND / "iris-mark.svg"):
        half = s["sw"] / 2 if s["stroke"] else 0
        nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", s["d"])]
        if "a" in s["d"]:  # a circle written as two arcs: M x,y a r,r ...
            x0, y0, r = nums[0], nums[1], nums[2]
            far = max(far, math.hypot(x0 + r - 256, y0 - 256) + r + half)
        else:  # absolute M/C path: the anchors and control points bound the curve
            for x, y in zip(nums[0::2], nums[1::2]):
                far = max(far, math.hypot(x - 256, y - 256) + half)
    return far


def main():
    tmp = Path(tempfile.mkdtemp(prefix="iris_logo_"))
    try:
        marks = Marks(tmp)
        tauri(marks)
        web(marks)
        android(marks)
        exports(marks)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ext = eye_extent_units()
    info = dict(eye_extent_units=round(ext, 2), foreground_scale=FG_SCALE,
                foreground_radius_dp=round(ext * FG_SCALE, 2), safe_zone_radius_dp=SAFE_ZONE_DP)
    put(MARK / "verification.json", json.dumps(info, indent=2) + "\n")
    print(info)
    return 0


if __name__ == "__main__":
    sys.exit(main())
