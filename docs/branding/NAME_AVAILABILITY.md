# Name availability: IRIS, IRIS Local, Iris AI, IRIS X AI

Research date: 2026-12-07. Repository base: `4864226` (branch `iris-p0`).

**This is not legal clearance.** It is a desk survey of public web pages and public registries, done with a search tool
and page fetches. It does not replace a trademark attorney's knockout and full search, and it cannot show what is filed
but not yet published. Nothing was registered, bought, signed up for or contacted. The owner must approve any permanent
public branding (see "Owner approval" at the end).

## 1. Summary and recommendation

| Area | Risk | One-line reason |
|---|---|---|
| Existing AI / assistant products named IRIS | **High** | At least four live products use IRIS or Iris AI as an assistant name, one of them a Windows plus Android voice assistant from India with a "hey iris" wake phrase. |
| Trademarks (software, AI) | **Unknown, treat as High until searched properly** | Third-party mirrors show many live IRIS marks in classes 9 and 42, including AI-related ones. The official USPTO, WIPO and IP India databases could not be queried (JavaScript or captcha gated). |
| Domains | **High for bare IRIS names, Medium for "IRIS Local" variants** | Every short IRIS and Iris AI domain checked is registered. Several "irislocal" names showed no registration record (see section 5). |
| GitHub names | **Medium** | No usable bare org name; many repos named iris-ai-assistant; an organisation named IRISX-AI already ships assistant code. |
| Google Play | **Medium to High** | An "Iris AI" assistant app is live; other "Iris" apps exist. |
| Microsoft Store | **Medium to High** | An "Iris Desktop AI" assistant is live in the same category and on the same OS. |

**Recommendation.**

1. Do **not** adopt bare **IRIS** as the permanent public product name on the strength of this survey. The collision with
   a same-category, same-platform, same-country product (IRIS X AI) is the decisive finding. A bare IRIS would also sit
   next to Iris AI (a paid assistant with iOS and Android apps, run by an LLC) and Iris.ai (a research-tools company), which makes
   search and store discovery poor even if no legal conflict follows.
2. **"Iris AI" and "IRIS X AI" are not usable.** Each is the exact name of a live product in the same category (Iris AI on iOS, Android and the web; IRIS X AI on Windows and Android), so they are rejected as candidates, not merely risky.
3. **IRIS Local** is the safer working candidate because it adds a descriptor and no exact-match domain or store listing
   was found for it. It is not clear of risk: IRIS remains the dominant element and "Local" is descriptive, so a
   trademark examiner or an existing IRIS owner would likely treat it as IRIS plus a generic word. Treat it as lower
   risk, not as cleared.
4. Keep the rebrand **reversible** until an attorney search is done and the owner decides. The migration design in
   `docs/branding/MIGRATION_GUIDE.md` keeps every compatibility identifier unchanged, so a different final name costs
   display strings only.
5. Have the owner pick two or three alternates now (a coined word is usually easier to protect than a dictionary word),
   and run the same survey on them before P1 ships any user-visible change. See `docs/release/IRIS_REBRANDING_CHECKLIST.md`.
6. Also note that the current name has collisions too: a Microsoft Store listing named "J.A.R.V.I.S" exists, and the
   project's own FAQ already says "Jarvis" is a working name until trademark checks are done.

## 2. Existing products and services

| Name | What it is | Platforms | Relevance | Source |
|---|---|---|---|---|
| IRIS X AI (IRIS Genesis, IRIS MX, IRIS Desktop) | Voice assistant with cloud or local models, an "offline wake word" and a "hey iris" wake phrase; the site lists IRIS Genesis as releasing 10 to 12 December 2026; presents itself as an unregistered trading name in India; no trademark symbol on the page | Windows 10/11, Android | **Direct conflict**: same category, same two platforms, same wake phrase, same "local" positioning | https://www.irisxai.in/ ; https://github.com/IRISX-AI |
| Iris AI (operated by an LLC; personal assistant by text, iMessage, WhatsApp, with agents) | Paid personal AI executive assistant | iOS, Android, messaging apps | Same category, overlapping name "Iris AI" | https://irisai.app/ ; https://apps.apple.com/us/app/iris-ai-assistant-agents/id6473088049 |
| Iris AI on Google Play (`com.iris.irisapp`) | Android client of the above; a third-party stats page reports roughly 13 thousand downloads | Android | Direct collision on Google Play for the name "Iris AI" | https://play.google.com/store/apps/details?id=com.iris.irisapp |
| IRIS - AI Assistant (Vision Pro voice assistant) | Paid app | visionOS | Same category, different platform | https://apps.apple.com/us/app/iris-ai-assistant/id6477757015 |
| Iris Desktop AI | Free desktop AI helper with a keyboard shortcut, bring-your-own-key | Windows (Microsoft Store) | Same category, same OS | https://apps.microsoft.com/detail/9p7l13hf7tlx |
| Iris v1 | Free local-first Windows AI assistant distributed from a project page | Windows | Same category and positioning | https://supermang617.github.io/IRIS/ |
| Iris.ai | Norwegian R&D and scientific-literature AI company, in business since 2015 | Web | Different product, but a well-known "Iris AI" brand in AI (a search summary says the Iris AI app's own site distinguishes itself from it; not verified) | https://iris.ai/blog/what-is-iris-ai |
| Iris (calendar and inbox assistant) | AI calendar and inbox app | Web, Android | Same word, assistant-adjacent | https://www.textiris.com/ |
| Iris: AI Companions & Friends | Companion chat app | Android | Same word in AI | https://play.google.com/store/apps/details?id=com.irisona.irisme |
| franz491/iris | Early-stage local-first AI chat app (TypeScript, Svelte, Tauri) | Desktop, web | Same "local-first" positioning, same stack, small project | https://github.com/franz491/iris |

Why this matters beyond law: a user who searches "IRIS local AI Windows Android" today lands on IRIS X AI first. Brand
confusion hurts both products regardless of who has the legal right.

## 3. Trademarks

Official databases attempted:

| Registry | Result | Status of this area |
|---|---|---|
| USPTO trademark search (`tmsearch.uspto.gov`) | Page loaded with only a heading; the search needs JavaScript. No data. | **Not searched** |
| WIPO Global Brand Database (`branddb.wipo.int`) | Bot-verification gate (captcha plus JavaScript). No data. | **Not searched** |
| EUIPO eSearch plus | Not attempted directly (it is a JavaScript application); only third-party mirrors surfaced by a web search were read. | **Not searched officially** |
| IP India public search | One address (`tmrsearch.ipindia.gov.in`) returned HTTP 404; the live search page was never reached and is known to need an interactive session. | **Not searched** (the competitor trades in India, so this is the most important gap for an India launch) |

Third-party mirror snippets (each is an **unverified snippet**: the mirrors are not the registries and some details in
the search summaries were inconsistent, so nothing here should be relied on without opening the official record):

| Mark / owner as reported | Jurisdiction | Goods or services as reported | Status as reported | Source |
|---|---|---|---|---|
| IRIS, Iris Software Group Limited, EUTM 006712715 (filed 2008) and 018289683 (registered 2022) | EU | Class 9 computer software and related goods | Registered, renewed; an opposition and a cancellation action were reported for the older one | https://www.trademarkers.co.uk/eu/006712715 ; https://www.trademarkia.eu/en/trademark-detail/iris-018289683 |
| IRIS, Reg. 6622863 | US | Class 42 SaaS with AI and machine learning (assesses knowledge and skills); owner not shown in the snippet | Registered 2022 (as reported) | https://trademarks.justia.com/879/83/iris-87983491.html |
| IRIS BY ARGON | US (international registration) | Machine-learning and predictive-modelling software, classes 35 and 42 | Active (as reported) | https://trademarks.justia.com/792/96/iris-by-79296641.html |
| CLOBOTICS IRIS | US | Class 42 software and AI hardware/software design | Application (as reported) | https://trademarks.justia.com/907/49/clobotics-90749981.html |
| IRIS, American Academy of Ophthalmology | US | Classes 42 and 41 (registry data) | Active | https://trademarks.justia.com/858/68/iris-85868275.html |
| IRIS, Total Intelligence Group | US | Cloud software for law-enforcement data | Active (as reported) | https://uspto.report/TM/90406410 |
| IRIS application, Topaz Labs | US | Classes 9 and 42, image and video enhancement software incl. AI | Application filed 2026 (as reported; the serial number in the snippet looked unusual, verify) | https://www.trademarkia.com/iris-50118490 |

What this shows: IRIS is a crowded mark in classes 9 and 42 (downloadable and hosted software), including AI uses. Whether
any of these is close enough to block an AI assistant depends on goods and services descriptions, likelihood of
confusion and each owner's enforcement, none of which can be judged from this survey. IRIS X AI states no registration
on its own site, which means an unregistered but possibly senior user of the name in India (common-law rights). That
matters even if no registration exists.

**Rating: Unknown, treat as High.** Required next step (owner, outside this audit): an attorney knockout search in
classes 9, 38, 42 (and 35/41 if marketing services are planned) in India, the US and the EU, before any filing.

## 4. GitHub

Read-only checks with the `gh` CLI on 2026-12-07 (`gh search repos`, `gh api users/<name>`).

| Name | Result |
|---|---|
| `iris` | An organisation exists with zero public repositories (the name is taken) |
| `iris-ai` | A user account exists with zero public repositories (taken) |
| `irisai` | An organisation with 5 public repositories (taken) |
| `irisx` | A user account exists (taken) |
| `iris-local` | HTTP 404, so no user or organisation had this name at check time |
| IRISX-AI organisation | Hosts IRIS-AI (a desktop assistant, 235 stars at check time; search results list the same repository under two owner names), IRIS-GO and IRIS-Zero |
| Repository search "iris ai assistant" | Many small repositories (for example `vuraul94/iris-ai-assistant`, "a 100% local, free voice assistant for Windows", and `ppla766/IRIS-Android`); none large, but the namespace is crowded |

**Rating: Medium.** No repository name is blocked by a large project, but an organisation called `iris-local` being
free today is not a reservation, and the search result for the category is dominated by IRIS-named assistants.

## 5. Domains

Public lookups only (DNS resolution plus the public RDAP service at `rdap.org`), 2026-12-07. Nothing was registered.
RDAP returning 404 means "no record found by this service", which is not proof the name is available: some registries
are not covered by the aggregator and a name can be reserved, premium or on hold. Confirm at a registrar before relying
on any of these.

| Domain | Result |
|---|---|
| iris.com, iris.ai, iris.app, iris.in, iris.dev | Registered |
| irisai.com, irisai.app, irisai.in, iris-ai.com | Registered |
| irisx.ai, irisxai.in | Registered (the second in July 2026, matching the IRIS X AI launch) |
| irisassistant.com, getiris.com, useiris.com, irisintelligence.com | Registered |
| irislocal.com | Registered (March 2025), no web address in DNS |
| irislocal.app, irislocal.ai, irislocal.in | RDAP found no record |
| iris.so | RDAP found no record, **but the name resolves in DNS, so treat it as in use** |

**Rating: High for bare IRIS and Iris AI names; Medium for IRIS Local** (the `.com` is taken, the `.app`, `.ai`, `.in`
variants could not be shown as taken). Note the product's website is currently served from a free dynamic-DNS
subdomain, so a real domain decision is also needed independent of the name.

## 6. App stores

| Store | Findings | Rating |
|---|---|---|
| Google Play | "Iris AI" (`com.iris.irisapp`) is a live AI assistant app; "Iris: AI Companions & Friends" is live; an older voice assistant called iris. was removed in 2014. The Play page text was only partly readable by the fetch tool, so installs and dates came from a third-party stats page. Play also rejects confusingly similar app names on complaint. | Medium to High |
| Microsoft Store | "Iris Desktop AI" is a live free desktop assistant; "Invig Iris" and "Iris: Eye & Body Care" are unrelated; "J.A.R.V.I.S" exists and is relevant to the current name. | Medium to High |
| Apple App Store (not in scope, noted) | At least three assistants named Iris or IRIS exist. | High |

The Android application ID (`com.jarvis.local`) is invisible to users and does not need to change for store naming.
Only the store listing title does, and the title is where the collision bites.

## 7. IRIS versus IRIS Local

| Question | IRIS | IRIS Local |
|---|---|---|
| Exact-match collisions with live assistants | Several | None found for the exact phrase |
| Trademark distinctiveness | Weak: common word, crowded classes | Slightly better, but "Local" is descriptive and IRIS dominates |
| Domain | Taken everywhere checked | `.com` taken; `.app`, `.ai`, `.in` not shown as taken |
| Search and store discovery | Poor (dominated by existing apps) | Better, and "local" states the privacy promise |
| Fit with the product | Short, friendly voice name | Describes what makes the product different |
| Wake word | "Hey Iris" is already used by IRIS X AI | Wake word would still be "Hey Iris" unless a different phrase is chosen |

A practical structure if the owner approves IRIS: product name "IRIS Local" in stores, websites and legal text; "IRIS" as
the assistant's spoken name and in the UI once the user is inside the app. This keeps the friendly name where it is
safest (in the product) and the descriptive pair where discovery and conflicts matter. It does not remove the need for
the attorney search.

## 8. Owner approval

No permanent public use of the name (a repository rename, a domain, a store listing, a signed installer or APK with a
new display name, a release announcement, a trademark filing) may happen until the owner approves it in writing after
seeing this document and an attorney search. The checklist gates are in `docs/release/IRIS_REBRANDING_CHECKLIST.md`.

## 9. Method and limits

- Web search and page fetch tools, 2026-12-07; every URL above was returned by a search or fetched on that date.
- Third-party summaries (store statistics, trademark mirrors) are labelled as such; where two sources disagreed the
  doc says so or leaves the value out.
- Personal details published by the IRIS X AI site (operator name, contact details) are deliberately not repeated here.
- Not covered: Apple App Store depth, social handles, Indian state-level business names, common-law use outside search
  results, phonetic and translation equivalents (for example in Tamil), and non-English markets.
