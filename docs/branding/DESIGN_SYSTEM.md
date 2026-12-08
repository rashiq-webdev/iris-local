# Branding design system: tokens, contrast, motion, asset list

Base commit `4864226`, 2026-12-07. Extends, and does not replace, `docs/product/DESIGN_SYSTEM.md` (which has stale
statements, see `docs/help/KNOWLEDGE_BASE.md` section 8, item 5). No assets are created in P0.

## 1. Tokens that exist today ("Obsidian Cyan Precision", 2026-12-01)

Sources: `desktop/src/styles.css:7-37` (dark), `:41-85` (light and system), `:89` onward (AMOLED); Android
`JarvisDesign.kt:53-72` (`JColors`, dark only) and `res/values/colors.xml`.

| Token | Dark value | Light value (desktop) | Android |
|---|---|---|---|
| canvas `--bg` | `#0B1220` | `#F3F6FA` | `Ground` `#0B1220` |
| panel `--panel` | `#121A2B` | `#FFFFFF` | `Card` `#121A2B` |
| panel-2, panel-3 | `#19202E`, `#232A39` | (own values) | `CardHigh` `#19202E`, `CardHighest` `#232A39` |
| line, line-strong | `#1F2A40`, `#2D3B59` | `#D6DFEA`, `#B9C6D6` | `Line`, `LineStrong` |
| text, muted, faint | `#DCE2F6`, `#BDC8D1`, `#87929A` | `#13202E`, `#5B6B7D`, `#6C7A8C` | same dark values |
| accent, soft, ink | `#38BDF8`, `#8ED5FF`, `#04202F` | `#0A84B8`, `#0A6F9C`, `#FFFFFF` | `Cyan`, `CyanSoft`, `OnCyan` |
| ok, warn | `#52E87C`, `#F5B942` | `#12895A`, `#A76B00` | `Green`, `Amber` |
| danger text, fill | `#FFB4AB`, `#E11D48` | `#C62F2F`, `#C62F2F` | `Red`, `RedFill` |
| radius, radius-sm, motion | 12 px, 8 px, 150 ms | same | 12 dp, 8 dp |
| font | Inter (bundled, SIL OFL), Segoe UI fallback | | Inter (`res/font`) |

Themes on desktop: system, light, dark (default, `theme.ts:31`), AMOLED. Android is dark only.

## 2. The brief's palette

| Role (proposed) | Hex | Notes |
|---|---|---|
| Base canvas | `#080F1D` | slightly deeper than today's `#0B1220` |
| Surface | `#142133` | between today's panel `#121A2B` and panel-2 `#19202E` |
| Primary (cyan) | `#22D3EE` | today's accent is `#38BDF8` (sky); this is more cyan-green |
| Primary soft | `#67E8F9` | for text and links on dark |
| Secondary 1 (indigo) | `#818CF8` | secondary accents, charts |
| Secondary 2 (violet) | `#C084FC` | voice and companion highlights |
| Success | `#22C55E` | |
| Warning | `#F59E0B` | |
| Danger | `#EF4444` | |

**Decision for the owner:** migrate the primary from `#38BDF8` to `#22D3EE` (a visible but small change, all via tokens)
or keep the current accent and adopt the rest. The tokens are named by role so either is one edit per platform.

## 3. Contrast (WCAG 2.x relative luminance, computed, not estimated)

Method: sRGB to linear, `L = 0.2126 R + 0.7152 G + 0.0722 B`, ratio `(L1 + 0.05) / (L2 + 0.05)`. Thresholds: 4.5 normal text,
3.0 large text (18 pt, or 14 pt bold) and UI components.

On dark surfaces:

| Foreground | on `#080F1D` | on `#142133` | on today's `#0B1220` | on today's `#121A2B` |
|---|---|---|---|---|
| `#22D3EE` cyan | 10.60 | 8.97 | 10.36 | 9.62 |
| `#67E8F9` cyan soft | 13.21 | 11.19 | 12.92 | 11.99 |
| `#818CF8` indigo | 6.42 | 5.44 | 6.28 | 5.83 |
| `#C084FC` violet | 7.25 | 6.14 | 7.09 | 6.58 |
| `#22C55E` success | 8.41 | 7.12 | 8.22 | 7.63 |
| `#F59E0B` warning | 8.92 | 7.55 | 8.72 | 8.09 |
| `#EF4444` danger | 5.09 | 4.31 | 4.98 | 4.62 |
| `#FFFFFF` | 19.15 | 16.22 | 18.72 | 17.38 |
| today `#DCE2F6` text | 14.82 | 12.55 | 14.49 | 13.45 |
| today `#BDC8D1` muted | 11.26 | 9.53 | 11.01 | 10.22 |
| today `#87929A` faint | 6.03 | 5.10 | 5.89 | 5.47 |

Findings:
- **`#EF4444` danger text on `#142133` is 4.31, below 4.5.** Use it for icons, borders and large or bold text on the surface,
  and use the lighter danger text tone (today's `#FFB4AB`, 9.55 on `#142133`) for small text.
- Text on filled buttons: dark ink `#080F1D` on `#22D3EE` is 10.60, on `#22C55E` 8.41, on `#F59E0B` 8.92, on `#818CF8` 6.42,
  on `#C084FC` 7.25, on `#EF4444` 5.09. **White on `#818CF8` is only 2.98 and white on `#EF4444` is 3.76: do not use white
  text on those fills.** White on today's `#E11D48` destructive fill is 4.70 (passes).
- Today's accent ink `#04202F` on `#38BDF8` is 7.82.

On light surfaces (`#F3F6FA` canvas):

| Foreground | Ratio | Verdict |
|---|---|---|
| today text `#13202E` | 15.21 | pass |
| today muted `#5B6B7D` | 5.04 | pass |
| today faint `#6C7A8C` | 4.04 | **fails 4.5** for small text |
| today accent `#0A84B8` | 3.87 on canvas, 4.20 on white (white text on it 4.20) | **fails 4.5**; passes 3.0 for large text and components |
| today ok `#12895A` | 4.08 | **fails 4.5** |
| today warn `#A76B00` | 4.08 | **fails 4.5** |
| proposed light primary `#0E7490` | 4.94 on canvas, 5.36 on white | pass |
| `#22D3EE` as text or fill border on light | 1.67 | never use as text on light |
| `#4F46E5` indigo (light variant) | 5.80 | pass |
| `#7C3AED` violet (light variant) | 5.26 | pass |
| `#15803D` success (light variant) | 4.63 | pass |
| `#B45309` warning (light variant) | 4.63 | pass |
| `#B91C1C` danger (light variant) | 5.97 | pass |

So the existing light theme has four small-text tokens below AA; `DESIGN_SYSTEM.md` in `docs/product` says body text meets AA,
which is true for body text only. Fix in P2 by adopting the light variants above (all computed here, not yet seen on screen).

## 4. Motion rules

1. **No idle animation** (owner exception 2026-12-08: the Companion eye blinks every 4 to 7 s, event-driven and off under reduced motion, see `COMPANION_EYE.md`). Nothing else moves unless the user acted or the assistant is actually listening, thinking or
   speaking. Today's Visualizer and orb already follow this in intent; the rule becomes a test.
2. **Reduced motion everywhere.** Desktop: `prefers-reduced-motion` is honoured in 4 desktop files (`git grep -c` found 5 matches:
   `styles.css` 2, `ui/Visualizer.tsx` 1, `AiHub.css` 1, `Chat.css` 1) and there is an in-app switch (`theme.ts`
   `jarvis.reducedMotion`). Android: respect the system animation scale (`CompanionSetupActivity.kt:191` already states
   that with animations removed the orb never moves).
3. Durations: 150 ms for state changes (existing `--motion`), at most 300 ms for panels, orb states 400 to 600 ms; easing
   ease-out; never loop faster than 1 Hz; looping states (listening) pause after 60 s of no input.
4. Hidden or minimised windows stop all animation (the Visualizer already handles hidden windows; keep the rule for WebGL, noted in `docs/product/DESIGN_SYSTEM.md`).
5. No parallax, no auto-playing video, no sound without a user action.

## 5. Type, spacing, shape

Inter 400, 500, 600 (bundled, OFL, `desktop/src/fonts`, `android/.../res/font`), 15 px base on desktop, line height 1.45,
spacing in 0.25 rem steps, radius 12 and 8, 1 px hairlines. Tamil text must use a font with Tamil coverage (system Tamil UI
fonts; Inter has no Tamil glyphs), tested at the same sizes.

## 6. Asset list (to be created in P2; not created now)

Original vector sources (SVG, one master per mark) plus exports:

| Asset | Sizes and format | Notes |
|---|---|---|
| Logo mark, horizontal lockup, stacked lockup | SVG master; PNG 512, 1024 | dark, light and mono variants |
| Windows app icon | ICO with 16, 24, 32, 48, 64, 128, 256 px; `desktop/src-tauri/icons/*` set (existing sizes: 32, 64, 128, 128@2x, Square 30 to 310, StoreLogo, icns, ico) regenerated | replaces the files in that folder |
| Tray icon | 16 and 32 px, light and dark variants, monochrome-safe | |
| Android launcher icon | adaptive: 108 dp layers (432 px xxxhdpi), safe zone 66 dp; foreground vector, background colour resource; legacy 192 px PNG | replaces `ic_launcher_foreground.xml`, `mipmap-xxxhdpi/ic_launcher.png`, `colors.xml jarvis_icon_background` |
| Android monochrome (themed) icon | vector, single colour, same safe zone | new |
| Android notification small icon | 24 dp white on transparent vector | replaces `ic_stat_jarvis.xml` |
| Favicon | SVG plus 32 px PNG, 180 px apple-touch, 192 and 512 PNG for the web manifest | replaces `static/icons/*` and website icons |
| Splash | Android 12 splash icon 288 dp; desktop splash view | |
| Installer art | NSIS header 150x57 BMP, sidebar 164x314 BMP | Tauri NSIS options |
| Companion orb | vector and a state sheet (idle, listening, thinking, speaking, error) | built from the ring |
| Voice orb | same ring, larger, for call page and desktop | |
| Help icon | 24 dp outline, matches icon set | |
| Open Graph image | 1200x630 PNG | website |
| README banner | 1280x640 PNG | |
| Store assets | Play feature graphic 1024x500, screenshots per store rules; Microsoft Store logos | only after the store gate |
| Icon set | inline SVG, 24 px grid, 1.5 px stroke | desktop already uses inline SVG paths in `nav.tsx` |

## 7. Implementation notes

Colour tokens go through the platform branding constants (`REBRANDING_PLAN.md` section 6) so a name or palette change is a
data change. A contrast unit test reads the token files and asserts the ratios in section 3 for every text and surface
pair used (P2).
