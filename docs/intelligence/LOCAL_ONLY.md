# Strict local-only mode

Setting `local_only_mode` (default **off**). When it is **on**, no request text, audio, transcript, screen content or
tool result is sent from this PC to a cloud AI, LLM or speech service, for Jarvis Live, voice calls, phone talk,
typed chat and PC commands. It fails closed with one plain sentence the user can read or hear:

> Local-only mode is on: this stays on your PC.

Nothing falls back silently to another cloud. Where a local equivalent exists and the user did not ask for the cloud
(the brain for ordinary requests, the PC's own voice), Jarvis uses it and audits the block; where the user asked for
something that can only be cloud ("ask cloud: ...", the Claude relay, sending to Claude Code or Codex), it refuses and
says the sentence.

## How it is enforced

One module, `jarvis_core/strict_local.py`, holds the check (`enabled`, `guard`, `audit_block`, `SENTENCE`,
`CloudNotAllowed`). The setting is read fresh from the settings store on every check, so flipping it applies to the
very next call, and the cloud engines check again inside every `generate()`, so a turn that is already running stops
sending. If the setting cannot be read, the check fails closed (treats it as on).

Layers: (1) `models.ensure_cloud_allowed`; (2) every cloud engine factory (`make_claude_engine`, `make_cloud_engine`,
`cloud_compat.make_compat_engine`) and every engine `generate()`; (3) `runtime.cloud_ready` / `cloud_for_all` report
False and `runtime.build` forces the local brain and never builds a cloud engine; (4) the server routes and speech
functions below; (5) the broker and `permissions.authorize` for Claude Code / Codex; (6) the phone.

Every blocked attempt is audited as `local_only` / `blocked` with `kind` and `provider` only, never content.

## Turning it on and off

| Who | On | Off |
|---|---|---|
| This PC (Jarvis Desktop, HUD at the PC) | yes | yes, confirmed, not while paused |
| Paired phone with the `assistant` grant | yes, also while paused | never (403) |
| Phone without the grant, or signed out | no (403 / 401) | no |

`POST /api/v1/settings/local-only {"on": bool, "confirmed"?}` (permission action `settings.local_only`, listed in
`permissions.ROUTES`), the desktop Settings toggle "Strict local-only mode", and `jarvis-settings local-only
[show|on|off]` (off asks for a typed yes). The flag is in the signed-in status payload (`/api/v1/status` as `local_only_mode`, and
inside `cloud`) and in `/api/v1/security`. It is not in the unauthenticated `/api/v1/health`.

## Audit

Modules that name a cloud AI host or SDK are the allowlist in `tests/test_local_only.py` (`AUDITED`); a static test
fails if a new `anthropic`/`openai` import or a Groq, Anthropic, Google generativelanguage, OpenRouter, Cerebras,
Mistral, Together, DeepSeek, x.ai or Fireworks host appears anywhere else in `jarvis_core`, `jarvis_server`,
`jarvis_live` or the top-level scripts.

| Path | What leaves the PC | How it is gated now |
|---|---|---|
| `jarvis_core/models.py` Groq engine (`make_cloud_engine`, `GroqEngine`) | the prompt, history, tool results to api.groq.com | `strict_local.guard` at build and in every `generate()`; `ensure_cloud_allowed` |
| `jarvis_core/models.py` Claude engine (`make_claude_engine`) | prompt/tool results to api.anthropic.com, or to the `claude_base_url` proxy (which forwards to the cloud) | same guard, also when the base URL is a localhost proxy |
| `jarvis_core/models.py` `make_engine` with an Ollama `:cloud` / `-cloud` tag | the prompt, run on Ollama's servers | refused in strict mode; the model catalogs already hide such tags |
| `jarvis_core/cloud_compat.py` (OpenRouter, Cerebras, Mistral, Together, DeepSeek, Gemini, xAI, Fireworks, the user's custom https endpoint) | the prompt, history, tool results | `strict_local.guard` in `make_compat_engine` and in `generate()` |
| `jarvis_core/runtime.py` `choose_brain`, `build`, `cloud_for_all`, `cloud_ready` | decides cloud vs local | cloud_ready/cloud_for_all False; build forces `brain = "local"` (audited) and guards the cloud branch again |
| `jarvis_core/speech.py` `gemini_wav` (Gemini TTS) | the reply text to generativelanguage.googleapis.com | guard raises before any key is read; `synthesize` skips Gemini and speaks with this PC's voice (audited as `cloud_speech`) |
| Speech recognition (`speech.py`, Live agent STT) | nothing: faster-whisper runs on this PC | no cloud STT exists in the code |
| `jarvis_server/phone_app.py` `brain_relay` (`/brain/v1/messages`) | the phone brain's messages, with the PC's Claude key, to Anthropic | 403 with the sentence (also with a localhost proxy) |
| `jarvis_server/phone_app.py` `app_google_key` (`/app/google-key`) | hands the PC's Gemini key to the phone so the phone calls Gemini directly | 403 with the sentence; the key is never read |
| `jarvis_server/phone_app.py` `app_connect_info` | nothing out; it publishes `local_only_mode` to the paired phone | the phone's settings feed |
| `jarvis_server/voice.py` (`/turn`, `/text`, `/api/v1/chat`, `/api/v1/chat/stream`, Jarvis Live chat) | whatever the brain would send | brains are forced local; `brain: "cloud"` ("ask cloud: ...") answers the sentence without running; a `CloudNotAllowed` is shown as the plain sentence, not "Jarvis error" |
| `jarvis_server/control.py` `brain_set` / `brain_cloud` / `brain_claude` | switches the cloud brain on | 409 with the sentence |
| `jarvis_core/livekit_server.py`, `jarvis_live/agent.py`, `jarvis_server/live_voice.py` | LiveKit is self-hosted (`ws://127.0.0.1`); the agent's only HTTP target is `http://127.0.0.1:8765/api/v1` (this server's own STT, TTS and chat routes) | nothing extra; covered by the rows above |
| `jarvis_core/router.py` fast commands | nothing (local tools) | no model involved |
| Tools `claude_code_send`, `claude_code_start`, `open_claude_code_window`, and Codex send (`/codex/send`, `/claude/send`, `/claude/start`) | the user's message to Claude Code / Codex, which are cloud agents | refused: broker denial, `permissions.authorize` 403, and `guard` in the lowest functions (`claude_code_*`, `claude_terminal_type`, `claude_app_type`, `codex_status.send`, so `claude_retry` is covered) |
| Android `PhoneBrain.kt` Claude via the PC relay, Gemini with the PC's key, Claude with a phone key | the request and tool results to Anthropic or Google | `LocalOnly.kt` decides before anything is built; refuses with the sentence; see "Phone" |

### Phone

The PC publishes `local_only_mode` in `/app/connect-info`. The phone stores the last explicit true/false it received
in a file (both app processes read it). A failed fetch or a missing field never changes the stored value, so a phone
that last heard ON stays ON when the PC is unreachable. `PhoneBrain.ask` reads the setting before it builds any client:
ON means no Claude, no Gemini, no phone key, and no phone brain at all (the phone-control brain has no local model, so it
is disabled rather than substituted). A request that is not about the PC is sent to the PC over the existing
authenticated path, where the local brain answers. A relay refusal (403) also settles it: the phone either sees the sentence in the SDK's message or asks the PC at once, and
keeps whatever it last heard if the PC cannot say.
Remaining window: if the phone was off the PC for a long time and the owner turns the mode on meanwhile, the phone
learns it at its next successful contact with the PC (its probe in `PhoneBrain.ask`, or the periodic Connect sync).

## What strict mode does NOT guarantee (exactly)

- **Web tools** (`web_search`, `read_webpage`, `open_website`, `youtube_search`, `play_on_youtube`, the browser tools)
  still work. They send a search query or a URL to a search engine or website, not to an AI service. Enforcement is
  `taint.py`: once a request has read untrusted or personal content (web pages, documents, windows, the screen,
  memory), a URL the user did not give, and, in strict mode only, a search query that is not the user's own words,
  needs the owner's approval first. A query the user dictated is sent as written, and a query composed before any
  such content was read is not gated. Treat these as network use, not AI-data egress.
- **Claude Code and Codex session tools** are refused as above, but sessions the user drives themselves in their own
  terminals are theirs and are not touched. Read-only status tools (`claude_code_activity`, `claude_status_check`, the
  public status page) stay; the status check fetches a public page and sends no user data.
- **Network infrastructure**: DuckDNS, Tailscale and WireGuard connections, Windows/Tailscale tunnelling, push
  notifications (`jarvis_push`, FCM / Mozilla push: short task titles and reply snippets), GitHub release checks,
  pip/model downloads. These carry connectivity or updates, not AI requests, but they are network traffic.
- **Model downloads** from the Ollama library or Hugging Face (including the phone's on-device model) are network, not
  AI-data egress: no prompt is sent.
- **Browser speech**: the desktop chat page (`speechVoice.ts`) and `voice_call.html` fall back to the browser's own
  voices. In strict mode they use only a voice with `localService` true and stay silent if there is none (Edge "Online
  (Natural)" and Chrome "Google" voices are not local). This relies on the browser reporting `localService` honestly.
  Browser speech *recognition* is not used by Jarvis.
- **Android speech**: the phone's recognizer asks for offline recognition (`EXTRA_PREFER_OFFLINE`), which is a hint,
  and the phone's text-to-speech engine is the system's. Not guaranteed to be on-device.
- **MCP servers and skills** the user installed may talk to the internet themselves; Jarvis does not inspect them.
- **`run_shell`, `run_dev_command` and browser automation** can run anything the user approves, including tools that
  call cloud services. They stay under the usual approvals.
- **Restoring a backup** replaces settings and can turn the mode off; do it only on this PC.
- Someone with the local files can edit the settings database directly; this mode is a software guarantee on Jarvis's
  own code paths, not a firewall.
