# IRIS brand asset log

Written by `scripts/build_brand_assets.py` on 2026-12-07. Lane A of the IRIS rebrand (Jarvis 2.0, assistant name Iris).
Nothing here is wired into the desktop app, the Android app or the website yet, and no existing icon was replaced.
(`ASSET_PROVENANCE.md` is a separate file written elsewhere.)

> **Superseded 2026-12-07 for the mark itself.** The ring-and-fibres symbol drawn by this script's geometry is replaced
> by the owner-approved eye mark in `brand/iris/iris-mark.svg`, `iris-mark-mono.svg` and `iris-mark-small.svg`
> (generated design from Google Stitch, project 13663376062958508468; see `ASSET_PROVENANCE.md`). Every derived icon,
> favicon, launcher, notification and in-app logo is now built by `scripts/build_iris_logo_assets.py` from those three
> SVGs. The files listed below stay in the repository as the earlier asset set (wordmark, orbs, installer art, social
> images) and are no longer wired into any product surface.

## Provenance, applies to every file below

- Created: 2026-12-07. Original work created for this project by Claude (Claude Sonnet 5.5) at the owner's direction.
- Method: hand-written parametric geometry (circles, arcs, line segments, hand-drawn letter paths) in the build script.
  No AI image generator, no stock art, no traced or third-party artwork, no fonts. The wordmark is drawn letter by
  letter as paths and no SVG contains `<text>`, so there is no font licence to record. Taglines are intentionally not
  baked into artwork; set them live in the product's own UI font.
- Licence: original work, Apache-2.0 together with the project.
- Third-party marks: none were used or copied.
- Tools: Python 3.15.2; Pillow 13.0.0; Microsoft Edge 158.0.4370.61 (headless, used only to rasterise our own SVGs).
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
| `brand/iris/symbol/iris-symbol.svg` | Minimal symbol, for dark backgrounds | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/symbol/iris-symbol-light.svg` | Minimal symbol, darkened colours for white/light backgrounds | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/symbol/iris-symbol-micro.svg` | Simplified symbol for 16-48 px (no fibres or nodes) | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/symbol/iris-symbol-512.png` | Symbol PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/symbol/iris-symbol-1024.png` | Symbol PNG, transparent, large | 1024x1024 px | rasterised from SVG by script |
| `brand/iris/symbol/iris-symbol-light-512.png` | Light-background symbol PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/symbol/iris-symbol-micro-128.png` | Micro symbol PNG, transparent | 128x128 px | rasterised from SVG by script |
| `brand/iris/wordmark/iris-wordmark.svg` | Wordmark, hand-drawn letter paths, no font (light-on-dark) | 230x116 (viewBox units) | hand-authored paths via build script |
| `brand/iris/wordmark/iris-wordmark-920.png` | Wordmark PNG (light-on-dark), transparent | 920x464 px | rasterised from SVG by script |
| `brand/iris/wordmark/iris-wordmark-light.svg` | Wordmark, hand-drawn letter paths, no font (dark-on-light) | 230x116 (viewBox units) | hand-authored paths via build script |
| `brand/iris/wordmark/iris-wordmark-light-920.png` | Wordmark PNG (dark-on-light), transparent | 920x464 px | rasterised from SVG by script |
| `brand/iris/logo/iris-logo-primary.svg` | Primary logo, symbol + wordmark (dark backgrounds) | 627x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/logo/iris-logo-primary-1254.png` | Primary logo PNG (dark backgrounds), transparent | 1254x512 px | rasterised from SVG by script |
| `brand/iris/logo/iris-logo-primary-light.svg` | Primary logo, symbol + wordmark (light backgrounds) | 627x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/logo/iris-logo-primary-light-1254.png` | Primary logo PNG (light backgrounds), transparent | 1254x512 px | rasterised from SVG by script |
| `brand/iris/mono/iris-symbol-mono-black.svg` | One-colour (black) symbol | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/mono/iris-symbol-mono-black-512.png` | One-colour (black) symbol PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/mono/iris-logo-mono-black.svg` | One-colour (black) logo, symbol + wordmark | 627x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/mono/iris-logo-mono-black-1254.png` | One-colour (black) logo PNG, transparent | 1254x512 px | rasterised from SVG by script |
| `brand/iris/mono/iris-symbol-mono-white.svg` | One-colour (white) symbol | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/mono/iris-symbol-mono-white-512.png` | One-colour (white) symbol PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/mono/iris-logo-mono-white.svg` | One-colour (white) logo, symbol + wordmark | 627x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/mono/iris-logo-mono-white-1254.png` | One-colour (white) logo PNG, transparent | 1254x512 px | rasterised from SVG by script |
| `brand/iris/windows/iris-app-icon-full.svg` | App icon tile with the full symbol (frames 64 px and up) | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/windows/iris-app-icon-micro.svg` | App icon tile with the micro symbol (frames up to 48 px) | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/windows/frames/iris-16.png` | Windows icon frame 16 px | 16x16 px | rasterised from SVG by script |
| `brand/iris/windows/frames/iris-24.png` | Windows icon frame 24 px | 24x24 px | rasterised from SVG by script |
| `brand/iris/windows/frames/iris-32.png` | Windows icon frame 32 px | 32x32 px | rasterised from SVG by script |
| `brand/iris/windows/frames/iris-48.png` | Windows icon frame 48 px | 48x48 px | rasterised from SVG by script |
| `brand/iris/windows/frames/iris-64.png` | Windows icon frame 64 px | 64x64 px | rasterised from SVG by script |
| `brand/iris/windows/frames/iris-128.png` | Windows icon frame 128 px | 128x128 px | rasterised from SVG by script |
| `brand/iris/windows/frames/iris-256.png` | Windows icon frame 256 px | 256x256 px | rasterised from SVG by script |
| `brand/iris/windows/iris.ico` | Windows .ico, 7 frames 16/24/32/48/64/128/256 (PNG-compressed) | 16 / 24 / 32 / 48 / 64 / 128 / 256 px | assembled by script from the frame PNGs |
| `brand/iris/web/favicon.ico` | Legacy favicon .ico, frames 16/32/48 | 16 / 32 / 48 px | assembled by script from the frame PNGs |
| `brand/iris/tray/iris-tray-on-dark.svg` | System tray glyph for dark taskbars (one colour) | 24x24 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/tray/iris-tray-on-dark-16.png` | Tray icon 16 px (on-dark), transparent | 16x16 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-dark-20.png` | Tray icon 20 px (on-dark), transparent | 20x20 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-dark-24.png` | Tray icon 24 px (on-dark), transparent | 24x24 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-dark-32.png` | Tray icon 32 px (on-dark), transparent | 32x32 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-light.svg` | System tray glyph for light taskbars (one colour) | 24x24 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/tray/iris-tray-on-light-16.png` | Tray icon 16 px (on-light), transparent | 16x16 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-light-20.png` | Tray icon 20 px (on-light), transparent | 20x20 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-light-24.png` | Tray icon 24 px (on-light), transparent | 24x24 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/tray/iris-tray-on-light-32.png` | Tray icon 32 px (on-light), transparent | 32x32 px | rasterised from SVG by script (4x supersample) |
| `brand/iris/android/ic_iris_notification.svg` | Android small notification icon, 24dp white silhouette | 24x24 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/android/ic_iris_notification.xml` | Notification icon as Android vector drawable (24dp, #FFFFFF, transparent) | 24dp x 24dp | emitted from the same geometry by script |
| `brand/iris/android/ic_iris_notification-96.png` | Notification icon preview, white on transparent (4x) | 96x96 px | rasterised from SVG by script |
| `brand/iris/android/ic_launcher_foreground.svg` | Adaptive icon foreground layer, 108dp, symbol inside the 66dp safe zone | 108x108 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/android/ic_launcher_foreground.xml` | Adaptive foreground vector drawable (spectral arc becomes solid iris violet) | 108dp x 108dp | emitted from the same geometry by script |
| `brand/iris/android/ic_launcher_background.svg` | Adaptive icon background layer, 108dp, obsidian | 108x108 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/android/ic_launcher_background.xml` | Adaptive background vector drawable, 108dp | 108dp x 108dp | hand-authored XML via build script |
| `brand/iris/android/ic_launcher_monochrome.svg` | Android 13+ monochrome themed icon layer, 108dp, one colour, safe zone respected | 108x108 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/android/ic_launcher_monochrome.xml` | Themed icon layer vector drawable, 108dp | 108dp x 108dp | emitted from the same geometry by script |
| `brand/iris/android/ic_launcher_adaptive_example.xml` | Example adaptive-icon wiring (not applied) | n/a (resource XML) | hand-authored XML via build script |
| `brand/iris/android/adaptive-preview-guides.svg` | Both adaptive layers with the 66dp safe zone dashed | 108x108 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/android/adaptive-preview-432.png` | Adaptive icon preview PNG (4x) | 432x432 px | rasterised from SVG by script |
| `brand/iris/web/favicon.svg` | Website favicon (SVG) | 256x256 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/web/favicon-32.png` | Website favicon, 32 px | 32x32 px | rasterised from SVG by script |
| `brand/iris/web/apple-touch-icon.svg` | Apple touch icon source (full-bleed square, iOS rounds it) | 180x180 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/web/apple-touch-icon-180.png` | Apple touch icon 180 px, opaque | 180x180 px | rasterised from SVG by script |
| `brand/iris/splash/iris-splash.svg` | Splash screen artwork, portrait (no text; set the tagline live) | 1080x1920 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/splash/iris-splash-1080x1920.png` | Splash screen PNG | 1080x1920 px | rasterised from SVG by script |
| `brand/iris/installer/nsis-sidebar.svg` | NSIS wizard sidebar source | 164x314 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/installer/nsis-sidebar-164x314.png` | NSIS sidebar 164x314 (opaque) | 164x314 px | rasterised from SVG by script |
| `brand/iris/installer/nsis-sidebar-164x314.bmp` | NSIS sidebar as 24-bit BMP (MUI_WELCOMEFINISHPAGE_BITMAP) | 164x314 px | converted from the PNG by script |
| `brand/iris/installer/nsis-header.svg` | NSIS wizard header source (on white) | 150x57 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/installer/nsis-header-150x57.png` | NSIS header 150x57 (opaque white) | 150x57 px | rasterised from SVG by script |
| `brand/iris/installer/nsis-header-150x57.bmp` | NSIS header as 24-bit BMP (MUI_HEADERIMAGE_BITMAP) | 150x57 px | converted from the PNG by script |
| `brand/iris/orbs/iris-companion-orb.svg` | Floating Companion orb (7 shapes, no filters), 56dp at 2x | 112x112 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/orbs/iris-companion-orb-112.png` | Companion orb PNG (56dp at 2x) | 112x112 px | rasterised from SVG by script |
| `brand/iris/orbs/iris-companion-orb-224.png` | Companion orb PNG (112dp at 4x) | 224x224 px | rasterised from SVG by script |
| `brand/iris/orbs/iris-voice-orb-idle.svg` | Voice conversation orb, idle state (static frame, named layers) | 512x512 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/orbs/iris-voice-orb-idle-512.png` | Voice orb idle PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/orbs/iris-voice-orb-listening.svg` | Voice conversation orb, listening state (static frame, named layers) | 512x512 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/orbs/iris-voice-orb-listening-512.png` | Voice orb listening PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/orbs/iris-voice-orb-thinking.svg` | Voice conversation orb, thinking state (static frame, named layers) | 512x512 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/orbs/iris-voice-orb-thinking-512.png` | Voice orb thinking PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/orbs/iris-voice-orb-speaking.svg` | Voice conversation orb, speaking state (static frame, named layers) | 512x512 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/orbs/iris-voice-orb-speaking-512.png` | Voice orb speaking PNG, transparent | 512x512 px | rasterised from SVG by script |
| `brand/iris/help/iris-help-ai.svg` | Help AI icon: speech bubble around the micro iris | 128x128 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/help/iris-help-ai-64.png` | Help AI icon 64 px | 64x64 px | rasterised from SVG by script |
| `brand/iris/help/iris-help-ai-128.png` | Help AI icon 128 px | 128x128 px | rasterised from SVG by script |
| `brand/iris/social/iris-og-1200x630.svg` | Open Graph / link preview artwork source (no text, so nothing clips) | 1200x630 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/social/iris-og-1200x630.png` | Open Graph image 1200x630 | 1200x630 px | rasterised from SVG by script |
| `brand/iris/social/iris-social-square.svg` | Social square artwork source | 1080x1080 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/social/iris-social-square-1080.png` | Social square 1080x1080 | 1080x1080 px | rasterised from SVG by script |
| `brand/iris/social/iris-github-banner-1280x320.svg` | GitHub README banner source | 1280x320 (viewBox units) | hand-authored geometry via build script |
| `brand/iris/social/iris-github-banner-1280x320.png` | GitHub README banner 1280x320 | 1280x320 px | rasterised from SVG by script |

Date for all rows: 2026-12-07. Licence for all rows: original work, Apache-2.0. Third-party marks: none.

## Contrast check (WCAG 3:1 for graphical objects)

Computed in the script with the WCAG relative-luminance formula. Each symbol palette is checked on the surfaces it is
meant for: the dark palette on obsidian or surface, the light palette on white or the light theme background, and the
one-colour versions black on light or white on dark. The dark-palette cyan on white row is shown to document that it
fails and must not be used; use the light variant or the black mono logo there.

| Check | Pair | Ratio | Result |
|---|---|---|---|
| Symbol ring cyan on obsidian | #22D3EE on #080F1D | 10.60:1 | pass |
| Symbol ring cyan on surface | #22D3EE on #142133 | 8.97:1 | pass |
| Ice blue fibres/nodes on obsidian | #67E8F9 on #080F1D | 13.21:1 | pass |
| Iris violet on obsidian | #818CF8 on #080F1D | 6.42:1 | pass |
| Iris violet on surface | #818CF8 on #142133 | 5.44:1 | pass |
| Secondary violet on obsidian | #C084FC on #080F1D | 7.25:1 | pass |
| Wordmark text colour on obsidian | #DCE2F6 on #080F1D | 14.82:1 | pass |
| Light variant ring on white | #0E7490 on #FFFFFF | 5.36:1 | pass |
| Light variant ring on light theme bg | #0E7490 on #F3F6FA | 4.94:1 | pass |
| Light variant iris on white | #4F46E5 on #FFFFFF | 6.29:1 | pass |
| Light variant spectral end on white | #9333EA on #FFFFFF | 5.38:1 | pass |
| Mono black on white | #000000 on #FFFFFF | 21.00:1 | pass |
| Mono white on obsidian | #FFFFFF on #080F1D | 19.15:1 | pass |
| Tray white on dark taskbar (#202020) | #FFFFFF on #202020 | 16.29:1 | pass |
| Tray dark (#1B2433) on light taskbar (#F3F3F3) | #1B2433 on #F3F3F3 | 14.05:1 | pass |
| Adaptive foreground cyan on adaptive background | #22D3EE on #080F1D | 10.60:1 | pass |
| Notification white on dark shade (#303030) | #FFFFFF on #303030 | 13.20:1 | pass |
| Dark-palette cyan on white (NOT allowed, use light variant) | #22D3EE on #FFFFFF | 1.81:1 | info only |
| Success on obsidian (palette, info) | #22C55E on #080F1D | 8.41:1 | info only |
| Warning on obsidian (palette, info) | #F59E0B on #080F1D | 8.92:1 | info only |
| Error on obsidian (palette, info) | #EF4444 on #080F1D | 5.09:1 | info only |

## Verification

- Every file in the table exists, and every PNG/BMP/SVG has the stated size (Pillow for rasters, width/height attributes for SVG).
- Notification icon preview contains only pure white pixels plus fully transparent pixels (a single-colour silhouette).
- Tray icons contain transparent pixels. ICO frames: 16, 24, 32, 48, 64, 128, 256.
- Problems found by the last run: none.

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
- Companion orb: since 2026-12-08 (owner request) it is the code-drawn Iris eye, see `COMPANION_EYE.md`: it blinks every 4 to 7 s while idle (timer plus a 250 ms animation, no frame loop), looks around while thinking, and is a static eye under reduced motion. Earlier guidance (static, one 200 ms pulse) is superseded.
- Splash: fade the symbol in once (opacity 0 to 1, 250 ms); with reduced motion show it immediately.
- Do not animate stroke widths, blurs or filters. The artwork uses no filters, so it stays cheap to composite.
