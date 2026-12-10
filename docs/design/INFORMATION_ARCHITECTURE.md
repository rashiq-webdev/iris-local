# Information architecture

Status: proposal for owner review. Nothing here is implemented. Stitch screens use synthetic data.

## Primary navigation (both platforms)
1. Home
2. Ask Iris
3. Devices
4. Activity
5. Settings

Android already ships exactly these five tabs (Home, AI, Devices, Activity, Settings in `AppShellActivity.kt`). The change there is the label "AI" becoming "Ask Iris" and the content behind each tab. The desktop today uses a grouped sidebar (Intelligence, Connect, Productivity, System) with about 15 views, so the five-item structure is a real simplification there.

## Where today's desktop views go
| Today's view | New home |
|---|---|
| Overview | Home |
| Chat | Ask Iris |
| Jarvis Live / LiveCall (preview) | Ask Iris, voice conversation |
| AI Hub, Brain profiles, Community, Security Lab | Settings > AI and models (also reachable from Home suggestions and Ask Iris model picker) |
| Memory | Settings > Your assistant > Memory |
| My devices, Pair, Privacy and network | Devices |
| Files, Phone screen | Devices > selected device |
| Companion | Settings > Companion |
| Notifications | Settings > Notifications, and Activity for items |
| Tasks, Reminders | Activity |
| Developer (Claude Code, Codex) | Activity > Developer |
| Security (permissions, audit, lock) | Settings > Privacy and security |
| Settings (General, Brain, Voice, Startup and safety, About) | Settings, regrouped |
| Help | Help button in the nav footer plus Help Center |
| Appearance, Preferences | Settings > Appearance, Personalization |

## Global features
- Global search in the title bar finds chats, files, devices and settings.
- Help is one docked entry in the navigation footer (not a floating button), so it never covers content. Found in review of the first Stitch screens: a floating Help button covered the Send button and a card.
- Quick actions on Home and in the Companion are the same favorites list.

## Open question for the owner
Whether AI Hub deserves a sixth tab. The brief asks for five. AI Hub is a one-time and occasional task for ordinary users, so it sits under Settings with entry points from Home. Revisit if testing shows people cannot find it.

## Update 2026-12-09
Windows primary nav is six items: Home, Ask Iris, AI Hub, Devices, Activity, Settings (Help docked in the footer). AI Hub tabs follow the product: Overview, Explore models, Installed, Downloads, Brains, Community. Windows Companion is a proposed surface (not implemented).
