# Brand identity (draft, pending name approval)

Base commit `4864226`, 2026-12-07. The product name is **not approved** (`NAME_AVAILABILITY.md`); "IRIS" below is the
working candidate. Nothing in this file may be published before the owner's approval.

## 1. Principles

1. **Yours.** The product runs on your devices and keeps your data there. The name, the tone and the visuals never
   suggest a cloud service or a surveillance product.
2. **Calm and precise.** Dense where it helps, quiet otherwise, one accent colour. No neon, no idle animation.
3. **Honest.** We say what works today, label experimental features, never show simulated results, never claim a wake
   word, model or feature that is not verified (the same rule as `docs/branding/WAKE_WORD_TEST_REPORT.md`).
4. **In control.** Consequential actions ask first; pause and emergency stop are always visible.
5. **Plain language.** Short sentences, no jargon on the first screen; English and Tamil.
6. **Original assets only.** No third-party marks or borrowed characters (the old name came from a fictional AI; the
   new identity must not depend on any film or franchise).

## 2. Taglines (from the brief)

- Primary: **Your devices. Your intelligence. Your control.**
- Secondary: **Personal intelligence, beautifully connected.**
Existing website title already uses a close form ("your devices, your intelligence, your control",
`website/app/layout.tsx:8`). Tamil versions to be written and reviewed by a native speaker.

## 3. Voice and tone

Direct, warm, not chatty. Say what happened and what to do next. No exclamation marks in errors, no blame, no
anthropomorphic claims about feelings. Examples: "Your computer is not answering. Restart IRIS?" rather than "Oops!".
The assistant's spoken name is the product name; greeting text is a constant (`REBRANDING_PLAN.md` section 3).

## 4. Name usage (conditional on approval)

- Product: "IRIS Local" (or the approved name) in stores, legal text and the website title; "IRIS" as the assistant's name
  inside the app. Always capitalised as IRIS only if the owner chooses an acronym treatment; otherwise "Iris". Decide once.
- Do not use "AI" as part of the name (it collides with many marks, `NAME_AVAILABILITY.md`).
- Wake phrase: "Hey Jarvis" until a model passes evaluation; never advertise "Hey Iris" before then.

## 5. Visual concept

An iris is an aperture: a ring that opens and closes. The mark is a ring with a small gap or a single node, drawn with
the existing cyan. It must work at 16 px (tray), as a monochrome silhouette (Android themed icon) and as a pure outline.
The voice orb is the ring in motion states; since 2026-12-08 the Companion orb is the Iris eye itself (`COMPANION_EYE.md`), drawn from the same iris ring, which keeps one visual vocabulary. The current
desktop already shows a ring beside the product name (`Onboarding.tsx:57`, class `ring`), so the concept builds on
what users already see.

## 6. Colour, type, motion

See `DESIGN_SYSTEM.md`. Summary: dark navy canvas, cyan accent, indigo and violet as secondary accents, Inter typeface
(already bundled), motion only in response to user action or real activity.

## 7. Do and do not

| Do | Do not |
|---|---|
| Use the palette tokens and the approved logo files | Recolour, stretch or add effects to the mark |
| Show real states (listening, thinking, speaking) | Animate while idle |
| Say "local" only where the data really stays local | Imply a feature exists because the UI mentions it |
| Credit upstream projects in notices | Use other products' names or marks as part of ours |
