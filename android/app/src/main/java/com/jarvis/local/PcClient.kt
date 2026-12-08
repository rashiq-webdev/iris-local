package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject

/**
 * The phone's calls to the Jarvis server on the PC (Jarvis 2.0 milestone 3.8: moved out of JarvisService). Network
 * only: what to show on screen stays in the service. Reading the PC's answers is done by plain functions in the
 * companion, tested on the JVM with the JSON the server sends.
 */
class PcClient(private val key: () -> String?, private val http: Http = Http.DEFAULT) {
    /** One HTTP request to the PC (Jarvis.call); replaceable in tests. */
    fun interface Http {
        fun call(path: String, method: String, body: ByteArray?, deviceKey: String, timeoutMs: Int): Jarvis.Reply

        companion object {
            val DEFAULT = Http { path, method, body, deviceKey, timeoutMs ->
                Jarvis.call(path, method, body, "application/json", deviceKey = deviceKey, timeoutMs = timeoutMs)
            }
        }
    }

    val paired get() = key() != null

    /** A request about the PC, sent as text; the reply to speak (an explanation when it failed). */
    fun ask(text: String): String {
        val key = key() ?: return "This phone isn't paired with your PC yet."
        return try {
            val body = JSONObject().put("text", text).put("lang", "auto").put("speak", false).put("spoken", true)
            val reply = http.call("/text", "POST", body.toString().toByteArray(), key, 180_000)
            replyText(reply.status, reply.body)
        } catch (_: Exception) {
            "I can't reach your PC right now."
        }
    }

    /** What the PC is doing now (/live), or null when it can't be read. */
    fun live(): Progress? {
        val key = key() ?: return null
        return try {
            val reply = http.call("/live", "GET", null, key, 4_000)
            if (reply.status == 200) progress(JSONObject(reply.body)) else null
        } catch (_: Exception) { null }
    }

    fun approve(id: String, allow: Boolean) = post("/approve", JSONObject().put("id", id).put("allow", allow), 8_000)

    /** Stop / ✕: the PC stops the phone's request (declines its approval, runs nothing more). */
    fun cancel() = post("/control", JSONObject().put("action", "cancel"), 5_000)

    /** New notifications and waiting prompts since `since` (long-polls up to ~25 s); null on failure,
     *  Feed.REVOKED when the PC no longer knows this phone. */
    fun events(since: Long): Feed? {
        val key = key() ?: return null
        val reply = http.call("/app/events?since=$since", "GET", null, key, 40_000)
        if (reply.status == 401) return Feed.REVOKED
        return feed(JSONObject(reply.body), since)
    }

    private fun post(path: String, body: JSONObject, timeoutMs: Int) {
        val key = key() ?: return
        try { http.call(path, "POST", body.toString().toByteArray(), key, timeoutMs) } catch (_: Exception) { }
    }

    /** The PC's live state, as the card shows it. */
    data class Progress(val approvalId: String, val approvalSummary: String, val card: Card?)

    /** What the card says while the PC works: the request (or what was heard), the title, and the current step. */
    data class Card(val you: String, val title: String, val status: String)

    data class Alert(val id: Int, val title: String, val body: String)

    data class Feed(val alerts: List<Alert>, val approvals: List<JSONObject>, val latest: Long, val revoked: Boolean = false,
                    val commands: List<JSONObject> = emptyList(), val netGen: String = "") {
        companion object { val REVOKED = Feed(emptyList(), emptyList(), -1, revoked = true) }
    }

    companion object {
        /** The spoken reply from /text: the answer, the PC's own error, or a plain explanation. */
        fun replyText(status: Int, body: String): String {
            if (status == 200) return try { JSONObject(body).optString("reply") } catch (_: Exception) { "" }.ifBlank { "Done." }
            return try { JSONObject(body).optString("error") } catch (_: Exception) { "" }.ifBlank { "Your PC couldn't do that." }
        }

        fun progress(live: JSONObject): Progress {
            val pending = live.optJSONObject("pending")
            val id = pending?.optString("id").orEmpty()
            val summary = pending?.optString("summary").orEmpty().ifBlank { if (id.isNotBlank()) "Allow this action?" else "" }
            val heard = live.optString("heard")
            val request = live.optString("request")
            val steps = live.optJSONArray("steps")
            val step = if (steps != null && steps.length() > 0) steps.getJSONObject(steps.length() - 1) else null
            val doing = step?.optString("tool")?.takeIf { it.isNotBlank() }
                ?.let { "${it.replace('_', ' ')} — ${step.optString("event")}" }
            val card = when {
                live.optBoolean("busy") && request.isNotBlank() -> Card(request, "Working on: ${request.take(60)}", doing ?: "Thinking…")
                heard.isNotBlank() -> Card(heard, "${Branding.ASSISTANT} heard you", "Understanding…")
                else -> null  // still checking whether it was for the assistant at all
            }
            return Progress(id, summary, card)
        }

        fun feed(result: JSONObject, since: Long): Feed {
            val events = result.optJSONArray("events") ?: JSONArray()
            val alerts = (0 until events.length()).map { events.getJSONObject(it) }.map {
                Alert(it.optLong("id").toInt() + 1000, it.optString("title"), it.optString("body"))
            }
            val approvals = result.optJSONArray("approvals") ?: JSONArray()
            val commands = result.optJSONArray("commands") ?: JSONArray()  // for this phone only (Connect C6)
            return Feed(alerts, (0 until approvals.length()).map { approvals.getJSONObject(it) },
                result.optLong("latest", since), commands = (0 until commands.length()).map { commands.getJSONObject(it) },
                netGen = result.optString("net_gen"))
        }
    }
}
