---
name: iris-usability-lab
description: Run AI-simulated nontechnical-user journeys against IRIS (website via Playwright MCP, Android via the visible-UI driver) and report findings. Use to find usability problems before human testing; results are engineering evidence, not human research.
---

# IRIS usability lab

## Activate when
Evaluating onboarding, setup, voice, help, privacy or recovery flows, or re-checking them after a fix.

## Required tools
- Playwright MCP, project-scoped in `.mcp.json`, pinned `@playwright/mcp` 0.0.86 (`testing/lab`, Edge, headless). Smoke test: `node testing/lab/smoke_playwright.mjs`.
- `iris-android-tester` for the native Android app.
- Personas in `testing/lab/personas/*.md` (beginner, Android-first, computer-user-no-AI, Tamil-speaking limited English, accessibility-focused).

## Workflow
1. Pick persona and task. Start a separate agent context per persona; give it only the persona text, the task, and what is visible.
2. The persona acts through visible controls only (Playwright snapshot / `ui` output). No source, no hidden routes.
3. Record per task: persona id, task, completed, interactions, navigation mistakes, confusing terms, errors, screenshots, accessibility issues, suggested fix.
4. Rank findings: user impact, frequency across personas, task-completion impact, accessibility, security, recovery difficulty.
5. Fix confirmed issues in small commits, re-run the same task, keep before/after screenshots.

## Evidence rules
Everything is labelled "AI-simulated usability evaluation". Never present agent steps or duration as human completion time. Never claim the personas replace the 3-5 human testers (see `docs/testing/REMAINING_HUMAN_VALIDATION.md`).

## Safety
Synthetic accounts and data only. Do not optimise the app only to satisfy the personas: a fix needs a real, reproducible problem.

## Acceptance
Each task has a log, screenshots and a verdict; every fix has a before and an after.

## Failure handling
If a persona cannot proceed, record that as the finding and the point of failure; do not hint or add knowledge to unblock it.
