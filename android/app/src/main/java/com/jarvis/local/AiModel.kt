package com.jarvis.local

import java.util.Collections
import org.json.JSONObject

internal sealed interface AiMessage {
    val text: String

    data class User(override val text: String) : AiMessage

    data class Jarvis(
        override val text: String,
        val brainLabel: String?,
        val seconds: Double?,
        val tools: List<String>,
    ) : AiMessage
}

internal class AiState private constructor(
    val messages: List<AiMessage>,
    val sending: Boolean,
    val error: String?,
) {
    constructor() : this(emptyList(), false, null)

    companion object {
        /** A kept chat opened again: its messages ("you" / "jarvis", in order) become the conversation, ready for the next message. */
        fun resumed(lines: List<Pair<String, String>>): AiState = AiState(
            Collections.unmodifiableList(lines.mapNotNull { (from, text) ->
                when {
                    text.isBlank() -> null
                    from == "you" -> AiMessage.User(text.trim())
                    from == "jarvis" -> AiMessage.Jarvis(text.trim(), null, null, emptyList())
                    else -> null  // a note is not part of the conversation
                }
            }.takeLast(50)),
            false, null,
        )
    }

    val retryText: String?
        get() = if (error != null) (messages.lastOrNull() as? AiMessage.User)?.text else null

    fun retry(): AiState {
        if (retryText == null) return this
        return AiState(messages, true, null)
    }

    fun addUserMessage(text: String): AiState {
        val trimmed = text.trim()
        if (sending || trimmed.isEmpty()) return this
        return append(AiMessage.User(trimmed), sending = true)
    }

    /**
     * Apply a successful reply from POST /api/v1/chat with body
     * `{"text": "<trimmed user message>", "lang": "en"}`.
     * For an HTTP or transport failure, call [applyError] instead.
     */
    fun applyReply(json: JSONObject): AiState {
        val reply = (json.opt("reply") as? String)?.takeIf { it.isNotBlank() }
            ?: return applyError()
        val brain = json.optJSONObject("brain")
        val model = (brain?.opt("model") as? String)?.trim()?.takeIf { it.isNotEmpty() }
        val label = model ?: (brain?.opt("label") as? String)?.trim()?.takeIf { it.isNotEmpty() }
        val seconds = (json.opt("seconds") as? Number)?.toDouble()
            ?.takeIf { it.isFinite() && it >= 0.0 }
        val tools = json.optJSONArray("tools")
        val names = List(tools?.length() ?: 0) { index -> tools?.opt(index) }
            .filterIsInstance<String>().map(String::trim).filter(String::isNotEmpty).distinct()
        return append(AiMessage.Jarvis(reply, label, seconds, Collections.unmodifiableList(names)), sending = false)
    }

    fun applyError(status: Int? = null): AiState {
        val message = when (status) {
            409 -> "${Branding.ASSISTANT} is still working on another request. Wait a moment, then tap Retry."
            401 -> HomeState.Failed.NOT_ACCEPTED.label
            else -> "${Branding.ASSISTANT} didn't answer. Check that your PC is on and connected, then tap Retry."
        }
        return AiState(messages, false, message)
    }

    private fun append(message: AiMessage, sending: Boolean): AiState =
        AiState(Collections.unmodifiableList((messages + message).takeLast(50)), sending, null)
}
