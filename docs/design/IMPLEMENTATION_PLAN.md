# Implementation plan (after owner approval only)

Do not start before the owner approves the designs. No production UI has been changed. Updated 2026-12-09 for the owner's decisions (AI Hub top-level, QR + comparison code, Windows Companion in scope, real values from the repo; see DESIGN_DECISIONS.md and COPY_RULES.md).

1. Direction and navigation: Windows six items (Home, Ask Iris, AI Hub, Devices, Activity, Settings; Help docked). Android keeps five tabs; its AI tab opens AI Hub as a separate screen (matches AppShellActivity.kt today).
2. Tokens first: IRIS Aurora colors, type, spacing, radii into desktop/src/theme.ts and styles.css and the Android JarvisDesign.kt tokens; keep compatibility identifiers.
3. Shared components: button, input, device card, model card, approval card, status chip, bottom sheet, Help panel, tabs (desktop/src/ui).
4. Android first: restyle Home, Ask Iris (AI tab), Devices, Activity, Settings; make approval appear before any result; keep the 10 Companion orb states.
5. Desktop shell (desktop/src/nav.tsx, App.tsx): regroup the sidebar into the six-item layout; keep every existing view reachable (Companion, Security, Memory, Community, Brains under their parents); keep Ctrl+K search and Ctrl+Alt+J Quick ask; run App.test.tsx and the nav registry tests.
6. AI Hub (AiHub.tsx, BrainProfiles.tsx, Community.tsx): keep the real tabs (Overview, Explore models, Installed, Downloads, Brains, Community); show the real brain profiles (reflex, lite, voice, balanced, coding, deep, community, custom, auto) with Fast~lite, Everyday~balanced, Advanced~deep; Security Lab screens show only the real suites (security_lab.py).
7. Voice screens: states from real assistant state and audio level; honor reduced motion; no reply under a Listening label; labelled controls.
8. Pairing: QR plus comparison code on both Windows and Android (existing connect_pairing.py flow).
9. Windows Companion: PROPOSED, new feature. Needs its own spec, privacy review and opt-in; not part of the restyle. Android Companion restyle only until then.
10. Onboarding: restyle existing steps (Windows 10, Android 14); add recovery cards for cases the code already detects; update stale onboarding docs.
11. Help: restyle; keep the deterministic KB search and flows.
12. Website: restyle with real links; no invented versions, dates or release notes (Download says internal builds only until a public release exists).
13. Tamil review by the owner before shipping Tamil strings.

Open prerequisites before step 1: a corrected, viewed Stitch set (about 25 screens still to regenerate, see SCREEN_INVENTORY.md) and the owner's approval of the nav and the screens.

Guards: run the branding guard and the full test suite per step; do not remove features; test on the real phone and PC; no deploy or release without approval.
