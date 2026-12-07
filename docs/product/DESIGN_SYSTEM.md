# Design system (Windows app first; Android follows the same tokens)

An original look: calm, dense where it helps, one accent colour, no neon. Inspired by the clarity of Linear, Raycast
and Claude Desktop, and by the device-centric layout of OPPO's O+ Connect; it copies none of their branding.

## Technology decisions (from the launch brief's list)

The rule: a library comes in when it fills a hole; nothing that works is rewritten for its own sake.

| Listed in the brief | Decision | Why |
|---|---|---|
| CSS design tokens | **Kept and extended** | Already the single source of colour (`styles.css :root`). Themes become `data-theme` overrides. |
| Accessible primitives | **Adopted now**, as small in-house components on native elements (`<dialog>` for modals) | The app used `window.confirm` / `window.prompt` for consequential choices. Native `<dialog>` gives focus trapping, Esc and a labelled modal with no dependency; a component library can replace it later without changing callers. |
| Tailwind CSS | **Deferred** to new, larger components | The existing ~200-line stylesheet works; converting it brings no user benefit. If added, without its base reset so existing views don't shift. |
| Motion / GSAP | **Deferred** | CSS transitions cover hover, open and state changes. A library comes in with the first screen that needs choreography (the voice visualisation). |
| Three.js | **Deferred** (already vendored for the web HUD) | GPU memory on the reference PC is full while the AI and voice models are loaded (88 MB free measured). Any WebGL must pause when the window is hidden and have a static fallback. |

## Tokens

Colours (each theme defines all of them): `--bg`, `--panel`, `--panel-2`, `--line`, `--text`, `--muted`, `--accent`,
`--accent-ink`, `--ok`, `--warn`, `--danger`. Shape: `--radius` (cards 12 px), controls 8 px. Type: Inter (bundled, SIL Open Font License;
fallbacks Segoe UI Variable and Segoe UI), 15 px base, 1.45 line height; scale 0.82 / 1 / 1.15 / 1.6 rem. Spacing in 0.25 rem steps. Motion: `--motion` (150 ms),
0 when reduced.

Themes: **Dark** (the default, `desktop/src/theme.ts`), **Same as Windows** (follows Windows light/dark), **Light**,
**AMOLED black** (true black for OLED screens), and later an optional **Cinematic** Jarvis theme. The choice is stored per user on this PC
(`localStorage`, a convenience only: the app renders correctly without it). Body text meets WCAG AA; four small-text tokens of the Light theme (faint, accent, ok, warn) do not yet
(measured in `docs/branding/DESIGN_SYSTEM.md` section 3; fix planned in P2c).

## Components

| Component | Rules |
|---|---|
| Dialog (`ui/Dialog.tsx`) | Native `<dialog>` + `showModal()`; title, body that states the consequence, one primary action, Cancel; Esc and Cancel close; destructive actions use the danger style. Replaces every `window.confirm` / `window.prompt`. |
| Navigation | Grouped: Home · Intelligence · Connect · Productivity · System. Icons are inline SVG (no icon font). Groups collapse; favourites pin to the top; Ctrl+K opens search over sections and actions. `aria-current="page"` on the open section. |
| Card | Panel colour, 1 px line, radius 12; one title; optional actions on the right. |
| Status chip | Small rounded label; ok / warn / danger colours for states (online, Privacy Mode on, waiting). |
| Buttons | Default, primary (accent fill), danger (outlined). Focus ring always visible. |

## Accessibility and performance

Keyboard reachable, visible focus, labelled controls, landmarks, live regions for chat and status. Honour
`prefers-reduced-motion`. No continuous animation while the window is hidden or in the tray; no blur/backdrop effects on
large areas (GPU cost on integrated graphics).
