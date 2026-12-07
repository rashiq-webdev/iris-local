# Design references (Stitch)

Design references and generated assets used by the IRIS work. Nothing listed here is shipped as an asset: references are
looked at, then rebuilt with the app's own React components and tokens.

| Date | Item | Source | Use | Shipped? |
|---|---|---|---|---|
| 2026-12-07 | Screen "IRIS Help Center - Windows Desktop" (id 7a24c6dd20e241c0b6c8c3650ae40b69) | Google Stitch, project 13663376062958508468, design system "IRIS Obsidian Cyan"; **generated design reference** | Visual reference for `desktop/src/views/Help.tsx` (layout: search, categories, article list, recent and saved) | No. Screenshot and HTML were viewed only; no pasted markup, no image copied into the repo |
| 2026-12-07 | Screen "IRIS Help AI - Windows Desktop" (id cc29aa9bd2c74d10aefa4be47f6db9cf) | Google Stitch, same project; **generated design reference** | Visual reference for `desktop/src/ui/HelpPanel.tsx` (floating panel, context chip, source line, action buttons, offline badge, helpful yes/no) | No. Same as above |

Both are AI-generated mock-ups. Elements of them with no backing in the product (guided tours, "Export support report",
"Switch to Fast AI", "Check free storage", "View model details", an inline model link) were not built. Colour: primary
`#22D3EE` (`jarvis_core/help_brand.PRIMARY_COLOR`), used as a fill or border; text on it is dark ink.
