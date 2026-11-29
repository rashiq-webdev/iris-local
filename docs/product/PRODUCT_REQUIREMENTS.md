# Jarvis for Windows and Android: product requirements (public launch)

Source: the owner's brief "Jarvis — Windows & Android open-source product launch" (2026-11-28). It extends, and does not
replace, the Jarvis 2.0 brief (docs/v2) and the Jarvis Connect requirements (docs/connect/PRODUCT_REQUIREMENTS.md, R1–R11),
which stay in force unless this document overrides them.

## Goal

A free, open-source, local-first AI assistant and cross-device system for **Windows PCs and Android phones/tablets**, that an
ordinary user can download from an official website, install without programming knowledge, pair, and use securely.

## Scope

| In scope | Out of scope (for now) |
|---|---|
| Windows desktop app (Tauri + React) | macOS, Linux, iOS |
| Android app (native Kotlin; Compose introduced step by step) | A separate browser-based app (the existing browser remote control stays) |
| Official website (Next.js, static hosting) | Paid hosting, a domain, or paid services without the owner's approval |
| Public open-source repository (sanitised) | Making the private repository public without approval |
| Installers, update and release infrastructure | Publishing any public release without approval |

The architecture stays open to more platforms later, without building abstractions for them now.

## Product principles

Free core; local-first AI; no mandatory account, cloud or paid API; secure pairing; per-device permissions; premium,
beginner-friendly UX; hardware-aware (must work on CPU-only and low-memory PCs, not only the development RTX 4070);
no regression of working features.

## Requirements by area

| ID | Area | Requirement | Acceptance |
|---|---|---|---|
| P1 | Intelligence | Brains: Reflex (no model), Fast (Ollama), Deep (Colibri, after a benchmark), Coding, optional Cloud (Claude/Groq, explicit consent). Routing, hardware detection, model recommendations/installation/loading, streaming, tools, cancellation, memory, MCP, skills, tasks, English + Tamil voice. Every engine behind the existing permission broker. | Colibri benchmarked against Ollama on real hardware before it is enabled by default; routing eval passes |
| P2 | Connect | Everything in docs/connect R1–R11 (O+ Connect-inspired), documented APIs only; supported vs manufacturer-specific vs experimental stated per feature | Per feature, hardware-verified on real devices |
| P3 | Privacy Mode | Physical monitors hide private content while authorised remote control continues; Windows and Android toggles; auto-on, lock on disconnect, local mute, local emergency exit, safe recovery (network loss, crash), restore display + audio, immediate end on revocation, audited | Physical monitors observed on real hardware; never a plain black overlay; never bypass Windows authentication; no stored Windows PIN mechanism in the public product |
| P4 | Windows UI/UX | Original premium design system (light/dark/AMOLED, optional cinematic), navigation Home / Intelligence / Connect / Productivity / System, global search, AI chat with streaming + approvals, voice-reactive visualisation tied to real states, compact assistant, remote desktop toolbar, dual-pane file manager | Real backend behind every screen; reduced-motion + low-end fallbacks; accessibility checks |
| P5 | Android UI/UX | Native, incremental Compose; five sections Home / AI / Devices / Activity / Settings; remote desktop (touch/trackpad, keyboard, monitors, Privacy Mode); keep the wake word, services and voice | Tested on more than one manufacturer; OEM background limits explained to users |
| P6 | Onboarding | Windows: welcome → hardware → model recommendation with download size → consent install → test → voice → permissions → QR pairing. Android: welcome → standalone or PC-connected → pair → permissions → test → voice | Nothing sensitive enabled silently; retry/skip/recovery |
| P7 | Open source | Licence audit (Apache-2.0 proposed for original code, owner decides); remove or isolate non-redistributable parts; remove personal data from the source and history (sanitised public repo if needed); required community files | Audit tables in OPEN_SOURCE_READINESS.md; secret scan of the full history; credentials rotated if ever committed |
| P8 | Windows installer | EXE (+ MSI where useful), optional portable; dependency/hardware detection; no manual Python; repair, clean uninstall (keep or remove data), secure updates; no model weights bundled; no silent privileged/unsigned drivers | Clean install + uninstall on a fresh Windows machine/VM |
| P9 | Android distribution | Signed APK, AAB, F-Droid where eligible; keys never in the repo; updates keep pairing | Install + update on real devices |
| P10 | Updates | Stable/beta/nightly, signatures + SHA-256, release notes, rollback where possible | Tampered update refused (test) |
| P11 | Website | Next.js static site: home, features, download centre (real release metadata only), hardware compatibility tool, docs, changelog, privacy, security, FAQ | No fabricated links or claims; experimental features labelled |
| P12 | CI/CD | Python, React, TypeScript, Rust, Tauri, Android, website builds; vulnerability + licence scans; SBOM; checksums; approval before publishing | Green pipeline on the real repository |
| P13 | Performance | Measured per hardware tier: startup, idle CPU, RAM/VRAM, first token, tokens/s, voice latency, stream fps/latency, transfer speed, phone battery | Only measured numbers are published |
| P14 | Security testing | Pairing, revocation, refusal, Privacy Mode, crash/network recovery, installs/updates/uninstall, emergency stop | Critical issues fixed before any release |

## Status vocabulary

Planned → Implemented → Unit tested → Integration tested → Hardware verified → Release ready → Released.
A mock or unit test never counts as hardware verification.

## Launch milestones

A Stabilisation → B Intelligence → C UI/UX → D Distribution → E Website → F Public beta → G Stable v1.0
(see RELEASE_ROADMAP.md for the plan and IMPLEMENTATION_STATUS.md for evidence).

## Needs the owner's approval

Public repository or release, a domain or paid service, privileged driver installation, the final licence, the public
product name (Jarvis is a working name until naming and trademark checks).
