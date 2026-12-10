# Design concepts

Three Home screens were generated in Stitch from the same content, each in a different direction. This is a comparison of the generated results against their briefs, not user testing.

| Concept | Screen ID | Character | Strength | Risk |
|---|---|---|---|---|
| A Obsidian Intelligence | 2ef02e505bdd4a55ae7f1d09b88acf4d | Dark, list rows, command bar, keyboard hints | Precise, fast for power users | Reads as a developer tool to a non-technical user |
| B Everyday Intelligence | fc717e48a3814beda30c29cd092a3f98 | Light, very large type, friendly language | Easiest to understand, accessible | Least distinctive, generic |
| C Iris Aurora | 6ecb2ed82dd8461e9d1e481a30253eb5 | Large luminous eye, spectral light | Most recognisable identity | Easy to overdo glow and decoration |

## Recommendation
The owner's preferred blend: Everyday usability (plain language, large text, one primary action) + Aurora identity (the eye as the hero on Home and voice, nowhere else) + Obsidian precision (dark ground, crisp hierarchy, restrained cyan). The refined Home (`359df8790d9349178dad8c8e7fadbf3a`) and the later screens use that blend through the IRIS Aurora Design System (dark) and IRIS Aurora Light (light, `assets/16787503215577243694`).

Note: Concepts A and C were generated with the dark design system attached by default, so their difference comes from layout and content treatment, not from a different palette. Concept B has its own light system.

## Rules that came out of review
- The eye is a hero only on Home and the voice screen. Elsewhere it is a small mark.
- Help is docked, never floating over content.
- Status always uses an icon plus a word.
- Designer notes never appear as visible UI text (one did in the first Devices draft).
