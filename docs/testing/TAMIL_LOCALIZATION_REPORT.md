# Tamil localization report

Evidence level: **AI-reviewed** (Claude, 2026-12-10). No native speaker has verified anything here. IndicTrans2 back-translation was
not run (see "Not done"). Build: see git log at the time of the report.

## What is in Tamil today (measured)

| Area | Tamil | Notes |
|---|---|---|
| Android setup and onboarding | 143 of 143 strings (values-ta/setup_strings.xml) | Key and placeholder parity is enforced by SetupStringsTest. |
| Android native screens (Home, Ask, AI, Devices, Settings, PC tools, PC live, Claude and Codex, Activity, Help UI, Wake test, Companion setup) | **None** | About 280 visible English literals in 33 Kotlin files (SettingsScreen 29, HelpUi 25, WakeTestScreen 23, AiHubScreen 22, PcLiveScreen 18, PcToolsScreen 18 ...). They are hard-coded in Kotlin, not in resources. The setup screen already tells the user: "Tamil covers the setup screens for now." |
| Help Center knowledge base (help/kb) | 26 of 76 articles contain Tamil; 8 article files have none | ai_models 6/14, connecting 3/12, getting_started 3/5, privacy_security 3/6, voice 3/9, remote_desktop 2/6, install_update 2/8, companion 2/5; productivity, tours, troubleshooting, manifest: 0. |
| Windows desktop | Help view only | The six sections, chat, AI Hub, Devices, Activity and Settings are English. |
| Website | None found | |

A Tamil-speaking user can therefore complete setup in Tamil and then meets an English app. That is the biggest Tamil finding.

## Quality of the Tamil that exists (setup strings, read in full)

Good: natural spoken register ("இப்போதைக்கு அமைப்பைத் தவிர்", "எதை இயக்குவது என்பதை நீங்களே தேர்வு செய்யலாம்"), correct placeholders,
consistent "கணினி" for computer and "ஃபோன்" for phone, technical words kept in English where users see them (Windows, Tailscale, QR).

Findings:
1. **ஆப் vs செயலி**: the file used both ("ஆப்களை" and "செயலியின்"). Decision: use **ஆப்** (everyday). Fixed the one "செயலியின்" string.
2. "அதிகார அமைப்பின் சான்றிதழ்" (certificate authority) is heavy; a plainer wording such as "நம்பகமான நிறுவனம் வழங்கிய சான்றிதழ்" reads easier. Needs a native reader's choice.
3. "AI விசை" (AI key): "விசை" is understood as a keyboard key by many readers; "AI கீ" or "AI அணுகல் குறியீடு" may be clearer. Needs a native reader.
4. "தூங்கிக்கொண்டிருக்கலாம்" (the PC may be asleep) is natural; keep.
5. "உருண்டை" for the Companion "orb" is odd next to "குமிழி" (bubble) used in the title: use one word.

## Glossary (proposed; native review pending)

| English | Tamil | Note |
|---|---|---|
| computer / PC | கணினி | consistent today |
| phone | ஃபோன் | keep |
| app | ஆப் | not செயலி |
| setup | அமைப்பு | |
| settings | அமைப்புகள் | |
| pair / pairing | இணை / இணைப்பு | |
| permission / allow | அனுமதி | |
| microphone | மைக்ரோஃபோன் | |
| notification | அறிவிப்பு | |
| privacy | தனியுரிமை | |
| help | உதவி | |
| model (AI model) | மாடல் | keep English-derived |
| private link | தனிப்பட்ட இணைப்பு | proposed |
| Companion | கம்பேனியன் (Companion) | show the English name beside it |
| emergency stop | உடனடி நிறுத்தம் | proposed |

## Automated checks that exist or are proposed
- Exists: SetupStringsTest (same keys, same placeholders between values and values-ta).
- Proposed, not yet written: a test that no Kotlin screen adds a new user-visible string literal outside resources; a layout-overflow check at 200% font scale with the Tamil locale on the emulator (render with `adb shell settings put system font_scale 2.0` and `setprop persist.sys.locale ta-IN`).

## Not done
- IndicTrans2 back-translation: not installed (its models were not licence-checked and the GPU time is better spent first on the English-to-resource extraction).
- Localizing the native screens: a large refactor (about 280 strings, 33 files) whose Tamil would again be unverified. Recommended order: Home, Ask, Devices, Settings, then Help entry points. Needs your go-ahead and a native reviewer.

## Remaining human validation
A native Tamil reader must verify every string above and decide items 2, 3 and 5.
