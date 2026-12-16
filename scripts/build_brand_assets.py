#!/usr/bin/env python3
"""Build the IRIS brand asset set under brand/iris/ and write docs/branding/ASSET_LOG.md.

Everything is original, parametric geometry written in this file (circles, arcs, lines, hand-drawn letter
paths). No fonts, stock art, image generators or third-party marks are used, and no text is set in any SVG.

Pipeline
  1. Emit SVG sources + Android vector-drawable XML from the geometry below (pure Python, no dependencies).
  2. Rasterise SVG -> PNG with Microsoft Edge headless (built into Windows; transparent background supported),
     supersampled and reduced with Pillow for small sizes. Pillow is the only Python dependency.
  3. Write multi-size .ico (hand-assembled PNG-in-ICO container) and NSIS .bmp files.
  4. Verify sizes, the notification silhouette and WCAG 3:1 contrast, then write the asset log.

Usage: python scripts/build_brand_assets.py [--no-raster]   (run from anywhere; paths are repo-relative)
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "brand" / "iris"
LOG = ROOT / "docs" / "branding" / "ASSET_LOG.md"
DATE = "2026-12-07"

# ---- palette (Obsidian Cyan Precision, IRIS rebrand) ----------------------------------------------------------
OBSIDIAN, SURFACE = "#080F1D", "#142133"
CYAN, ICE, VIOLET, PURPLE = "#22D3EE", "#67E8F9", "#818CF8", "#C084FC"
OK, WARN, ERR = "#22C55E", "#F59E0B", "#EF4444"
TEXT = "#DCE2F6"  # the desktop theme's --text
DARK = dict(ring=CYAN, fibre=ICE, coll=VIOLET, pupil=OBSIDIAN, catch=ICE, node=ICE, bg=OBSIDIAN,
            spec=(ICE, VIOLET, PURPLE), word=TEXT)
LIGHT = dict(ring="#0E7490", fibre="#0E7490", coll="#4F46E5", pupil="#0B1220", catch="#CFFAFE", node="#0E7490",
             bg="#FFFFFF", spec=("#0E7490", "#4F46E5", "#9333EA"), word="#0B1220")

REGISTRY: list[dict] = []
JOBS: list[dict] = []


def f(x: float) -> str:
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def write(rel: str, text: str) -> Path:
    p = OUT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def reg(rel: str, purpose: str, how: str, size: tuple[int, int] | None = None):
    REGISTRY.append(dict(file=rel, purpose=purpose, how=how, size=size))


AUTH = "hand-authored geometry via build script"
RAS = "rasterised from SVG by script"


# ---- geometry primitives --------------------------------------------------------------------------------------
def pol(cx, cy, r, a):  # a: degrees clockwise from 12 o'clock
    t = math.radians(a)
    return cx + r * math.sin(t), cy - r * math.cos(t)


def P_ring(cx, cy, r, sw, paint, op=1.0):
    return dict(k="ring", cx=cx, cy=cy, r=r, sw=sw, paint=paint, op=op)


def P_disc(cx, cy, r, paint, op=1.0):
    return dict(k="disc", cx=cx, cy=cy, r=r, paint=paint, op=op)


def P_arc(cx, cy, r, a1, a2, sw, paint):
    return dict(k="arc", cx=cx, cy=cy, r=r, a1=a1, a2=a2, sw=sw, paint=paint, op=1.0)


def P_lines(segs, sw, paint, op=1.0):
    return dict(k="lines", segs=segs, sw=sw, paint=paint, op=op)


def P_dischole(cx, cy, r, hx, hy, hr, paint):
    return dict(k="dischole", cx=cx, cy=cy, r=r, hx=hx, hy=hy, hr=hr, paint=paint, op=1.0)


def circ_d(cx, cy, r):
    return f"M{f(cx - r)} {f(cy)}a{f(r)} {f(r)} 0 1 0 {f(2 * r)} 0a{f(r)} {f(r)} 0 1 0 {f(-2 * r)} 0Z"


def arc_d(p):
    x1, y1 = pol(p["cx"], p["cy"], p["r"], p["a1"])
    x2, y2 = pol(p["cx"], p["cy"], p["r"], p["a2"])
    large = 1 if (p["a2"] - p["a1"]) % 360 > 180 else 0
    return f"M{f(x1)} {f(y1)}A{f(p['r'])} {f(p['r'])} 0 {large} 1 {f(x2)} {f(y2)}"


def lines_d(segs):
    return "".join(f"M{f(a)} {f(b)}L{f(c)} {f(d)}" for a, b, c, d in segs)


def svg_prim(p) -> str:
    k = p["k"]
    op = f' opacity="{f(p["op"])}"' if p.get("op", 1) != 1 else ""
    if k == "ring":
        return (f'<circle cx="{f(p["cx"])}" cy="{f(p["cy"])}" r="{f(p["r"])}" fill="none" '
                f'stroke="{p["paint"]}" stroke-width="{f(p["sw"])}"{op}/>')
    if k == "disc":
        return f'<circle cx="{f(p["cx"])}" cy="{f(p["cy"])}" r="{f(p["r"])}" fill="{p["paint"]}"{op}/>'
    if k == "arc":
        return (f'<path d="{arc_d(p)}" fill="none" stroke="{p["paint"]}" stroke-width="{f(p["sw"])}" '
                f'stroke-linecap="round"/>')
    if k == "lines":
        return (f'<path d="{lines_d(p["segs"])}" fill="none" stroke="{p["paint"]}" stroke-width="{f(p["sw"])}" '
                f'stroke-linecap="round"{op}/>')
    if k == "dischole":
        d = circ_d(p["cx"], p["cy"], p["r"]) + circ_d(p["hx"], p["hy"], p["hr"])
        return f'<path d="{d}" fill="{p["paint"]}" fill-rule="evenodd"/>'
    raise ValueError(k)


def vd_color(paint: str) -> str:
    # vector drawables use solid colours only: the spectral gradient collapses to iris violet
    return VIOLET if paint.startswith("url(") else paint.upper()


def vd_prim(p, i="    ") -> str:
    k = p["k"]
    c = vd_color(p["paint"])
    sa = f'\n{i}    android:strokeAlpha="{f(p["op"])}"' if p.get("op", 1) != 1 else ""
    if k == "ring":
        return (f'{i}<path\n{i}    android:pathData="{circ_d(p["cx"], p["cy"], p["r"])}"\n'
                f'{i}    android:strokeColor="{c}"\n{i}    android:strokeWidth="{f(p["sw"])}"{sa}/>')
    if k == "disc":
        fa = f'\n{i}    android:fillAlpha="{f(p["op"])}"' if p["op"] != 1 else ""
        return (f'{i}<path\n{i}    android:pathData="{circ_d(p["cx"], p["cy"], p["r"])}"\n'
                f'{i}    android:fillColor="{c}"{fa}/>')
    if k == "arc":
        return (f'{i}<path\n{i}    android:pathData="{arc_d(p)}"\n{i}    android:strokeColor="{c}"\n'
                f'{i}    android:strokeWidth="{f(p["sw"])}"\n{i}    android:strokeLineCap="round"/>')
    if k == "lines":
        return (f'{i}<path\n{i}    android:pathData="{lines_d(p["segs"])}"\n{i}    android:strokeColor="{c}"\n'
                f'{i}    android:strokeWidth="{f(p["sw"])}"\n{i}    android:strokeLineCap="round"{sa}/>')
    if k == "dischole":
        d = circ_d(p["cx"], p["cy"], p["r"]) + circ_d(p["hx"], p["hy"], p["hr"])
        return (f'{i}<path\n{i}    android:pathData="{d}"\n{i}    android:fillColor="{c}"\n'
                f'{i}    android:fillType="evenOdd"/>')
    raise ValueError(k)


def vd_doc(size: int, prims) -> str:
    body = "\n".join(vd_prim(p) for p in prims)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
            f'    android:width="{size}dp"\n    android:height="{size}dp"\n'
            f'    android:viewportWidth="{size}"\n    android:viewportHeight="{size}">\n{body}\n</vector>\n')


# ---- the symbol -----------------------------------------------------------------------------------------------
def symbol(variant: str, cx=128.0, cy=128.0, s=1.0, pal=DARK, mono="#000000"):
    """Iris symbol designed in 256 units, mapped to centre (cx,cy) at scale s. Outer edge radius is 119*s."""
    def X(v): return cx + (v - 128) * s
    def Y(v): return cy + (v - 128) * s
    out = []
    if variant == "full":
        out.append(P_ring(cx, cy, 114 * s, 10 * s, pal["ring"]))
        out.append(P_arc(cx, cy, 114 * s, 15, 75, 10 * s, "url(#spec)"))
        segs = []
        for i in range(60):
            r0 = 58 if i % 2 == 0 else 68
            (x1, y1), (x2, y2) = pol(cx, cy, r0 * s, i * 6), pol(cx, cy, 98 * s, i * 6)
            segs.append((x1, y1, x2, y2))
        out.append(P_lines(segs, 3 * s, pal["fibre"], 0.55))
        out.append(P_ring(cx, cy, 50 * s, 4 * s, pal["coll"]))
        out.append(P_disc(cx, cy, 40 * s, pal["pupil"]))
        out.append(P_disc(X(147), Y(108), 9 * s, pal["catch"]))
        for a in (135, 225, 315):
            nx, ny = pol(cx, cy, 114 * s, a)
            out.append(P_disc(nx, ny, 15 * s, pal["bg"]))
            out.append(P_disc(nx, ny, 8 * s, pal["node"]))
    elif variant == "micro":
        out.append(P_ring(cx, cy, 106 * s, 24 * s, pal["ring"]))
        out.append(P_disc(cx, cy, 68 * s, pal["coll"]))
        out.append(P_disc(cx, cy, 34 * s, pal["pupil"]))
        out.append(P_disc(X(143), Y(112), 13 * s, pal["catch"]))
    elif variant == "mono":
        out.append(P_ring(cx, cy, 114 * s, 10 * s, mono))
        segs = []
        for i in range(30):
            (x1, y1), (x2, y2) = pol(cx, cy, 60 * s, i * 12), pol(cx, cy, 98 * s, i * 12)
            segs.append((x1, y1, x2, y2))
        out.append(P_lines(segs, 4.5 * s, mono))
        out.append(P_ring(cx, cy, 50 * s, 5 * s, mono))
        out.append(P_dischole(cx, cy, 40 * s, X(147), Y(108), 10 * s, mono))
        for a in (135, 225, 315):
            nx, ny = pol(cx, cy, 114 * s, a)
            out.append(P_disc(nx, ny, 13 * s, mono))
    else:
        raise ValueError(variant)
    return out


def glyph(color="#FFFFFF"):
    """One-colour silhouette on a 24-unit canvas (notification, tray): ring + pupil with a catch-light cut-out."""
    return [P_ring(12, 12, 9.5, 2.2, color), P_dischole(12, 12, 4.8, 13.7, 10.3, 1.5, color)]


# ---- wordmark: hand-drawn letters, 100 units tall, ~214 wide ----------------------------------------------------
WM_W = 214.0


def wordmark(x, y, s, color) -> str:
    parts = [
        '<path d="M6 0V100"/>',                                    # I
        '<path d="M40 0V100"/>',                                   # R stem
        '<path d="M40 6H70A21 21 0 0 1 70 48H40"/>',               # R bowl
        f'<path d="M64 48H79L102 100H87Z" fill="{color}" stroke="none"/>',  # R leg, flat foot
        '<path d="M126 0V100"/>',                                  # I
        ('<path d="M206 24C206 14 196 6 184 6C170 6 162 14 162 25C162 38 174 42 184 50C196 57 208 60 208 74'
         'C208 87 198 94 184 94C170 94 162 86 162 74"/>'),         # S
    ]
    return (f'<g transform="translate({f(x)} {f(y)}) scale({f(s)})" fill="none" stroke="{color}" '
            f'stroke-width="12">' + "".join(parts) + "</g>")


# ---- SVG document helpers -------------------------------------------------------------------------------------
def defs_spec(pal) -> str:
    a, b, c = pal["spec"]
    return (f'<linearGradient id="spec" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/>'
            f'<stop offset="0.5" stop-color="{b}"/><stop offset="1" stop-color="{c}"/></linearGradient>')


def defs_tile() -> str:
    return (f'<radialGradient id="tile" cx="0.5" cy="0.42" r="0.75"><stop offset="0" stop-color="{SURFACE}"/>'
            f'<stop offset="1" stop-color="{OBSIDIAN}"/></radialGradient>')


def defs_line() -> str:
    return (f'<linearGradient id="line" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{CYAN}"/>'
            f'<stop offset="0.55" stop-color="{VIOLET}"/><stop offset="1" stop-color="{PURPLE}"/></linearGradient>')


def defs_glow(gx=0.5, gy=0.5, r=0.7, op=0.16) -> str:
    return (f'<radialGradient id="glow" cx="{gx}" cy="{gy}" r="{r}"><stop offset="0" stop-color="{CYAN}" '
            f'stop-opacity="{op}"/><stop offset="1" stop-color="{CYAN}" stop-opacity="0"/></radialGradient>')


def doc(w, h, body, defs="", title="", desc="", vb=None) -> str:
    vb = vb or f"0 0 {f(w)} {f(h)}"
    t = f"<title>{title}</title>" if title else ""
    d = f"<desc>{desc}</desc>" if desc else ""
    dd = f"<defs>{defs}</defs>" if defs else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{f(w)}" height="{f(h)}" role="img">'
            f'{t}{d}{dd}{body}</svg>\n')


def prims_svg(prims) -> str:
    return "".join(svg_prim(p) for p in prims)


def rings_bg(cx, cy, radii, op=0.12, sw=1.5) -> str:
    return "".join(f'<circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="none" stroke="{CYAN}" '
                   f'stroke-width="{f(sw)}" opacity="{f(op / (1 + i * 0.5))}"/>' for i, r in enumerate(radii))


def dark_bg(w, h) -> str:
    return (f'<rect width="{f(w)}" height="{f(h)}" fill="{OBSIDIAN}"/>'
            f'<rect width="{f(w)}" height="{f(h)}" fill="url(#glow)"/>')


def spectral_line(x, y, w, h=3) -> str:
    return f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" rx="{f(h / 2)}" fill="url(#line)"/>'


def lockup(pal, mono=None):
    """Symbol (256 tall) left, wordmark right. Returns body, width."""
    ws, wx = 1.5, 256 + 44
    wy = (256 - 100 * ws) / 2
    syms = symbol("mono", 128, 128, 1, pal, mono) if mono else symbol("full", 128, 128, 1, pal)
    return prims_svg(syms) + wordmark(wx, wy, ws, mono or pal["word"]), round(wx + WM_W * ws + 6)


# ---- raster ---------------------------------------------------------------------------------------------------
def find_edge() -> str | None:
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(p):
            return p
    return shutil.which("msedge")


def edge_version() -> str:
    e = find_edge()
    if not e:
        return "Edge not found"
    try:
        return subprocess.run([e, "--version"], capture_output=True, text=True, timeout=30,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except Exception:
        return "Edge (version unknown)"


def raster(svg, png, w, h, opaque=None, ss=None, bmp=None):
    JOBS.append(dict(svg=svg, png=png, w=w, h=h, opaque=opaque, ss=ss, bmp=bmp))


def render_jobs():
    edge = find_edge()
    if not edge:
        sys.exit("Microsoft Edge not found: cannot rasterise (SVG sources were still written).")
    tmp = Path(tempfile.mkdtemp(prefix="iris_raster_"))
    try:
        for j in JOBS:
            w, h = j["w"], j["h"]
            ss = j["ss"] or (4 if max(w, h) <= 64 else 2 if max(w, h) <= 200 else 1)
            W, H = w * ss, h * ss
            html = tmp / "page.html"
            html.write_text('<!doctype html><html><body style="margin:0;background:transparent">'
                            f'<img src="{(OUT / j["svg"]).resolve().as_uri()}" '
                            f'style="display:block;width:{W}px;height:{H}px"></body></html>', encoding="utf-8")
            shot = tmp / "shot.png"
            shot.unlink(missing_ok=True)
            subprocess.run([edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                            f"--user-data-dir={tmp / 'profile'}", "--force-device-scale-factor=1",
                            "--default-background-color=00000000", f"--window-size={max(W, 500)},{max(H, 500)}",
                            f"--screenshot={shot}", html.as_uri()], capture_output=True, timeout=120,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if not shot.exists():
                sys.exit(f"raster failed for {j['svg']}")
            im = Image.open(shot).convert("RGBA").crop((0, 0, W, H))
            if ss > 1:
                im = im.resize((w, h), Image.LANCZOS)
            if j["opaque"]:
                bg = Image.new("RGBA", (w, h), j["opaque"])
                bg.alpha_composite(im)
                im = bg
            dest = OUT / j["png"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            im.save(dest, optimize=True)
            if j["bmp"]:
                rgb = Image.new("RGB", (w, h), (255, 255, 255))
                rgb.paste(im, mask=im.split()[3])
                rgb.save(OUT / j["bmp"], format="BMP")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_ico(path: Path, images: list[Image.Image]):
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
    path.write_bytes(struct.pack("<HHH", 0, 1, len(blobs)) + ent + b"".join(d for _, _, d in blobs))


# ---- contrast -------------------------------------------------------------------------------------------------
def lum(h: str) -> float:
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# (name, fg, bg, graphic?) graphic=False rows are informational palette rows and are not pass/fail gated
CONTRAST_PAIRS = [
    ("Symbol ring cyan on obsidian", CYAN, OBSIDIAN, True), ("Symbol ring cyan on surface", CYAN, SURFACE, True),
    ("Ice blue fibres/nodes on obsidian", ICE, OBSIDIAN, True), ("Iris violet on obsidian", VIOLET, OBSIDIAN, True),
    ("Iris violet on surface", VIOLET, SURFACE, True), ("Secondary violet on obsidian", PURPLE, OBSIDIAN, True),
    ("Wordmark text colour on obsidian", TEXT, OBSIDIAN, True),
    ("Light variant ring on white", LIGHT["ring"], "#FFFFFF", True),
    ("Light variant ring on light theme bg", LIGHT["ring"], "#F3F6FA", True),
    ("Light variant iris on white", LIGHT["coll"], "#FFFFFF", True),
    ("Light variant spectral end on white", LIGHT["spec"][2], "#FFFFFF", True),
    ("Mono black on white", "#000000", "#FFFFFF", True), ("Mono white on obsidian", "#FFFFFF", OBSIDIAN, True),
    ("Tray white on dark taskbar (#202020)", "#FFFFFF", "#202020", True),
    ("Tray dark (#1B2433) on light taskbar (#F3F3F3)", "#1B2433", "#F3F3F3", True),
    ("Adaptive foreground cyan on adaptive background", CYAN, OBSIDIAN, True),
    ("Notification white on dark shade (#303030)", "#FFFFFF", "#303030", True),
    ("Dark-palette cyan on white (NOT allowed, use light variant)", CYAN, "#FFFFFF", False),
    ("Success on obsidian (palette, info)", OK, OBSIDIAN, False), ("Warning on obsidian (palette, info)", WARN, OBSIDIAN, False),
    ("Error on obsidian (palette, info)", ERR, OBSIDIAN, False),
]


# ---- asset definitions ----------------------------------------------------------------------------------------
def build():
    T = "IRIS"

    def tile(size, variant, rel, s):
        body = (f'<rect width="{size}" height="{size}" rx="{f(size * 0.225)}" fill="url(#tile)"/>' +
                prims_svg(symbol(variant, size / 2, size / 2, s * size / 256)))
        write(rel, doc(size, size, body, defs_tile() + defs_spec(DARK), T + " icon"))

    # -- symbol
    write("symbol/iris-symbol.svg", doc(256, 256, prims_svg(symbol("full")), defs_spec(DARK), T + " symbol"))
    reg("symbol/iris-symbol.svg", "Minimal symbol, for dark backgrounds", AUTH, (256, 256))
    write("symbol/iris-symbol-light.svg", doc(256, 256, prims_svg(symbol("full", pal=LIGHT)), defs_spec(LIGHT), T + " symbol"))
    reg("symbol/iris-symbol-light.svg", "Minimal symbol, darkened colours for white/light backgrounds", AUTH, (256, 256))
    write("symbol/iris-symbol-micro.svg", doc(256, 256, prims_svg(symbol("micro")), "", T + " symbol, small sizes"))
    reg("symbol/iris-symbol-micro.svg", "Simplified symbol for 16-48 px (no fibres or nodes)", AUTH, (256, 256))
    for svg, png, n, why in (("iris-symbol", "iris-symbol-512", 512, "Symbol PNG, transparent"),
                             ("iris-symbol", "iris-symbol-1024", 1024, "Symbol PNG, transparent, large"),
                             ("iris-symbol-light", "iris-symbol-light-512", 512, "Light-background symbol PNG, transparent"),
                             ("iris-symbol-micro", "iris-symbol-micro-128", 128, "Micro symbol PNG, transparent")):
        raster(f"symbol/{svg}.svg", f"symbol/{png}.png", n, n)
        reg(f"symbol/{png}.png", why, RAS, (n, n))

    # -- wordmark
    vb = "-8 -8 230 116"
    for tag, col, why in (("", TEXT, "light-on-dark"), ("-light", LIGHT["word"], "dark-on-light")):
        write(f"wordmark/iris-wordmark{tag}.svg", doc(230, 116, wordmark(0, 0, 1, col), "", T + " wordmark", vb=vb))
        reg(f"wordmark/iris-wordmark{tag}.svg", f"Wordmark, hand-drawn letter paths, no font ({why})", "hand-authored paths via build script", (230, 116))
        raster(f"wordmark/iris-wordmark{tag}.svg", f"wordmark/iris-wordmark{tag}-920.png", 920, 464)
        reg(f"wordmark/iris-wordmark{tag}-920.png", f"Wordmark PNG ({why}), transparent", RAS, (920, 464))

    # -- primary logo + mono
    for tag, pal, why in (("", DARK, "dark backgrounds"), ("-light", LIGHT, "light backgrounds")):
        body, W = lockup(pal)
        write(f"logo/iris-logo-primary{tag}.svg", doc(W, 256, body, defs_spec(pal), T + " logo"))
        reg(f"logo/iris-logo-primary{tag}.svg", f"Primary logo, symbol + wordmark ({why})", AUTH, (W, 256))
        raster(f"logo/iris-logo-primary{tag}.svg", f"logo/iris-logo-primary{tag}-{W * 2}.png", W * 2, 512)
        reg(f"logo/iris-logo-primary{tag}-{W * 2}.png", f"Primary logo PNG ({why}), transparent", RAS, (W * 2, 512))
    for name, col, pal in (("black", "#000000", LIGHT), ("white", "#FFFFFF", DARK)):
        write(f"mono/iris-symbol-mono-{name}.svg", doc(256, 256, prims_svg(symbol("mono", mono=col)), "", T + " symbol, one colour"))
        reg(f"mono/iris-symbol-mono-{name}.svg", f"One-colour ({name}) symbol", AUTH, (256, 256))
        raster(f"mono/iris-symbol-mono-{name}.svg", f"mono/iris-symbol-mono-{name}-512.png", 512, 512)
        reg(f"mono/iris-symbol-mono-{name}-512.png", f"One-colour ({name}) symbol PNG, transparent", RAS, (512, 512))
        body, W = lockup(pal, mono=col)
        write(f"mono/iris-logo-mono-{name}.svg", doc(W, 256, body, "", T + " logo, one colour"))
        reg(f"mono/iris-logo-mono-{name}.svg", f"One-colour ({name}) logo, symbol + wordmark", AUTH, (W, 256))
        raster(f"mono/iris-logo-mono-{name}.svg", f"mono/iris-logo-mono-{name}-{W * 2}.png", W * 2, 512)
        reg(f"mono/iris-logo-mono-{name}-{W * 2}.png", f"One-colour ({name}) logo PNG, transparent", RAS, (W * 2, 512))

    # -- Windows icon tiles + ICO frames
    tile(256, "full", "windows/iris-app-icon-full.svg", 0.78)
    reg("windows/iris-app-icon-full.svg", "App icon tile with the full symbol (frames 64 px and up)", AUTH, (256, 256))
    tile(256, "micro", "windows/iris-app-icon-micro.svg", 0.78)
    reg("windows/iris-app-icon-micro.svg", "App icon tile with the micro symbol (frames up to 48 px)", AUTH, (256, 256))
    for n in (16, 24, 32, 48, 64, 128, 256):
        svg = "windows/iris-app-icon-micro.svg" if n <= 48 else "windows/iris-app-icon-full.svg"
        raster(svg, f"windows/frames/iris-{n}.png", n, n)
        reg(f"windows/frames/iris-{n}.png", f"Windows icon frame {n} px", RAS, (n, n))
    reg("windows/iris.ico", "Windows .ico, 7 frames 16/24/32/48/64/128/256 (PNG-compressed)", "assembled by script from the frame PNGs")
    reg("web/favicon.ico", "Legacy favicon .ico, frames 16/32/48", "assembled by script from the frame PNGs")

    # -- tray + notification
    for tag, col in (("on-dark", "#FFFFFF"), ("on-light", "#1B2433")):
        write(f"tray/iris-tray-{tag}.svg", doc(24, 24, prims_svg(glyph(col)), "", T + " tray icon"))
        reg(f"tray/iris-tray-{tag}.svg", f"System tray glyph for {tag.replace('on-', '')} taskbars (one colour)", AUTH, (24, 24))
        for n in (16, 20, 24, 32):
            raster(f"tray/iris-tray-{tag}.svg", f"tray/iris-tray-{tag}-{n}.png", n, n)
            reg(f"tray/iris-tray-{tag}-{n}.png", f"Tray icon {n} px ({tag}), transparent", RAS + " (4x supersample)", (n, n))
    write("android/ic_iris_notification.svg", doc(24, 24, prims_svg(glyph()), "", T + " notification icon"))
    reg("android/ic_iris_notification.svg", "Android small notification icon, 24dp white silhouette", AUTH, (24, 24))
    write("android/ic_iris_notification.xml", vd_doc(24, glyph()))
    reg("android/ic_iris_notification.xml", "Notification icon as Android vector drawable (24dp, #FFFFFF, transparent)", "emitted from the same geometry by script")
    raster("android/ic_iris_notification.svg", "android/ic_iris_notification-96.png", 96, 96, ss=2)
    reg("android/ic_iris_notification-96.png", "Notification icon preview, white on transparent (4x)", RAS, (96, 96))

    # -- Android adaptive (108dp canvas, safe zone = 66dp circle, r=33; symbol outer radius 30)
    s = 30.0 / 119.0
    fg, mn = symbol("full", 54, 54, s), symbol("mono", 54, 54, s, mono="#000000")
    bgsvg = f'<rect width="108" height="108" fill="{OBSIDIAN}"/><circle cx="54" cy="46" r="52" fill="{SURFACE}" opacity="0.55"/>'
    write("android/ic_launcher_foreground.svg", doc(108, 108, prims_svg(fg), defs_spec(DARK), T + " adaptive foreground"))
    reg("android/ic_launcher_foreground.svg", "Adaptive icon foreground layer, 108dp, symbol inside the 66dp safe zone", AUTH, (108, 108))
    write("android/ic_launcher_foreground.xml", vd_doc(108, fg))
    reg("android/ic_launcher_foreground.xml", "Adaptive foreground vector drawable (spectral arc becomes solid iris violet)", "emitted from the same geometry by script")
    write("android/ic_launcher_background.svg", doc(108, 108, bgsvg, "", T + " adaptive background"))
    reg("android/ic_launcher_background.svg", "Adaptive icon background layer, 108dp, obsidian", AUTH, (108, 108))
    write("android/ic_launcher_background.xml",
          '<?xml version="1.0" encoding="utf-8"?>\n<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
          '    android:width="108dp"\n    android:height="108dp"\n    android:viewportWidth="108"\n    android:viewportHeight="108">\n'
          f'    <path\n        android:pathData="M0 0h108v108H0z"\n        android:fillColor="{OBSIDIAN}"/>\n'
          f'    <path\n        android:pathData="{circ_d(54, 46, 52)}"\n        android:fillColor="{SURFACE}"\n'
          '        android:fillAlpha="0.55"/>\n</vector>\n')
    reg("android/ic_launcher_background.xml", "Adaptive background vector drawable, 108dp", "hand-authored XML via build script")
    write("android/ic_launcher_monochrome.svg", doc(108, 108, prims_svg(mn), "", T + " themed icon layer"))
    reg("android/ic_launcher_monochrome.svg", "Android 13+ monochrome themed icon layer, 108dp, one colour, safe zone respected", AUTH, (108, 108))
    write("android/ic_launcher_monochrome.xml", vd_doc(108, mn))
    reg("android/ic_launcher_monochrome.xml", "Themed icon layer vector drawable, 108dp", "emitted from the same geometry by script")
    write("android/ic_launcher_adaptive_example.xml",
          '<?xml version="1.0" encoding="utf-8"?>\n<!-- Example for res/mipmap-anydpi-v26/ic_launcher.xml. NOT applied in the app yet. -->\n'
          '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
          '    <background android:drawable="@drawable/ic_launcher_background"/>\n'
          '    <foreground android:drawable="@drawable/ic_launcher_foreground"/>\n'
          '    <monochrome android:drawable="@drawable/ic_launcher_monochrome"/>\n</adaptive-icon>\n')
    reg("android/ic_launcher_adaptive_example.xml", "Example adaptive-icon wiring (not applied)", "hand-authored XML via build script")
    guides = (bgsvg + prims_svg(fg) +
              '<circle cx="54" cy="54" r="33" fill="none" stroke="#FFFFFF" stroke-width="0.4" stroke-dasharray="1.5 1.5" opacity="0.6"/>')
    write("android/adaptive-preview-guides.svg", doc(108, 108, guides, defs_spec(DARK), T + " adaptive preview"))
    reg("android/adaptive-preview-guides.svg", "Both adaptive layers with the 66dp safe zone dashed", AUTH, (108, 108))
    raster("android/adaptive-preview-guides.svg", "android/adaptive-preview-432.png", 432, 432)
    reg("android/adaptive-preview-432.png", "Adaptive icon preview PNG (4x)", RAS, (432, 432))

    # -- web
    tile(256, "micro", "web/favicon.svg", 0.84)
    reg("web/favicon.svg", "Website favicon (SVG)", AUTH, (256, 256))
    raster("web/favicon.svg", "web/favicon-32.png", 32, 32)
    reg("web/favicon-32.png", "Website favicon, 32 px", RAS, (32, 32))
    body = '<rect width="180" height="180" fill="url(#tile)"/>' + prims_svg(symbol("full", 90, 90, 0.78 * 180 / 256))
    write("web/apple-touch-icon.svg", doc(180, 180, body, defs_tile() + defs_spec(DARK), T + " touch icon"))
    reg("web/apple-touch-icon.svg", "Apple touch icon source (full-bleed square, iOS rounds it)", AUTH, (180, 180))
    raster("web/apple-touch-icon.svg", "web/apple-touch-icon-180.png", 180, 180, opaque=OBSIDIAN)
    reg("web/apple-touch-icon-180.png", "Apple touch icon 180 px, opaque", RAS, (180, 180))

    # -- splash
    sp = (dark_bg(1080, 1920) + rings_bg(540, 820, (330, 440, 560, 690)) + prims_svg(symbol("full", 540, 820, 1.6)) +
          wordmark(540 - WM_W * 1.4 / 2, 1130, 1.4, TEXT) + spectral_line(440, 1330, 200))
    write("splash/iris-splash.svg", doc(1080, 1920, sp, defs_glow(0.5, 0.43, 0.8, 0.2) + defs_spec(DARK) + defs_line(), T + " splash"))
    reg("splash/iris-splash.svg", "Splash screen artwork, portrait (no text; set the tagline live)", AUTH, (1080, 1920))
    raster("splash/iris-splash.svg", "splash/iris-splash-1080x1920.png", 1080, 1920)
    reg("splash/iris-splash-1080x1920.png", "Splash screen PNG", RAS, (1080, 1920))

    # -- installer
    side = (dark_bg(164, 314) + rings_bg(82, 118, (70, 100, 135), op=0.14, sw=1) + prims_svg(symbol("full", 82, 118, 0.5)) +
            wordmark(82 - WM_W * 0.4 / 2, 216, 0.4, TEXT) + spectral_line(52, 268, 60, 2))
    write("installer/nsis-sidebar.svg", doc(164, 314, side, defs_glow(0.5, 0.38, 0.8, 0.2) + defs_spec(DARK) + defs_line(), T + " installer sidebar"))
    reg("installer/nsis-sidebar.svg", "NSIS wizard sidebar source", AUTH, (164, 314))
    raster("installer/nsis-sidebar.svg", "installer/nsis-sidebar-164x314.png", 164, 314, opaque=OBSIDIAN, ss=2,
           bmp="installer/nsis-sidebar-164x314.bmp")
    reg("installer/nsis-sidebar-164x314.png", "NSIS sidebar 164x314 (opaque)", RAS, (164, 314))
    reg("installer/nsis-sidebar-164x314.bmp", "NSIS sidebar as 24-bit BMP (MUI_WELCOMEFINISHPAGE_BITMAP)", "converted from the PNG by script", (164, 314))
    hdr = ('<rect width="150" height="57" fill="#FFFFFF"/>' + prims_svg(symbol("micro", 30, 28.5, 0.17, LIGHT)) +
           wordmark(58, 14.5, 0.28, LIGHT["word"]))
    write("installer/nsis-header.svg", doc(150, 57, hdr, "", T + " installer header"))
    reg("installer/nsis-header.svg", "NSIS wizard header source (on white)", AUTH, (150, 57))
    raster("installer/nsis-header.svg", "installer/nsis-header-150x57.png", 150, 57, opaque="#FFFFFF", ss=4,
           bmp="installer/nsis-header-150x57.bmp")
    reg("installer/nsis-header-150x57.png", "NSIS header 150x57 (opaque white)", RAS, (150, 57))
    reg("installer/nsis-header-150x57.bmp", "NSIS header as 24-bit BMP (MUI_HEADERIMAGE_BITMAP)", "converted from the PNG by script", (150, 57))

    # -- Companion orb
    orb = ('<circle cx="56" cy="56" r="55" fill="url(#halo)"/><circle cx="56" cy="56" r="38" fill="url(#core)"/>'
           f'<circle cx="56" cy="56" r="38" fill="none" stroke="{CYAN}" stroke-width="4"/>'
           f'<circle cx="56" cy="56" r="21" fill="{VIOLET}"/><circle cx="56" cy="56" r="10.5" fill="{OBSIDIAN}"/>'
           f'<circle cx="60.5" cy="51.5" r="3.6" fill="{ICE}"/>')
    od = (f'<radialGradient id="halo"><stop offset="0.6" stop-color="{CYAN}" stop-opacity="0.34"/><stop offset="1" stop-color="{CYAN}" stop-opacity="0"/></radialGradient>'
          f'<radialGradient id="core" cx="0.5" cy="0.4" r="0.7"><stop offset="0" stop-color="{SURFACE}"/><stop offset="1" stop-color="{OBSIDIAN}"/></radialGradient>')
    write("orbs/iris-companion-orb.svg", doc(112, 112, orb, od, "IRIS companion orb", "Floating companion bubble, readable at 56dp"))
    reg("orbs/iris-companion-orb.svg", "Floating Companion orb (7 shapes, no filters), 56dp at 2x", AUTH, (112, 112))
    for n in (112, 224):
        raster("orbs/iris-companion-orb.svg", f"orbs/iris-companion-orb-{n}.png", n, n)
        reg(f"orbs/iris-companion-orb-{n}.png", f"Companion orb PNG ({n // 2}dp at {n // 56}x)", RAS, (n, n))

    # -- voice orb states: layer groups have ids so a host can animate transform/opacity only
    def vorb(state):
        halo_op = dict(idle=0.14, listening=0.3, thinking=0.18, speaking=0.26)[state]
        ring = dict(idle="#2BA9C0", listening=CYAN, thinking=VIOLET, speaking=ICE)[state]
        layers = [f'<g id="orb-halo" opacity="{halo_op}"><circle cx="256" cy="256" r="250" fill="url(#vhalo)"/></g>']
        if state == "listening":
            layers.append(f'<g id="orb-ripple"><circle cx="256" cy="256" r="196" fill="none" stroke="{CYAN}" stroke-width="3" opacity="0.5"/>'
                          f'<circle cx="256" cy="256" r="228" fill="none" stroke="{CYAN}" stroke-width="2" opacity="0.25"/></g>')
        if state == "thinking":
            layers.append(f'<g id="orb-orbit"><circle cx="256" cy="256" r="196" fill="none" stroke="{VIOLET}" stroke-width="6" '
                          'stroke-linecap="round" stroke-dasharray="190 150 90 190 120 140" opacity="0.95"/>'
                          f'<circle cx="256" cy="256" r="196" fill="none" stroke="{PURPLE}" stroke-width="6" stroke-linecap="round" '
                          'stroke-dasharray="1 1230" stroke-dashoffset="-640" opacity="0.9"/></g>')
        if state == "speaking":
            segs = []
            pat = [14, 30, 52, 34, 62, 40, 22, 46, 58, 28, 40, 66]
            for i in range(48):
                ln = pat[i % len(pat)] + (8 if i % 5 == 0 else 0)
                (x1, y1), (x2, y2) = pol(256, 256, 172, i * 7.5), pol(256, 256, 172 + ln, i * 7.5)
                segs.append((x1, y1, x2, y2))
            layers.append('<g id="orb-wave">' + svg_prim(P_lines(segs, 6, ICE, 0.85)) + "</g>")
        core = (f'<g id="orb-core"><circle cx="256" cy="256" r="150" fill="url(#vcore)"/>'
                f'<circle cx="256" cy="256" r="150" fill="none" stroke="{ring}" stroke-width="8"/>'
                f'<circle cx="256" cy="256" r="{56 if state == "thinking" else 66}" fill="none" stroke="{VIOLET}" stroke-width="5" opacity="0.8"/>'
                f'<circle cx="256" cy="256" r="{58 if state == "listening" else 50}" fill="{OBSIDIAN}"/>'
                f'<circle cx="276" cy="236" r="12" fill="{ICE}" opacity="0.95"/></g>')
        d = (f'<radialGradient id="vhalo"><stop offset="0.55" stop-color="{CYAN}"/><stop offset="1" stop-color="{CYAN}" stop-opacity="0"/></radialGradient>'
             f'<radialGradient id="vcore" cx="0.5" cy="0.4" r="0.75"><stop offset="0" stop-color="{SURFACE}"/><stop offset="1" stop-color="{OBSIDIAN}"/></radialGradient>')
        return doc(512, 512, "".join(layers) + core, d, f"IRIS voice orb, {state}")
    for st in ("idle", "listening", "thinking", "speaking"):
        write(f"orbs/iris-voice-orb-{st}.svg", vorb(st))
        reg(f"orbs/iris-voice-orb-{st}.svg", f"Voice conversation orb, {st} state (static frame, named layers)", AUTH, (512, 512))
        raster(f"orbs/iris-voice-orb-{st}.svg", f"orbs/iris-voice-orb-{st}-512.png", 512, 512)
        reg(f"orbs/iris-voice-orb-{st}-512.png", f"Voice orb {st} PNG, transparent", RAS, (512, 512))

    # -- Help AI icon
    bub = "M46 22H82A26 26 0 0 1 108 48V62A26 26 0 0 1 82 88H58L32 108L37 86A26 26 0 0 1 20 62V48A26 26 0 0 1 46 22Z"
    help_ = ('<rect width="128" height="128" rx="28" fill="url(#tile)"/>'
             f'<path d="{bub}" fill="none" stroke="{CYAN}" stroke-width="6" stroke-linejoin="round"/>' +
             prims_svg(symbol("micro", 64, 55, 0.17)) + f'<circle cx="101" cy="30" r="5" fill="{PURPLE}"/>')
    write("help/iris-help-ai.svg", doc(128, 128, help_, defs_tile(), "IRIS Help assistant", "Speech bubble holding the iris symbol"))
    reg("help/iris-help-ai.svg", "Help AI icon: speech bubble around the micro iris", AUTH, (128, 128))
    for n in (64, 128):
        raster("help/iris-help-ai.svg", f"help/iris-help-ai-{n}.png", n, n)
        reg(f"help/iris-help-ai-{n}.png", f"Help AI icon {n} px", RAS, (n, n))

    # -- social + banner
    def scene(w, h, cx, cy, s, wx, wy, ws, ringc, name, title, line, extra=""):
        body = (dark_bg(w, h) + rings_bg(*ringc) + extra + prims_svg(symbol("full", cx, cy, s)) +
                wordmark(wx, wy, ws, TEXT) + spectral_line(*line))
        write(name, doc(w, h, body, defs_glow(0.3, 0.5, 0.9, 0.18) + defs_spec(DARK) + defs_line(), title))
    scene(1200, 630, 290, 315, 1.2, 520, 245, 1.7, (290, 315, (190, 260, 340, 430)),
          "social/iris-og-1200x630.svg", "IRIS Open Graph image", (522, 445, 360, 4))
    reg("social/iris-og-1200x630.svg", "Open Graph / link preview artwork source (no text, so nothing clips)", AUTH, (1200, 630))
    raster("social/iris-og-1200x630.svg", "social/iris-og-1200x630.png", 1200, 630)
    reg("social/iris-og-1200x630.png", "Open Graph image 1200x630", RAS, (1200, 630))
    scene(1080, 1080, 540, 430, 2.0, 540 - WM_W * 1.5 / 2, 790, 1.5, (540, 430, (330, 440, 560, 700)),
          "social/iris-social-square.svg", "IRIS social square", (440, 960, 200, 4))
    reg("social/iris-social-square.svg", "Social square artwork source", AUTH, (1080, 1080))
    raster("social/iris-social-square.svg", "social/iris-social-square-1080.png", 1080, 1080)
    reg("social/iris-social-square-1080.png", "Social square 1080x1080", RAS, (1080, 1080))
    devices = "".join(f'<circle cx="{x}" cy="{y}" r="7" fill="{ICE}" opacity="0.8"/>' for x, y in ((1040, 90), (1150, 175), (1060, 250))) + \
        f'<path d="M1040 90L1150 175L1060 250" fill="none" stroke="{ICE}" stroke-width="1.5" opacity="0.35"/>'
    scene(1280, 320, 170, 160, 0.78, 330, 108, 1.04, (1150, 160, (110, 170, 230)),
          "social/iris-github-banner-1280x320.svg", "IRIS GitHub banner", (332, 244, 222, 3), extra=devices)
    reg("social/iris-github-banner-1280x320.svg", "GitHub README banner source", AUTH, (1280, 320))
    raster("social/iris-github-banner-1280x320.svg", "social/iris-github-banner-1280x320.png", 1280, 320)
    reg("social/iris-github-banner-1280x320.png", "GitHub README banner 1280x320", RAS, (1280, 320))


def finish_ico():
    fr = {n: Image.open(OUT / f"windows/frames/iris-{n}.png") for n in (16, 24, 32, 48, 64, 128, 256)}
    write_ico(OUT / "windows/iris.ico", [fr[n] for n in (16, 24, 32, 48, 64, 128, 256)])
    write_ico(OUT / "web/favicon.ico", [fr[n] for n in (16, 32, 48)])


# ---- verification + log ---------------------------------------------------------------------------------------
def verify():
    problems, dims = [], {}
    for r in REGISTRY:
        p = OUT / r["file"]
        if not p.exists():
            problems.append(f"missing {r['file']}")
            continue
        sfx = p.suffix
        if sfx in (".png", ".bmp"):
            with Image.open(p) as im:
                dims[r["file"]] = f"{im.width}x{im.height} px"
                if r["size"] and im.size != tuple(r["size"]):
                    problems.append(f"size {r['file']}: {im.size} != {r['size']}")
        elif sfx == ".ico":
            data = p.read_bytes()
            n = struct.unpack("<H", data[4:6])[0]
            dims[r["file"]] = " / ".join(str(data[6 + 16 * i] or 256) for i in range(n)) + " px"
        elif sfx == ".svg":
            m = re.search(r'width="([\d.]+)" height="([\d.]+)"', p.read_text(encoding="utf-8"))
            dims[r["file"]] = f"{m.group(1)}x{m.group(2)} (viewBox units)"
            if r["size"] and (round(float(m.group(1))), round(float(m.group(2)))) != tuple(r["size"]):
                problems.append(f"svg size {r['file']}")
        elif sfx == ".xml":
            m = re.search(r'android:width="(\d+)dp"', p.read_text(encoding="utf-8"))
            dims[r["file"]] = f"{m.group(1)}dp x {m.group(1)}dp" if m else "n/a (resource XML)"
    pn = OUT / "android/ic_iris_notification-96.png"
    if pn.exists():
        px = list(Image.open(pn).convert("RGBA").get_flattened_data())
        solid = {p[:3] for p in px if p[3] > 250}
        if solid != {(255, 255, 255)} or not any(p[3] == 0 for p in px):
            problems.append(f"notification silhouette not single-colour on transparent: {solid}")
    for tag in ("on-dark", "on-light"):
        for n in (16, 20, 24, 32):
            pp = OUT / f"tray/iris-tray-{tag}-{n}.png"
            if pp.exists() and not any(p[3] == 0 for p in Image.open(pp).convert("RGBA").get_flattened_data()):
                problems.append(f"tray {tag} {n} has no transparency")
    res = [(n, a, b, contrast(a, b), g) for n, a, b, g in CONTRAST_PAIRS]
    problems += [f"contrast {n}: {c:.2f}" for n, a, b, c, g in res if g and c < 3.0]
    return problems, res, dims


def write_log(problems, res, dims):
    import PIL
    py = ".".join(map(str, sys.version_info[:3]))
    rows = "\n".join(f"| `brand/iris/{r['file']}` | {r['purpose']} | {dims.get(r['file'], 'n/a')} | {r['how']} |" for r in REGISTRY)
    crow = "\n".join(f"| {n} | {a} on {b} | {c:.2f}:1 | {('pass' if c >= 3 else 'FAIL') if g else 'info only'} |" for n, a, b, c, g in res)
    text = f"""# IRIS brand asset log

Written by `scripts/build_brand_assets.py` on {DATE}. Lane A of the IRIS rebrand (Jarvis 2.0, assistant name Iris).
Nothing here is wired into the desktop app, the Android app or the website yet, and no existing icon was replaced.
(`ASSET_PROVENANCE.md` is a separate file written elsewhere.)

> **Superseded 2026-12-07 for the mark itself.** The ring-and-fibres symbol drawn by this script's geometry is replaced
> by the owner-approved eye mark in `brand/iris/iris-mark.svg`, `iris-mark-mono.svg` and `iris-mark-small.svg`
> (generated design from Google Stitch, project 13663376062958508468; see `ASSET_PROVENANCE.md`). Every derived icon,
> favicon, launcher, notification and in-app logo is now built by `scripts/build_iris_logo_assets.py` from those three
> SVGs. The files listed below stay in the repository as the earlier asset set (wordmark, orbs, installer art, social
> images) and are no longer wired into any product surface.

## Provenance, applies to every file below

- Created: {DATE}. Original work created for this project by Claude (Claude Sonnet 5.5) at the owner's direction.
- Method: hand-written parametric geometry (circles, arcs, line segments, hand-drawn letter paths) in the build script.
  No AI image generator, no stock art, no traced or third-party artwork, no fonts. The wordmark is drawn letter by
  letter as paths and no SVG contains `<text>`, so there is no font licence to record. Taglines are intentionally not
  baked into artwork; set them live in the product's own UI font.
- Licence: original work, Apache-2.0 together with the project.
- Third-party marks: none were used or copied.
- Tools: Python {py}; Pillow {PIL.__version__}; {edge_version()} (headless, used only to rasterise our own SVGs).
  The ICO container is assembled by the script; BMP files are encoded by Pillow.
- Rebuild: `python scripts/build_brand_assets.py` (Windows with Edge; `--no-raster` rewrites only SVG/XML sources and the log).
  Output is deterministic for a given Edge/Pillow version; expect a tiny anti-aliasing diff after a browser update.

## Design rationale

The mark is a stylised human iris seen head-on: a cyan outer ring, a field of fine radial fibres, an iris-violet
collarette ring, a dark pupil and one ice-blue catch-light. It reads as perception and attention without being eye
clip-art. Three small nodes sit on the outer ring (devices, connected). One short arc of that ring carries the spectral
gradient (ice, iris violet, secondary violet): it is the only place the rainbow appears, a restrained nod to Iris the
messenger goddess and to light refraction. Everything else keeps cyan as the primary accent, matching the Obsidian Cyan
Precision theme (surfaces #080F1D and #142133, accent #22D3EE).

- Small sizes (16 to 48 px, favicon, Companion orb): a simplified micro symbol drops fibres and nodes and uses a thick
  ring, a violet iris disc, pupil and catch-light, because fine detail turns to mud below about 48 px.
- Tray and notification icons: a one-colour silhouette (ring plus pupil with a catch-light cut-out) on transparent.
- Light backgrounds: cyan is darkened to #0E7490 (iris violet to #4F46E5, spectral end to #9333EA) to keep 3:1 against white.
- Wordmark: wide-tracked geometric capitals, uniform 12-unit stroke, drawn by hand; the R's foot is a flat parallelogram on the baseline.
- Adaptive icon: symbol outer radius 30dp inside the 66dp-diameter safe zone of the 108dp canvas. The vector-drawable
  foreground uses solid colours (the spectral arc becomes solid iris violet) because stroke gradients in vector drawables are unreliable across API levels.

## Originality check (not trademark clearance)

Deliberately steered away from: the Iris AI mark and the IRIS X AI mark (not copied or traced; no shared construction);
generic AI-assistant icons such as four-point sparkles, gradient stars, robot faces and neural-net node graphs (the Help
icon is a plain speech bubble around our own symbol, no sparkle); the Marvel / Stark HUD look (no arc-reactor rings, no
hexagon HUD, no J.A.R.V.I.S. blue-ring imagery); biometric and face-unlock iris glyphs; corporate eye logos and full
rainbow-ring marks of well-known tech brands (only one short spectral arc is used). This is a design-level self-review
only. It is not a trademark search and does not claim trademark clearance; do a proper search before a public launch.

## Assets

| File | Purpose | Dimensions | How created |
|---|---|---|---|
{rows}

Date for all rows: {DATE}. Licence for all rows: original work, Apache-2.0. Third-party marks: none.

## Contrast check (WCAG 3:1 for graphical objects)

Computed in the script with the WCAG relative-luminance formula. Each symbol palette is checked on the surfaces it is
meant for: the dark palette on obsidian or surface, the light palette on white or the light theme background, and the
one-colour versions black on light or white on dark. The dark-palette cyan on white row is shown to document that it
fails and must not be used; use the light variant or the black mono logo there.

| Check | Pair | Ratio | Result |
|---|---|---|---|
{crow}

## Verification

- Every file in the table exists, and every PNG/BMP/SVG has the stated size (Pillow for rasters, width/height attributes for SVG).
- Notification icon preview contains only pure white pixels plus fully transparent pixels (a single-colour silhouette).
- Tray icons contain transparent pixels. ICO frames: 16, 24, 32, 48, 64, 128, 256.
- Problems found by the last run: {', '.join(problems) if problems else 'none'}.

## Implementation notes (not yet applied)

- Android: copy `ic_launcher_*.xml` to `res/drawable/`, add `ic_launcher_adaptive_example.xml` as
  `res/mipmap-anydpi-v26/ic_launcher.xml`; use `ic_iris_notification.xml` for `setSmallIcon` (keep it white; set colour via the notification accent).
- Windows: `windows/iris.ico` for the executable and installer; the tray picks `on-dark` or `on-light` from the Windows
  `SystemUsesLightTheme` setting. NSIS: use the `.bmp` files for `MUI_HEADERIMAGE_BITMAP` and `MUI_WELCOMEFINISHPAGE_BITMAP`.
- Web: `favicon.svg` plus `favicon.ico` / `favicon-32.png`, `apple-touch-icon-180.png`; Open Graph image is `social/iris-og-1200x630.png`.

## Motion notes (guidance only; no animated asset ships and nothing runs while idle)

All motion is optional and state-triggered, and must be disabled when the OS or app reduce-motion setting is on
(`prefers-reduced-motion: reduce`, Android animator duration scale 0, the desktop app's `data-motion="reduced"`). In
reduced-motion mode show the static frame for the current state and let the state change itself carry the meaning.

- Voice orb: the SVGs expose layers `orb-halo`, `orb-core`, `orb-ripple` (listening), `orb-orbit` (thinking) and
  `orb-wave` (speaking). Animate only `transform` (scale, rotate) and `opacity` on those groups, `transform-origin: 50% 50%`,
  so work stays on the compositor. Suggested: idle = still; listening = ripple scale 0.96 to 1.04 with an opacity pulse, 1.6 s;
  thinking = orbit rotate 360 deg over 3 s linear; speaking = wave scale 0.94 to 1.06 following output level in 120 ms steps, core scale at most 1.03.
- Stop all orb animation when the window is hidden or backgrounded or the call ends. Never animate an idle or closed panel.
- Companion orb: static by default; a single 200 ms opacity/scale pulse when Iris wants attention, then stop. No looping.
- Splash: fade the symbol in once (opacity 0 to 1, 250 ms); with reduced motion show it immediately.
- Do not animate stroke widths, blurs or filters. The artwork uses no filters, so it stays cheap to composite.
"""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(text, encoding="utf-8", newline="\n")


def main():
    no_raster = "--no-raster" in sys.argv
    build()
    if not no_raster:
        render_jobs()
        finish_ico()
    problems, res, dims = verify()
    write_log(problems, res, dims)
    (OUT / "verification.json").write_text(json.dumps(
        dict(date=DATE, problems=problems, dims=dims, contrast={n: round(c, 2) for n, _, _, c, _ in res}), indent=2) + "\n",
        encoding="utf-8")
    print(f"{len(REGISTRY)} assets, {len(JOBS)} raster jobs, problems: {problems or 'none'}")
    return 1 if problems and not no_raster else 0


if __name__ == "__main__":
    sys.exit(main())
