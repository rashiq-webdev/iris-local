# IRIS Local UI/UX redesign: owner approval summary

Date: 2026-12-09. Status: design phase only. Nothing in production, nothing pushed, nothing deployed. Production UI is unchanged until you approve.

## 1. What is being proposed
A consumer-grade redesign of IRIS Local ("Private AI on your computer") across Windows, Android, tablet and website, in one visual system ("IRIS Aurora": dark navy, cyan and indigo, Space Grotesk and Inter, 12px radius, one Iris eye logo), with a light theme.

Design candidate: Stitch project 12880534351918845095 (48 screens, new account). Reference: old project 4347056259629351903 (246 screens, many duplicates). Both are backed up under Documents (iris-stitch-backup-*). Screen IDs: docs/design/STITCH_PROJECT.md and the backup README.

## 2. Your decisions (all applied)
1. AI Hub is a top-level nav item. Windows nav: Home, Ask Iris, AI Hub, Devices, Activity, Settings; one docked Help.
2. Pairing shows both QR and a comparison code (sample 482 913).
3. Windows Companion is in the design set but marked proposed, not built (Companion is Android-only today).
4. Real values only (model sizes, Security Lab checks, "Internal builds only", no invented versions or dates).

## 3. What you will see
- Website (4): Download (internal builds only), Privacy, Connect your phone, Community. Component sheet (1).
- Windows (10 core + 9 onboarding): Home, Ask Iris (approval before result), AI Hub, Devices (QR + code, route chooser), Files over the private link, Activity, Settings; Home at 1920 and 1024; light Home, Devices, Settings, Ask Iris; nine-step onboarding.
- Android (13): Home, Home small, Ask Iris, Voice (listening), AI Hub, Devices, Pairing, Settings, Companion settings, Keyboard overlay, Help and FAQ, Privacy and troubleshooting, light Home/Devices/Settings, tablet Ask Iris, two landscape voice screens.

## 4. How it stays honest to the product
- Phone link is described as a "private link" (Tailscale, WireGuard, private network). Home Wi-Fi/LAN is real but optional, off by default, private networks only.
- "Hey Iris" is shown as Experimental (18/20 quiet, 8/20 with TV or music in testing).
- Models: Fast = Qwen3.5 0.8B 1.3 GB, Advanced = Qwen3.5 9B 6.6 GB, Everyday = balanced profile. Security Lab described as synthetic-data tests with mock tools, nothing executed.
- Not claimed anywhere: zero telemetry, "encrypted/end-to-end", blanket "nothing leaves your device", versions, dates, release notes.
- Real shortcuts: Ctrl+K command search, Ctrl+Alt+J Quick ask.

## 5. Evidence and limits of the review
- Automated scan of all 48 screens' HTML: no banned copy, full tagline, correct nav, correct data.
- About 30 screens viewed as rendered images: logo, layout, clipping and contrast fine.
- Stitch gives no screenshots for these screens, so renders were made locally from the Stitch HTML. Prototypes (click-through) were not built; designs are static.
- Not yet viewed as images: Home 1024, some light variants, four Android screens (HTML scan passed).
- Known nits: onboarding 1 tight to its card edge; onboarding 2-9 small cards with empty canvas; Home 1920 empty space below cards; two "(fixed)" duplicate screens to delete.

## 6. Implementation plan if approved (docs/design/IMPLEMENTATION_PLAN.md)
1 navigation, 2 tokens, 3 shared components, 4 Android first, 5 Windows shell, 6 AI Hub, 7 voice, 8 pairing, 9 Windows Companion (separate spec, privacy review, opt-in), 10 onboarding, 11 Help, 12 website, 13 Tamil review. Each step ships behind the existing tests (App.test.tsx, nav registry, branding guard); every current view stays reachable.

## 7. What I need from you
- [ ] Approve the direction, or list changes by screen.
- [ ] Approve Windows Companion as a separate later project.
- [ ] Choose: start implementation (Android first), or fix the nits and view the remaining screens first.
- [ ] Owner-side items still open: rotate the Stitch API keys pasted in chat (four of them), DuckDNS token + cert task, Tamil review, clean-install test, 24 h battery run.
