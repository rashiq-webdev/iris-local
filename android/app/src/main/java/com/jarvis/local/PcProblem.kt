package com.jarvis.local

import org.json.JSONException
import org.json.JSONObject

/** Plain words for "the PC answered, but not with a yes". The owner never sees a bare number: it told them nothing to do. */
internal object PcProblem {
    fun of(status: Int): String = when (status) {
        401 -> "The PC didn't accept this phone. Pair it again."
        403 -> "This phone isn't allowed to do that. Allow it on the PC, in Devices."
        404, 405, 501 -> "Your PC can't do that yet. Update ${Branding.ASSISTANT} on the PC."
        408, 504 -> "The PC took too long. Try again."
        409 -> "The PC is busy with something else. Try again in a moment."
        413 -> "That is too big to send to the PC."
        423 -> "The PC is locked."
        429 -> "Too many tries. Wait a minute, then try again."
        in 500..599 -> "Something went wrong on the PC. Try again."
        else -> "The PC couldn't do it. Try again."
    }

    /** The PC's own reason when it gave one, else [of]. A body that isn't JSON (a server error page) is never shown. */
    fun reason(body: String?, status: Int, max: Int = 160): String {
        val own = try { JSONObject(body.orEmpty().ifBlank { "{}" }).opt("error") as? String } catch (_: JSONException) { null }
        return own?.takeIf { it.isNotBlank() }?.take(max) ?: of(status)
    }
}

/** The same for Google's Gemini, which answers with its own numbers. */
internal fun geminiProblem(status: Int): String = when (status) {
    400, 401, 403 -> "Gemini didn't accept the request. Check your Google key."
    404 -> "Gemini doesn't offer this model any more."
    429 -> "The free Gemini limit is used up for now. Try again later."
    in 500..599 -> "Gemini is busy. Try again in a moment."
    else -> "Gemini couldn't answer. Try again."
}

/** Gemini couldn't be used; the message is a whole sentence for the owner. */
internal class GeminiProblem(message: String) : RuntimeException(message)
