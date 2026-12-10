# QA pass 6: new Stitch account (project 12880534351918845095)

2026-12-09. Source: Chrome-extension run, 35 screens on canvas at check time. Reviewed by HTML scan only (V2 screens return no screenshot via the API), so logo shape, clipping, truncation and contrast are NOT verified.

Scan results (all 35 HTML files):
- Banned words (zero telemetry, no cloud, encrypted, end-to-end, "nothing leaves", never leave, iOS/iPad, minutes, release notes, telemetry): none.
- Every Wi-Fi/LAN mention is "optional, off by default, private networks only"; toggles are aria-checked=false. Android "wifi" hits are status icons only.
- Full tagline "Private AI on your computer" present on all 35.
- Windows shell nav (six items plus Help) present on all non-onboarding Windows screens. Onboarding uses a step rail instead of nav (acceptable).
- Onboarding 1-9 all contain the agreed nine-step list.
- Model data: only Fast 1.3 GB / Advanced 6.6 GB / Qwen3.5 0.8B and 9B (Q8_0, Q4_K_M) and the real community examples (Llama 3.2 3B 2.2 GB, Qwen3 8B 5.0 GB, Gemma 4 12B 7.6 GB). No invented models, no "4-bit", no context windows.

Present: A1-A4 website, B1 component sheet, Windows Home/Ask Iris/AI Hub/Devices/Files/Activity/Settings, Home 1920 and 1024, light Home/Devices/Settings/Ask Iris, onboarding 1-9 (+ duplicate "Onboarding 1 (fixed)"), Android Home, Home 360x800 (+ "fixed" duplicate), Ask Iris, Voice, AI Hub, Devices.
Missing (not yet generated): Android Devices small, Pairing, Settings, Companion settings, Keyboard overlay, Help/FAQ, Privacy/troubleshooting, light x3, tablet landscape, voice landscape.

Needs a visual check by a human or screenshots: eye logo vs orb, clipped content, dark search field, canvas fill, contrast on light screens.

## Update (49 screens)
The 13 Android screens added later (Devices small, Pairing, Settings, Companion, Keyboard overlay, Help/FAQ, Privacy/troubleshooting, light Home/Devices/Settings, tablet Ask Iris, two landscape Voice) pass the same HTML scan: no banned copy, full tagline, five Android tabs, Settings shows "1 device" and Updates "Internal builds only", light screens use #0E7490 (no #0891B2), tablet does not use the Windows 256px sidebar, "Hey Iris" is marked Experimental where it appears. Generation is complete for the agreed list. Remaining: visual verification (screenshots unavailable via API) and removal of the two "(fixed)" duplicates.

## Visual check (local Chrome renders)
Rendered all screens locally from the Stitch HTML and viewed Windows Home, Devices, light Home, Onboarding 5, website Download, Android AI Hub, Devices, Pairing, Settings, light Home/Settings, landscape Voice and tablet Ask Iris.
- Eye logo, full tagline, dark search field, six-item nav plus docked Help, five Android tabs: all correct.
- Pairing code 482 913 with QR plus comparison code; Home Wi-Fi/LAN toggle off; Experimental on Hey Iris: correct.
- Earlier clipping on 390px renders was a headless-Chrome minimum-width artifact; re-rendered in a 390px frame and nothing is clipped.
- Minor nits: Windows Home leaves empty space below the cards; tablet Ask Iris reply says "prepared Q3_Notes.pdf" before approval (wording only); two "(fixed)" duplicates remain.
Not yet viewed: remaining Windows screens, onboarding 1-4 and 6-9, component sheet, other light screens (HTML scan passed).
Backup of this project: Documents\iris-stitch-backup-new-account-2026-12-09 (HTML, local renders, node-id index).

## Visual check, second pass
Also viewed: Ask Iris, AI Hub, Devices > Files, Activity, Settings, light Devices/Settings/Ask Iris, onboarding 1-9, component sheet, Home 1920. All pass the rules (eye logo, tagline, nine-step rail with Done ticks, Fast 1.3 GB / Advanced 6.6 GB, Experimental on Hey Iris, Home Wi-Fi/LAN off, comparison code 482 913, storage path %LOCALAPPDATA%\OpenJarvisLocal, Updates "Internal builds only").
Nits (non-blocking): onboarding 1 Welcome content card sits tight to the right edge; onboarding 2-9 use small centered cards with a lot of empty canvas; Home 1920 leaves empty space under the cards; light Ask Iris/Settings are fine. Not viewed as images: Home 1024, light Home variants beyond one, Android Companion/Keyboard/Help/Privacy and light Devices (HTML scan passed).
