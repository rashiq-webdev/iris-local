# Design decisions

1. Five-item navigation on both platforms (see INFORMATION_ARCHITECTURE.md).
2. Dark is the default theme; a light system exists for Everyday Intelligence needs, plus AMOLED, high contrast and reduced motion as settings.
3. Plain-language labels. Technical detail (GPU, memory, model format) sits behind "Technical details" or Advanced.
4. Processing badge on AI surfaces: "Private AI on your computer". Other values in the brief ("Processing on your phone", "Authorized online AI") are designed only where the product really offers them.
5. Help is a docked navigation entry. The in-app Help is a deterministic search over the built-in guide plus guided flows, not a chat model (per docs/help/HELP_AI_ARCHITECTURE.md), so Help screens say "From the IRIS guide" and never imply a model is answering.
6. Approvals come before results. Iris asks, then waits, then shows the answer (fixed after review of the first Ask Iris screen).
7. Performance claims are labelled Estimated, Measured or Experimental in AI Hub.
8. The Companion is a compact orb that expands to a small card; never a large overlay.
9. Stitch is a design tool only; it is not a runtime dependency.
10. Edits in Stitch create new screens. The newest ID for each screen is the current one (see STITCH_PROJECT.md).

## Owner decisions 2026-12-09
- AI Hub is a TOP-LEVEL navigation item on Windows: nav = Home, Ask Iris, AI Hub, Devices, Activity, Settings (six items), Help docked. This overrides the earlier five-item direction; the nine regenerated Windows screens (Home, Ask Iris, onboarding 3/6/8/9, setup recovery, remote viewer, Updates) were built on five items and need the shell updated.
- Pairing offers BOTH the QR code and a comparison code.
- Windows Companion is IN scope: design Android and Windows sides. Status in parity matrix: proposed, not implemented (Companion exists only on Android today).
- Real values (model sizes, Security Lab checks, release notes, version) must come from the repo: see COPY_RULES.md.
- Android nav: decide after checking what today's AI tab contains (open item).
- Android nav verified from code (AppShellActivity.kt): five tabs; the AI tab (AiScreen) opens AI Hub as a separate screen via onOpenHub (AiHubActivity). Decision: Android keeps five bottom tabs and AI Hub stays reachable from the AI tab with a back arrow; Windows gets AI Hub as a top-level item.
