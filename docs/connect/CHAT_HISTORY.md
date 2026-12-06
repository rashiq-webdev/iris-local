# Chat history on the PC

Every typed or spoken chat exchange (phone, web page, Jarvis Desktop) is kept on this PC so you can read it later and carry on.

- **Where:** `%LOCALAPPDATA%\OpenJarvisLocal\chat_sessions\<id>.json`, one file per chat: title (the first message), times, and the
  messages (what you said, Jarvis's reply, the tool names it used, which brain answered). No audio is stored. Nothing leaves the PC.
- **Limits:** 200 chats (the oldest are deleted first), 1000 messages each, 20 000 characters per message.
- **Who can see which chat:** this PC (Jarvis Desktop, the HUD on this PC) sees every chat. A paired phone, or a call page opened from another machine, sees only the chats it started itself; a chat that is not its own answers "not kept on this PC" and can never be added to by guessing its id. Chats from before this rule belong to the PC.
- **Which chat:** Jarvis Desktop sends a `chat_id` per chat. Without one (phone, web page) the same phone's or page's messages within 30
  minutes form one chat.
- **Continue:** Jarvis Desktop > Chat > History > open a chat, then send a message. Jarvis first loads that chat's last four
  exchanges as its short-term memory (as local exchanges: never given to a cloud brain as history).
- **Delete:** Chat > History > Delete (one) or Delete all chats (this PC only, asks twice). Or delete the files.
- **Switch off:** setting `chat_history` = false (`jarvis-settings`, or `settings.json`): nothing new is kept; existing chats stay until deleted.
- **API:** `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}` (signed in, assistant grant), `POST .../{id}/resume`
  (assistant grant, refused while a request runs), `POST .../{id}/delete` and `POST /api/v1/chat/sessions/delete-all {"confirmed": true}` (this PC only).
