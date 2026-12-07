# Tamil glossary for Help, tours and the support report

Status: **not reviewed by a native Tamil speaker.** Every Tamil string added with the guided tours, the support report, the
quick check and the Help panel (`help/kb/tours.json`, `desktop/src/help.ts` `WORDS.ta`) is flagged `tamil_reviewed: false`
(tours) or covered by `TAMIL_UI_REVIEWED = false` (interface words). While that is false the Help screen and panel show a
visible notice in Tamil mode, and tour cards show the same notice. Nothing in this repository claims a review. When a native
speaker has checked a string, set the flag for that item in the same commit that records who checked it and when.

## Rules used for the draft

1. Product names stay in Latin script: Iris, IRIS Local, Windows, PC, AI, QR, Wi-Fi, Privacy Mode keeps its Tamil name below. "Hey Jarvis" is a spoken phrase and is never translated or respelled.
2. Buttons are short imperative verbs (the plain "-u" form, for example "தொடங்கு"); sentences address the reader politely ("நீங்கள்").
3. Keep screen names equal to what the Windows app shows. Where the screen is English-only today (for example "AI Hub"), the Tamil text names it in English so the user can find it.
4. Numbers use Western digits.
5. A string that cannot be translated safely is left in English and the Tamil view falls back to English with the existing notice.

## Terms

| English | Tamil (draft) | Note |
|---|---|---|
| Help Center | உதவி மையம் | already in the shipped help |
| Guided tour | வழிகாட்டும் சுற்றுலா | "சுற்றுலா" also means a trip; alternative "வழிகாட்டி" (a guide). Reviewer to choose. |
| Step n of N | படி n / N | |
| Next / Back | அடுத்து / பின் | |
| Skip tour | சுற்றுலாவைத் தவிர் | |
| Pause / Resume | இடைநிறுத்து / தொடரவும் | |
| Done | முடிந்தது | |
| Overview (screen) | மேலோட்டம் | screen is labelled "Overview" in the app |
| Chat | அரட்டை | |
| My devices | எனது சாதனங்கள் | |
| Pair (a device) | இணை | "இணைத்தல்" for the process |
| Pairing code | இணைப்புக் குறியீடு | |
| Privacy Mode | தனியுரிமைப் பயன்முறை | |
| Emergency stop | அவசர நிறுத்தம் | |
| Quick actions | விரைவு செயல்கள் | |
| Support report | ஆதரவு அறிக்கை | |
| Preview | முன்னோட்டம் | |
| Save | சேமி | |
| Quick check | விரைவுச் சோதனை | |
| Read-only | படிக்க மட்டும் | |
| Error code | பிழைக் குறியீடு | codes themselves (for example MODEL_DOWNLOAD_FAILED) are never translated |
| Not included | சேர்க்கப்படாதவை | |
| Local / on this PC | இந்த PC-யில் | |
| Microphone | மைக்ரோஃபோன் | |

## Open questions for the reviewer

- "சுற்றுலா" versus "வழிகாட்டி" for tour.
- Formal versus plain imperative on buttons across the whole app (the Windows app is English-only, so there is no existing precedent).
- Whether "PC" should be written "பிசி". The draft keeps "PC" like the existing Help text.
