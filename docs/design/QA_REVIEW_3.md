# Stitch QA pass 3: new screens on the canvas (2026-12-09)

93 new screens appeared (late completions of timed-out calls plus the owner's web generation). Four reviewers viewed screenshots (HTML checked only for a few). Verdicts USE / FIX / REJECT / DUPLICATE. Many copies are duplicates; pick the best per title. Note: most Windows screens here have a 5-item nav (no AI Hub) so need the six-item shell.

## Lane 0

| title | id | verdict | defects |
|---|---|---|---|
| Settings (Personalization) | 0649d8092a154941aa2055b9d2f37b94 | FIX (best of 2 with 0e05b3ba) | Nav has 5 items, no AI Hub. Companion badge says "Android only", which contradicts the Windows-Companion-in-scope decision. Large empty area below. |
| Settings (Personalization) | 0e05b3ba35db4cd9ae60a418a88dce51 | DUPLICATE of 0649d809 | Same nav defects. Fewer controls (no reply length, no save). |
| PC camera and audio | 1df78d87199e4a07a4cc2358d5d8ee09 | FIX (best of 2) | Nav has 5 items, no AI Hub. Preview and audio cards are mostly empty, so the layout is unbalanced. |
| Onboarding Step 3: What should Iris help with? | 249a7b48041d4ab48018f76e889da0ef | FIX | 5-item nav with Home active. Large dead gap under the heading. Page ends with a dark band below about y=1400. |
| Android AI Models | 30678a238b8141f492701eee04279fa9 | FIX | "~4 min left" is banned. Settings tab is active but this is an AI screen. Sizes (5.2, 2.2, 12.4 GB) are not catalog values. Fine on tabs and clipping. |
| Your devices | 408abdd1c4af4b788f01fe01c4c11245 | USE (best Devices) | Six items, eye logo, header un-truncated, one docked Help. "Private link" wording. No banned copy. Left-rail active bar is a cosmetic quirk. Content is sparse but fine. |
| Settings (Privacy and security) | 4b4e9301992440e0aa1869148fd80989 | REJECT | "Zero telemetry", "No cloud accounts" and "Nothing is sent to external servers" chips. Header truncated ("compu..."). 5-item nav. Content cut off at bottom. |
| IRIS Connect (website) | 552e24f6b42d4f649ab2ca30851de83b | FIX | Not a Windows shell. "End-to-end encrypted" is unverified. Header Download button is near-invisible (very low contrast). Trackpad correctly labelled Experimental. |
| Android AI Hub | 5e8abc217a404880822d23b1e06fab53 | FIX | "about 6 minutes left" is banned. "Adva" chip clipped at the edge. Ask Iris tab is active, which is fine. Sizes are "About X GB", which is OK. |
| Settings (Privacy and security) | 666e0ad1d4d144cfa052477969a09158 | FIX | 5-item nav, no AI Hub. "Only Android phones can pair" is overclaimed. "Android only" Companion badge. Bottom card is cut off. Otherwise clean copy. |
| Android AI Hub | 6ca35439a303493e986486b183675d2b | USE (best Android hub) | Real catalog sizes (Qwen3.5 0.8B 1.3 GB, 9B 6.6 GB) labelled as examples. Five tabs. Minor: Home tab active inside the hub, and the "Dov" tab is clipped (scrollable). |
| PC camera and audio | 770c0777695d435dae635a66fb1c2abc | DUPLICATE of 1df78d87 | 5-item nav. Invented "1080p 30 fps" and "Normal" level. Otherwise tidy. |
| Android AI Models | 7fba22eaf91c4cafa3692660c87fa519 | DUPLICATE of 30678a23 | Same "~4 min left" banned copy and same invented sizes. Has an All filter chip. |
| Home (Everyday Intelligence) | 828017f096194bdc9797df1ea4003f12 | REJECT | Light theme. Logo is a plain eye and the header says "IRIS / Local Assistant" (not "Private AI on your computer"). 5 items, no AI Hub. No docked Help. "Running locally on PC" footer. |
| Settings (Privacy and security) | 8c5e1ac33a2f41d098aa4b9d54c0183f | FIX (best Privacy, with abe67a68) | 5-item nav. "Android only" badge. Otherwise clean and honest copy. |
| Android Settings (Companion) | 993e790c1ea44a2ba5c211b62d7acfef | USE | Five tabs. Honest copy. Minor: the off toggle is very low contrast. "Hide the orb until you open Iris" is mildly odd. |
| Settings (Privacy and security) | abe67a68cdef4580a01e5498743c3bc0 | DUPLICATE of 8c5e1ac3 | 5-item nav. "Android only" badge. "Local-first privacy" card is acceptable ("online AI only when you authorize"). |
| Home | affd59c706cc4cbfa6b4014a35d1a292 | USE (best Home) | Six items, eye logo, header OK, one docked Help, no floating Help. Minor: large empty vertical gaps between rows. Copy is clean. |
| Product Overview (website) | bdd4d7f2fb8d4252ba74c1ae4a5ee22e | FIX | "without sending your data to the cloud" and "all voice processing staying private on your devices" are blanket claims. "Hey Iris" shown as a normal feature with no Experimental label. "Available" status badge. "Connect over home Wi-Fi (optional)" implies Wi-Fi as the route. "Android only" Companion. |
| Your devices | d488c313785a411da448498724a4ab78 | FIX | 5-item nav, no AI Hub. Pairing code 482 913 is correct. Sparse. Dashed "Add another phone" box. |
| Your devices | e12e13b3e68e454a9718500322714a71 | DUPLICATE of 408abdd1 | 5-item nav. Pairing code 482 913 is correct. Has a "Link a new phone" CTA. |
| Home | edc25edf895144f1879d1a540c2dc945 | FIX | 5-item nav. Logo is inline, not stacked, so the header differs. Dark band below y=1400. Lower half empty. "Ready" status on the PC is fine. |
| Windows Home | f5d38a858d3d4e6896b06c3539723827 | FIX (second-best Home) | Six items, docked Help, header OK. Names "Claude Code" in the approval sample, which is a third-party brand and an invented scenario. Lower half empty. |

I did not download the HTML. In this environment it came back inline, about 10k tokens per screen. I did one (0649d809); it confirmed the 5-item nav. All other checks use the screenshots, so I did not verify DOM-level text truncation beyond what is visible.

- **Usable now:** 408abdd1 (Devices), affd59c7 (Home), 6ca35439 (Android AI Hub), 993e790c (Android Companion). The other 19 screens fail, mostly on a 5-item nav with no AI Hub, or on the banned phrases "zero telemetry", "no cloud accounts" and "~4 / about 6 minutes left".
- **Duplicate groups, best pick:**
  - Personalization: 0649d809
  - PC camera and audio: 1df78d87
  - Android AI Models: 30678a23
  - Privacy: 8c5e1ac3
  - Devices: 408abdd1
  - Home: affd59c7
- **Pairing code:** the only code shown is 482 913, in d488c313 and e12e13b3. No iOS or iPad, versions or dates, or Wi-Fi-as-default copy turned up, apart from the optional home Wi-Fi step in bdd4d7f2.

## Lane 1

Screenshots reviewed for all 24 screens. I fetched the HTML only for 004699ec, because it is returned inline and costs about 12k tokens per screen. The 004699ec HTML confirmed the five-item nav. For the other 23 the defects below come from the screenshots only.

Of 205 screen instances, 93 are new, and the index % 4 == 0 selection gives 24.

COPY_RULES.md also flags "Encrypted local link" and "End-to-end encrypted" as unverified, so I list them as invented copy.

| title | id | verdict | defects |
|---|---|---|---|
| Settings (Personalization) | 004699ec27384f4286add0b72f61ec17 | FIX | Nav has 5 items, AI Hub missing. Otherwise clean (eye logo, header whole, one Help). Content is cut off at the bottom of the scroll. |
| Settings (Companion) | 0dc4eec55bb2417cbd961dd3fb5a3b14 | DUPLICATE | Same screen as 213b1dd9 and 38c0de59. Nav has 5 items, no AI Hub. Mostly empty page. Window ends at about 88% height, leaving an empty band at the bottom. |
| Voice Conversation (Listening) | 1075d9a6221346cfb7acd18e688a2509 | USE | Full-screen voice with no shell, which is acceptable. Eye is correct. No defects found. The sample query is fine. |
| Settings (Companion) | 213b1dd9286549cd924495eddc5196ea | FIX | Best of the 3 Companion copies, since it fills the window. Nav has 5 items, no AI Hub. Sparse content: one line, "Windows version is planned". |
| AI Hub (Model details) | 2a447f07b24a448ca17b570c4ea34936 | FIX | Nav has all 6 items, with AI Hub active, and Help docked. Nav header is truncated: "Private AI on your compu...". Title-bar logo is a plain dot, not the eye. "Apache 2.0" licence is unverified. Otherwise good: 6.6 GB and Example labels are correct. |
| Settings (Companion) | 38c0de5946734ab78ac300a048ff1c63 | DUPLICATE | See 213b1dd9. Nav has 5 items. Empty band below the window. |
| Settings (Privacy and security) | 49ef9ce8a52e4ba390c05bfa13d3f43d | REJECT | Banned copy: "Zero telemetry", "No cloud accounts", "Everything stays on your computer", "Nothing is sent to external servers". Nav has 5 items. Nav header wraps to 3 lines. |
| Settings (Privacy and security) | 4fc4ee454cad4675a35e309c9c835b46 | REJECT | Banned: "Zero telemetry", "without leaving your device". Nav has 5 items. "2 pending requests" is invented. |
| Voice Conversation (Listening), Android | 59e8047195b54465afbee46360d4f5e9 | USE | Best of the 3 Android Listening copies. Has 5 bottom tabs and a "Private AI on your computer" badge. |
| Your devices | 6249a601bebf4c9c919570b31e194cb2 | FIX | Nav has 5 items. Window floats inside a margin instead of filling the frame. "End-to-end encrypted local bridge" is invented. Duplicate of c86bbec9, which is better. |
| Android Tablet — Home (Landscape) | 682263df36ec4abb91f2b2212e497dfa | REJECT | Windows shell used for an Android tablet title. Nav has 5 items. Header truncated: "Private AI on your co...". "Ready on your local network" reads as a Wi-Fi default. Third of the page is empty. |
| Home | 72168ebab3cd48c485add07fd10b5194 | USE | Best Home. All 6 nav items, one docked Help, eye logo, header whole. Minor: the lower 45% is empty. "Allow Claude Code to run tests?" is only sample copy. |
| Onboarding Step 3: What should Iris help with? | 78ed11803c1f451ea71f14d92827c0d3 | DUPLICATE | Duplicate of f1436407, which is better. App nav is shown during onboarding, with 5 items. British spelling "organise". |
| Voice Conversation (Working on it) | 80a31dc470264bb68fad2bedbb2d03a7 | FIX | No bottom tabs. Four icon-only controls with no labels. Badge is fine. |
| Ask Iris (New Conversation) | 8a8f4660df4e453ebc79b0b361b8f293 | FIX | Nav has 5 items, no AI Hub. Best of the 2 Ask Iris copies, with the Fast/Everyday/Advanced picker. No processing badge on the page. |
| Voice Conversation (Listening), Android | 90b01f6b79864442b8e48277a2df3608 | DUPLICATE | Same screen as 59e80471 and ad04c5ae. No bottom tabs. Only a "Local" pill. |
| Ask Iris (New Conversation) | a107ccc5b88b4477aa87240cccbfdcb5 | DUPLICATE | Duplicate of 8a8f4660. Nav has 5 items. Empty band at the bottom of the window. |
| Voice Conversation (Listening), Android | ad04c5aec9e040238c7dedb38762c116 | DUPLICATE | No tabs, no badge. |
| PC camera and audio | bbccfdf0543e47269de1853a0bc66bb7 | FIX | Nav has 5 items, no AI Hub. "Encrypted local link" is invented. Best of the 2 PC camera copies. |
| Your devices | c86bbec94beb4c16b1ad7c9b6ddc5d57 | FIX | Nav has 5 items. Pairing code 482 913 is correct, but there is no QR (decision is QR plus code). Window sits in a black margin. Search bar is bright white against the dark theme. Best of the 2 Devices copies. |
| Settings (Privacy and security) | db1dcf6bc55c4ef696fcb3ac4d8006f8 | FIX | Cleanest of the 3 Privacy copies, with no banned copy. Nav has 5 items. Empty band at the bottom. |
| PC camera and audio | e4048ba1d1b14d51ab865c78b21c8479 | REJECT | Sidebar background stops mid-page, with Help sitting under Settings and not docked. Nav has 5 items. "1080p • 30 fps" is invented. Duplicate of bbccfdf0. |
| Onboarding Step 3: What should Iris help with? | f143640727534907bfc7d38e71682b6a | FIX | Best of the 2 Step 3 copies. Nav has 5 items and the app nav is still shown during onboarding. Step pill and spelling are correct. |
| Windows Home | fcf6b46afbc148158dd1dd978380e0ac | DUPLICATE | Has all 6 nav items, docked Help and the eye logo. Cards are stretched with big vertical gaps. "Encrypted local link" and "2 hours ago" are invented. 72168eba is better. |

Summary:
- The main defect across the set is that 17 of the 19 Windows shell screens (all except 72168eba and 2a447f07) have a 5-item nav with no AI Hub. Only 72168eba, 2a447f07 and fcf6b46a have the required six. Shell-wise USE is only 72168eba, plus 1075d9a6 and 59e80471 as full-screen voice.
- Banned copy is in the Privacy pair 49ef9ce8 and 4fc4ee45 ("Zero telemetry", "No cloud accounts", "leaving your device"). Several other screens have invented technical claims ("Encrypted local link", "End-to-end encrypted", "1080p 30 fps").
- Duplicate groups, best first: Companion 213b1dd9 over 38c0de59 and 0dc4eec5. Privacy db1dcf6b. Android Listening 59e80471 over ad04c5ae and 90b01f6b. Ask Iris 8a8f4660 over a107ccc5. PC camera bbccfdf0 over e4048ba1. Devices c86bbec9 over 6249a601. Step 3 f1436407 over 78ed1180. Home 72168eba over fcf6b46a.

## Lane 2

Only 3 of 23 screens are USE, the rest need a fix or are rejected. The screens are 23 of the 93 new ones, selected at index % 4 == 1. HTML was only checked for 024f, because the HTML download returns inline and was too large to do for all 23. Verdicts rest on the screenshots, read in full.

Windows nav means the six-item shell (Home, Ask Iris, AI Hub, Devices, Activity, Settings) with one docked Help. "5-nav" below means AI Hub is missing from it.

| title | id | verdict | defects |
|---|---|---|---|
| Your devices | 024f6f62e8be40259b506c1bb6be012a | FIX / DUPLICATE | 5-nav. Pairing code 482 913 is correct. Priya's Pixel 8 is a sample name. |
| PC camera and audio | 0dd762ed07df4e828ee5163eebd01794 | FIX | 5-nav. No other defects seen. |
| Ask Iris (New Conversation) | 10a6238219434f9280e8618b3dea9a43 | FIX | 5-nav. Otherwise clean, with a proper eye logo and header. |
| Android Tablet Home (Landscape) | 219e0a575f1743bab3d899dd8f3dfc87 | FIX | Rail has 5 items and no AI Hub. Invented "Priya's Pixel Tablet", "Last seen just now" and "Today, 7:30 PM". Header text wraps to 2 lines. |
| Your devices | 2c4e801e19f14e72941148326c2b55cf | FIX / DUPLICATE (2nd best) | Six-item nav and a QR plus 482 913. But the logo is a pill/toggle, not the eye, in both the title bar and the sidebar. |
| Your devices | 39ea99db709b4c1e8697ade3c5366434 | FIX / DUPLICATE | 5-nav. The "(Android phones only)" wording is fine. |
| Your devices | 4ab85bbf81f4446ebfa7bdcc27af520c | REJECT / DUPLICATE | 5-nav. "End-to-end encrypted local bridge" is an invented claim. |
| Settings (Privacy and security) | 52d3038cd42b45ed9695425aa54b0f14 | FIX | 5-nav, while the settings sub-list contains "AI Hub". A large empty top band. Almost empty content. |
| Activity | 5abe8f460fde4996b0a7befa83c111b4 | DUPLICATE (of ad735ce8) | Six-item nav. The Location path "C:\Users\Meera\..." breaks as "Tri / ps\" and uses the name Meera, not Priya. Llama 3.2 3B shows 2.0 GB, but the catalog says 2.2 GB. "About 15 seconds remaining". |
| Windows Remote PC Viewer | 655cec3f3f3a4e13b2573da9a0161d47 | USE | No sidebar, which is fine for a viewer window. Eye logo and "Connected privately" are fine. Clean. |
| Setup Recovery (Download Paused) | 69abf40e6f9748e9b4c78b0cb95105cb | FIX | The 4th recovery card is truncated ("too ol…"). 3.9 GB / 2.4 GB are not catalog sizes (Qwen3.5 9B is 6.6 GB). "Choose a smaller AI (About 2 GB)" is a guess. The 8-point step list is OK. |
| Android Live Voice Conversation | 7267ed34d61b4013b46f0de278d41362 | FIX | A strip of all five state chips shows as a design-board artifact. Eye and "Private AI on your computer" are fine. |
| Ask Iris (Approval) | 7a5e0925ed4f44a0b6f6cff9907352d7 | USE | Six-item nav, eye logo, one Help. Approval comes before results. |
| Windows Home | 81de4f04c85b4cf1af5efbfcbf8e38c3 | FIX | 5-nav. Huge empty gap mid-page. Bottom cards sit tight to the edge. "Electricity bills 2024" is a dated sample. |
| Your devices | 8c3582cbedf8446faa3b3fafa30ca2a2 | USE (best Your devices) | Six items, eye logo, one Help, clean. It has no pairing code and no QR, which is fine for the paired state. |
| Remote Desktop Viewer | 965c4f2813494c11b509a268b1674b4b | REJECT | 5-nav. The nav header is truncated ("compu…"). Blurred, illegible text and an unrelated laptop mock. Invented "Studio-PC", "Office Workstation", "24 ms" and "Encrypted". |
| Ask Iris (Conversation) | a9597604666f47039073cddb6cd507e9 | DUPLICATE (of 7a5e0925) | Six-item nav. The logo is a dot, not the eye, in the title bar and the avatar. The sidebar eye is clipped. The approval text is one long run-on line. |
| Activity | ad735ce88e0a4b93a15998204f426d67 | USE (best Activity) | Six items, eye logo and Help. "2 mins ago" and "15 seconds remaining" are acceptable. Meera/Priya mismatch and 2.0 GB need a copy tweak. The last card is cut at the bottom, which reads as scroll. |
| Pairing Failure Recovery (Android) | bdc87b82cdfe4c62ac44a274002415d3 | FIX | Copy says "both are on the same Wi-Fi", which makes Wi-Fi the default route. Reword to "private link". Otherwise fine, with a back arrow and a 4 of 10 progress bar. |
| Settings (Privacy and security) | d0f952a9525148efad70e14ae36eb98b | REJECT | Banned claims: "Zero telemetry", "No cloud accounts", "Everything stays on your computer" and "Nothing is sent to external servers". 5-nav. Nav header truncated ("compu…"). Hey Iris listed as supported. |
| Android Voice Conversation (Listening) | de71bc9a8f654cbd97552ddc4f4f5f1c | USE (best Voice Listening) | Eye, state label and four controls with labels. "Local" badge only. No banned copy. |
| Settings (Privacy and security) | e85fc231e8d4459c88862c3172d0aa1f | FIX (best of the Privacy trio) | 5-nav, with "AI Hub" only in the settings sub-list. Copy is clean (Ask before acting, paired devices, delete chats). |
| Onboarding Steps 2–4 | f22c3c151a324cdb91edcd2183b7ff88 | FIX | "Link your Android phone over your home Wi-Fi" makes Wi-Fi the default. Three steps are merged into one screen. Step label "Step 3 of 10" is inconsistent with the title. The eye and Tamil toggle are fine. |

Duplicate groups:
- Your devices: 8c3582cb is best, then 2c4e801e, with 024f6f62, 39ea99db and 4ab85bbf worse.
- Activity: ad735ce8 beats 5abe8f46.
- Ask Iris approval: 7a5e0925 beats a9597604.
- Settings Privacy: e85fc231 beats 52d3038c, and d0f952a9 is rejected.

Summary:
- Most Windows screens in this batch are still on the 5-item nav with no AI Hub (024f, 0dd7, 10a6, 39ea, 4ab8, 52d3, 81de, 965c, d0f9, e85f). Only 2c4e, 5abe, 7a5e, 8c35, a959 and ad73 have six items.
- The remaining real blockers are banned copy (d0f9, 4ab8, 965c) and Wi-Fi shown as the default (bdc8, f22c). Smaller ones: invented sizes (69ab), a wrong logo (2c4e, a959) and a truncated nav header (965c, d0f9).
- Only 3 of the 23 are safe as-is: 655c, 7a5e and de71. 8c35 and ad735 are close to ready.

## Lane 3

title | id | verdict | defects
---|---|---|---
Ask Iris (New Conversation) | 08c2f47119f24534a5cabd74a56fabeb | DUPLICATE | Same screen as 82a2 and b288. Nav has only 5 items (no AI Hub). Otherwise clean.
Home | 0f6f6fad0649c44ab39d99db6ccbf3e415 | USE | Six items, eye logo and docked Help correct. Large vertical gaps between rows. Sample copy is clean.
Windows Remote Viewer | 1e1f4591c47b4a68b2e8892a8c79724e | REJECT | Banned "zero external telemetry". Invented "Pixel 9 Pro", a "Q3" date and "10/24/2025". "Encrypted peer-to-peer tunnel" is unverified. 9d4c is the better viewer.
Settings (Companion) | 28b3ee982b3a4e608559e8f8238b2a11 | REJECT | Only 5 nav items. Nav subtitle truncated to "Private AI on your compu...". Eye logo is a ring. Companion shown as live on Windows, with no roadmap label. "Hey Iris" given without an Experimental note. Orb preview is cut off at the bottom.
Settings (Companion) | 34cffdb7ab3646ea979e473785e7bcaa | FIX | Best Windows Companion screen: honest ROADMAP and "Android only" badges, disabled previews. Needs the AI Hub nav item added (5 items now).
Setup Recovery (Download Paused) | 42a7d632fbb144ddbc073af0ee715b2e | USE | Onboarding shell with no nav is fine. Heading "Your download paused" and sub-line "Download paused." repeat each other. Large empty margin above and below the window. HTML not fetched (connection reset).
AI Hub (Brains) | 4e642f2e2b2e47f7bcbc071b61b028b3 | FIX | Six items and the Brains list are correct. Invented model names: Qwen 2.5 7B, Llama 3.2 3B, DeepSeek R1 32B, Mistral Nemo 12B, Gemma 2 9B, Qwen 2.5 Coder 14B. They conflict with the Qwen3.5 catalog and are not labelled as examples. Custom shows a Gemma model although it is "bring your own".
Home (Landscape, Two Panes) | 568da11a41254c9bbf7871a4b17e7dde | FIX | Nav subtitle truncated "Private AI on your compu...". Tablet has no title bar. "Last seen just now" wraps awkwardly. Bottom half empty.
Settings (Privacy and security) | 6000668617db47119f9103de98368f35 | DUPLICATE | d558 is the better one. Only 5 nav items. "Nothing is uploaded to external servers unless you explicitly authorize..." is close to the banned blanket claim.
AI Hub (Explore models) | 674c00f69c3646bbbb6e984130d77d71 | FIX | Invented models: Iris Everyday Compact 2.4 GB, CodeCraft Local, ClearVoice Studio, Atlas Reasoning. "On any laptop" is a blanket claim. Qwen titles wrap and crowd the Example chip. Eye logo missing from the nav header, and the title-bar logo is a plain ring.
AI Hub (Overview) | 6ed1209273eb4999b11325b757aa62c4 | USE | Six items, eye logo, docked Help, sizes match the catalog (1.3 GB, 6.6 GB), Example chips present. Minor: 16 GB RAM and 8 GB VRAM are not marked as sample values.
Settings (Companion), Android | 78d7da7fa73041588397bb447ddc33f2 | USE | 5 bottom tabs. Clean copy with no "Hey Iris" claim. Best of the Android Companion pair.
Settings (Appearance) | 7fe4bf53065e4071ae93d7b157f4b50b | FIX | Logo in both title bar and nav is a plain ring, not the almond iris eye. Otherwise six items and clean copy.
Ask Iris (New Conversation) | 82a28eecfd644e21974418c6d53b8330 | FIX | Best of the three Ask Iris screens: six items, Fast/Everyday/Advanced switch. The search field is a bright white box with no placeholder (contrast clash). "Electricity bills 2024" is an invented year.
Activity | 8e4366c918c348eb882eca2489a7500c | USE | Six items, eye logo and docked Help correct. Minor: the persona is "Ananya" in the file path but "Priya" elsewhere.
Remote PC Viewer | 9d4caa5445ab44b3972643cecb08221a | USE | No banned copy. Better than 1e1f. Bright blue wallpaper is off-brand. Wi-Fi tray icon is just part of the mock desktop.
IRIS Connect | acd71d5f9566411ca1b37e9a507d8316 | FIX | "End-to-end encrypted" is unverified. The "Tailscale / WireGuard" pill wraps. The Download button is a low-contrast grey. Large empty gaps.
Ask Iris (New Conversation) | b288d977481e49b085117970977d0378 | DUPLICATE | Same as 08c2: only 5 nav items. Wider card layout.
PC camera and audio | c65bcd81cc174df8bf4a144a7e8db913 | FIX | Only 5 nav items. The sidebar stops at about 88% of the height, leaving an empty band. Copy is fine ("Private link active"). "1080p 30 fps" is sample data.
Settings (Privacy and security) | d5580bab8d204de3987c1f228f06b390 | FIX | Best of the Privacy pair: honest approval-rule copy, no banned claims. Only 5 nav items, so AI Hub must be added.
Settings (Companion), Android | e37f48c6845348ebb2abf53edebafb25 | DUPLICATE | 78d7 is better. This one says "say 'Hey Iris'" with no Experimental label.
Help Center | f02f08be00dd49fc925e0706c22f8e29 | FIX | Six items, Help docked and active, pairing code is correct at 482 913. The code wraps as "482 / 913". The search box is a white block. The title-bar logo is a ring. "Keyboard shortcuts" and "reset local services" are unverified.
Voice Conversation (Listening), Android | f7e6faebbf8d446cabf77b5ecd688423 | USE | 5 tabs, no banned copy, clear status word and controls.

I fetched HTML for 12 of the 23 screens. The other 11 are judged from screenshots only.

- **Pass (USE):** 0f6f, 6ed1, 78d7, 8e43, 9d4c, f7e6, 42a7.
- **Need fixes (FIX):** 34cf, 4e64, 568d, 674c, 7fe4, 82a2, acd7, c65b, d558, f02f.
- **Drop (REJECT or DUPLICATE):** 1e1f, 28b3, 08c2, b288, 6000, e37f.
- **Most common defects:** Windows shells with only 5 nav items (08c2, 28b3, 34cf, 6000, b288, c65b, d558). Invented model names in AI Hub. White or non-brand input fields and ring logos in place of the iris eye.

Screenshots are in `%TEMP%\qa3\3\`.
