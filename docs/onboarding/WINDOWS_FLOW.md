# Windows onboarding flow: the ten steps mapped to today's code

Base commit `4864226`, 2026-12-07. Legend: **Exists** (works as the brief asks), **Partial**, **Missing**. File references
are to the current repository. Design only.

## Step map

| # | Brief step | Status | What exists (file) | Gap | Minimal change |
|---|---|---|---|---|---|
| 1 | Welcome | Partial | Brand block, tagline and "Your private AI agent..." in `Onboarding.tsx:56-60`; server and sign-in checks `App.tsx:88-120` | No welcome with a clear promise or Start button; first view is a status checklist | Add a Welcome panel (product name from the branding constant, three bullets, privacy line, Start); keep the checks behind it |
| 2 | What would you like help with | Missing | none (grep for intent or goals finds nothing) | | Multi-select cards (Chat and questions, Control my PC, Voice, Connect my phone, Code and files). Result stored as `onboarding.intents`; it only preselects later steps and never installs anything by itself |
| 3 | Check your computer | Partial | Real detection: `jarvis_core/hardware.py inventory()`; `ModelStep.tsx thisPc()` prints graphics card, graphics memory budget, RAM, free disk; Tauri `setup_state` (NVIDIA driver, Ollama present) in `setup.rs:51-85` | Detection appears inside the model step, not as its own result; no "can this PC run it" verdict in plain words | Move `thisPc` into a Check step that shows the real values and a verdict from `fit.class` of the top model; never shows numbers it did not read. A failed read shows "Could not check" and continues |
| 4 | Choose your AI | Partial | Top three from `recommendations.balanced` plus `lite` (`ModelStep.tsx everydayModels`), licence chips, Advanced section per purpose, community models live in a separate AI Hub tab and are never recommended (`docs/intelligence/COMMUNITY_MODELS.md`, `website/app/faq/page.mdx`) | Labels are technical; names Fast / Smart and Balanced / Advanced Intelligence absent | Map: Fast = best of `lite`, Smart and Balanced = best of `balanced`, Advanced Intelligence = best of `deep` that is not blocked by `fit.class`; show size, licence, speed hint already computed. Official catalog only; community stays opt-in under Advanced with its existing trust gate |
| 5 | Prepare your AI | Partial | Installer progress lines streamed (`setup.rs:125-170`, `Onboarding.tsx` log `<pre>`); model download progress and "continues in the background" (`ModelStep.tsx Progress`); API `start`, `cancel`, `retry`; disk check before start (`model_downloads.py:311-317`); interrupted-download journal (`:148`) | No cancel or retry buttons in the step; **no pause or resume anywhere**; raw installer log text; network failures show a short error string; terminal command in `App.tsx:97` | Buttons for Stop and Retry wired to the existing actions (label "Resume" for retry-from-partial, since Ollama keeps the partial file); progress as percent plus step name, raw log behind "Details"; error text from the taxonomy with one next action; replace the terminal hint with a Restart button |
| 6 | Voice setup (optional, mic test) | Partial | Voice downloads are an installer checkbox (`Onboarding.tsx:75-90`, `setup.ts DOWNLOADS`); LiveKit setup `LiveSetup.tsx`; voice lock enrolment `VoiceLock.tsx`, route `/api/v1/voice/enroll`; `GET /api/v1/voice/status` | No microphone test; voice choice is hidden in the installer step | A Voice step, skippable: "Test microphone" shows a live level meter using the desktop's `getUserMedia` (nothing is uploaded; the meter is local) and a one-sentence recording check through the existing speech route; shows which devices exist |
| 7 | Connect your phone | Partial | Complete pairing UI in `Devices.tsx` (`PairPanel`, QR and 6-digit code, 300 s validity) | Not part of onboarding | Step embeds the existing `PairPanel` read-only for the code and QR; "Skip" always visible; shows "Paired" when the devices list changes (existing poll) |
| 8 | Make IRIS yours | Partial | Appearance (`Appearance.tsx`, `theme.ts`), preferences (`Preferences.tsx`), companion preferences (`jarvis_core/companion_prefs.py`: personality, languages en and ta), wake word toggle `Settings.tsx:246` | Scattered across Settings | One page with the three most useful optional choices (theme, language en/ta, reply style); each writes through the existing settings routes |
| 9 | First conversation | Missing | Chat view exists (`views/Chat.tsx`, `/api/v1/chat`) | No guided first message; a failed or empty model could be mistaken for success | Send one suggested question through the real chat route; success only when a non-empty model reply returns. Show which model answered if the chat response carries it (not verified in this audit). If no model: show Reflex-mode explanation and a link back to step 4. Never a canned reply |
| 10 | You're ready (tour, Help Center) | Missing | none; no Help view in `nav.tsx` | | Summary of what was set up (read from the status object), a four-card tour that points at real sections by id (`nav.tsx SECTIONS`), and a Help entry once the Help Center exists (docs/help) |

## Order, skipping and resume

Steps 1 to 10 run in that order. Steps 2, 6, 7, 8 are skippable; 4 and 5 are skippable ("Reflex mode only"); 3 and 9
never block. State is per step (`done`, `skipped`, `pending`) in the server setting `onboarding.steps` so closing the
window resumes at the first `pending` step. "Run setup again" in Settings > About restarts from step 1 without deleting
anything.

## Failure handling (step 5 in detail)

| Failure | Detection today | Behaviour required |
|---|---|---|
| Not enough disk | `model_downloads.start` raises "Not enough disk space ... needs about X GB free" | Show free and needed GB, offer a smaller model from the same label, never start |
| Network lost mid-download | Pull thread ends with an error, journal remains | "Download paused: no connection" with Resume (retry) |
| App closed during download | `_recover_interrupted` shows a failed job with Retry | Same card on next launch |
| Ollama not installed | `setup_state.ollama_installed = false` | Offer the existing Ollama checkbox with its signed-installer rule |
| Server not running | `App.tsx:88-100` | Restart button, then the diagnostics export |
| Installer script failure | `run_setup` rejects with the last output | Short reason, "Try again", "Save a report" (existing diagnostics bundle) |

## Tests

- Vitest: `Onboarding.test.tsx`, `ModelStep.test.tsx` already exist; add cases for each new step, the skip/resume state
  machine, the label mapping from a fixture hub payload (`aiHubFixture.ts`), and "no simulated reply".
- Python: route tests for `onboarding` settings (default, idempotent write, migration evidence rule).
- Manual (Sandbox): fresh install end to end; interrupted download; no network; low disk; existing-user upgrade (U1, U2
  in MIGRATION_GUIDE.md).
