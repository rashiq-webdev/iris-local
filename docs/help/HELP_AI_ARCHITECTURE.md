# Help AI and Help Center: architecture (design only)

Base commit `4864226`, 2026-12-07. Nothing here is implemented. Inventories the design depends on are in
`KNOWLEDGE_BASE.md`; the threat model is `SECURITY_REVIEW.md`.

## 1. Goals and non-goals

Goals: answer "how do I..." and "why does it say..." questions inside the app, in English and Tamil, **offline**, with
sources, and offer to open the right screen. Work with no AI model installed. Add no resident process and no new model.

Non-goals: running commands, changing settings, browsing the web, reading user files or conversations, or acting on the
user's behalf. Those stay with the existing assistant and its permission broker.

## 2. Layers

```
question (typed, or spoken through the existing voice path)
   -> normalise (lowercase, Tamil/English synonyms)       jarvis_core/help_search.py   (new)
   -> retrieve  (SQLite FTS5 over the article index)       help.sqlite3, built at install/update (new)
   -> rank + filter (platform, app version, screen context, experimental flag)
   -> answer builder
        a. deterministic: show the best article's steps, with title and "last verified" date
        b. optional: the already-running local model rewrites the retrieved steps in plain words
   -> navigation suggestion: feature id -> screen id from the registry (allow-list)       (new, data only)
   -> optional read-only diagnostics summary (allow-listed fields)                         (existing routes)
```

Only layer (b) uses a model, only when one is installed and idle, only with the retrieved text as input (SECURITY_REVIEW.md
rules R1 to R6). With no model, (a) is the product.

## 3. Retrieval

- **SQLite FTS5 first.** The Python standard library already ships `sqlite3` and the project already uses SQLite
  (`jarvis_core/maintenance.py:32` lists four databases); a new `help.sqlite3` is derived data and may be deleted and
  rebuilt at any time. FTS5 availability in the bundled Python must be checked in P4 (`SELECT sqlite_compileoption_used('ENABLE_FTS5')`); if absent, fall back to a pure-Python BM25 over the same JSON.
- **Synonyms:** a small table in the knowledge base (`"mic" = "microphone"`, `"hey jarvis"` = wake word, Tamil terms
  with transliterations) expands the query before search. Tamil text is indexed in a second column with Unicode
  tokenisation (`unicode61`); no stemming claims are made for Tamil without a test.
- **Screen context:** the UI passes the current screen id and, on Android, the tab; articles tagged with that screen get a
  rank boost. Context is a hint, never required.
- **Embeddings: not in v1.** They would need a model resident or loaded on demand; keyword plus synonyms plus screen
  context is enough for a few hundred articles. Revisit only if the P4 test set shows recall below the threshold in
  `TEST_PLAN.md`.
- Size: a few hundred articles are well under 1 MB of text.

## 4. Knowledge base delivery

Source of truth: version-controlled files under `docs/help/kb/` (JSON front matter plus Markdown), format in
`KNOWLEDGE_BASE.md`. A build script (P4) validates and compiles them to `help-kb.json` (shipped inside the app payload,
read-only) and the PC builds `help.sqlite3` from it. Android ships the same compiled JSON in `assets/` and builds an
in-memory index at first use (a few hundred rows). Each article carries `appVersion` and `lastVerifiedCommit`; articles
for features that are `experimental` in the registry carry the label and are never presented as stable.

## 5. Where it appears

| Platform | Placement | Notes |
|---|---|---|
| Windows | A Help item in the navigation (`desktop/src/nav.tsx` System group) opening a panel; Ctrl+K palette gets a "Help: ..." entry (`nav.tsx` palette builds commands from `SECTIONS`); contextual "?" on onboarding steps | React panel inside the existing window; no new window or process |
| Android | A Compose bottom sheet opened from the app bar or Settings, and from setup steps | Inside the activity. **Needs no overlay permission**: it is ordinary app UI. The floating Companion is not used for Help, so users who never granted "Display over other apps" still get Help |
| Search entry points | Typed question box; voice question goes through the existing voice path as ordinary text | |

## 6. Screen and feature registry

The registry maps `featureId -> screenId` and is generated, not hand-maintained:
- Desktop: `SECTIONS` in `desktop/src/nav.tsx` (13 sections), plus tab ids inside Settings (5), AI Hub (6) and Devices (3).
- Android: `FeatureRegistry.ALL` (40 features) with `FeatureTarget` (Tab, Screen, Classic, DeepLink, LocalAction) and the
  `FeatureIntents` resolver in `companion/core/CompanionNotifier.kt:26-50`.
A test compares the registry used by Help with the real nav and registry so a renamed screen fails CI (TEST_PLAN.md).
Full inventory in `KNOWLEDGE_BASE.md`.

## 7. Navigation actions

An article may list `navigation: [{type: "screen", id: "ai-hub", tab: "brains"}]`. The UI renders a button "Open AI Hub".
Pressing it calls the app's own router with an id from the allow-list. Anything else (URL, command, intent extra) is
rejected by the validator at build time and ignored at run time. Actions that change state are never navigation; they
remain ordinary screens where the existing confirmation dialogs and the permission broker apply.

## 8. Diagnostics (read only)

Help may ask "what is wrong right now?" and show a redacted summary built from an **allow-list of fields** of routes that
already exist: `GET /api/v1/health`, `GET /api/v1/status`, `GET /api/v1/voice/status`, `GET /api/v1/ai-hub` (hardware,
storage, selected model, download state) and the setup status object proposed in `docs/onboarding`. Field list and redaction in
`KNOWLEDGE_BASE.md` section 6. The summary is shown to the user and may be copied; it is never executed and never sent
anywhere by Help.

## 9. Error taxonomy

Each user-facing error gets a stable code (`IRIS-<AREA>-<NNN>`) and one KB article with: plain meaning, likely causes,
steps in order of cheapness, and the screen to open. Producers return the code next to the existing message so nothing
that parses today breaks. Inventory in `KNOWLEDGE_BASE.md` section 7.

## 10. Resource budget

No resident model; no background indexing thread (index rebuilt at install, update or on version change, a few seconds
at most, in a worker thread); queries are in-process SQLite (milliseconds). The optional rewrite uses the model the user
already selected, with the existing `keep_alive` behaviour, and is skipped when the GPU is busy (the existing adapt-to-gpu
logic) so Help never evicts the user's work.

## 11. Voice

A spoken help question reaches the same function as a typed one. The answer is read with the existing text to speech
path; navigation buttons are shown, never auto-pressed.

## 12. Open decisions

1. Whether the optional rewrite ships in v1 (recommended: no; ship deterministic answers first).
2. Tamil articles: all or priority set first (recommended: top 30 how-to and all error articles).
3. Whether Help articles are also published on the website (recommended: yes, from the same source, in P5).
