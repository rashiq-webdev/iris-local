package com.jarvis.local

import org.json.JSONException
import org.json.JSONObject

/**
 * One typed question to the PC, asked once. An answer can take minutes (a model being loaded, several tools), longer than a
 * connection should be held: after [POST_MS] the phone stops waiting on that connection, not on the answer. The PC finishes
 * anyway and keeps the exchange in the chat's history, so the answer is picked up there. "Didn't answer" is only said when the
 * PC is not working on it any more, or can't be reached.
 */
internal class ChatAsk(
    private val post: (text: String, chatId: String) -> Iris.Reply?,
    private val get: (path: String) -> Iris.Reply?,
    private val sleep: (ms: Long) -> Unit,
    private val slow: () -> Unit = {},
) {
    /** [json]: a reply as POST /api/v1/chat gives it, else [status] and [reason] say what went wrong. [count]: the kept messages now. */
    class Result(val json: JSONObject?, val status: Int?, val reason: String?, val count: Int)

    /** [known]: how many messages of this chat the phone has seen, so an older answer to the same words is never taken for this one. */
    fun run(text: String, chatId: String, known: Int, again: Boolean): Result {
        if (again) kept(text, chatId, known).answer?.let { return it }   // it was answered after the phone gave up: not asked twice
        val reply = post(text, chatId)
        if (reply != null) {
            val json = parse(reply.body)
            if (reply.status in 200..299 && json != null) return Result(json, reply.status, null, known + 2)
            return Result(null, reply.status, (json?.opt("error") as? String)?.trim()?.take(240)?.ifEmpty { null }, known)
        }
        slow()
        var silent = 0
        var idle = 0
        repeat((WAIT_MS / STEP_MS).toInt()) {
            val look = kept(text, chatId, known)
            look.answer?.let { return it }
            val busy = get(STATUS)?.takeIf { it.status in 200..299 }?.let { parse(it.body)?.opt("busy") as? Boolean }
            silent = if (busy == null && !look.reached) silent + 1 else 0
            idle = if (busy == false) idle + 1 else 0
            if (silent >= 3 || idle >= 4) return Result(null, null, null, known)  // not at once: "busy" starts a moment after the question and ends a moment before the answer is kept
            sleep(STEP_MS)
        }
        return Result(null, null, null, known)
    }

    private class Kept(val reached: Boolean, val answer: Result?)

    private fun kept(text: String, chatId: String, known: Int): Kept {
        val reply = get("/api/v1/chat/sessions/$chatId") ?: return Kept(false, null)
        val rows = (if (reply.status in 200..299) parse(reply.body)?.optJSONArray("messages") else null) ?: return Kept(true, null)
        for (i in rows.length() - 1 downTo maxOf(known + 1, 1)) {
            val said = rows.optJSONObject(i) ?: continue
            val asked = rows.optJSONObject(i - 1) ?: continue
            if (said.optString("from") != "jarvis" || asked.optString("from") != "you" || asked.optString("text").trim() != text) continue
            val json = JSONObject().put("reply", said.optString("text")).put("tools", said.optJSONArray("tools")).put("task", said.optString("task"))
                .put("seconds", said.opt("seconds")).put("brain", JSONObject().put("label", said.optString("brain")))
            return Kept(true, Result(json, 200, null, rows.length()))
        }
        return Kept(true, null)
    }

    private fun parse(body: String): JSONObject? = try { JSONObject(body) } catch (_: JSONException) { null }

    companion object {
        const val POST_MS = 45_000
        const val STEP_MS = 3_000L
        const val WAIT_MS = 10 * 60_000L
        const val STATUS = "/api/v1/status"

        fun newId(): String = java.util.UUID.randomUUID().toString().replace("-", "").take(16)
    }
}
