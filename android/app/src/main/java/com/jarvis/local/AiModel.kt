package com.jarvis.local

import java.util.Collections
import org.json.JSONObject

internal sealed interface AiMessage {
    val text: String

    /** [attached]: the photos or video sent with it; [label]: what they were, for a chat opened again (the pictures aren't kept). */
    data class User(override val text: String, val attached: List<ChatAttachment> = emptyList(), val label: String = "") : AiMessage

    data class Iris(
        override val text: String,
        val brainLabel: String?,
        val seconds: Double?,
        val tools: List<String>,
        val task: String = "",  // the multi-step task this was started as: its card follows the message
    ) : AiMessage

    /** A small line between the messages: what the owner answered to an approval. */
    data class Note(override val text: String) : AiMessage
}

internal class AiState private constructor(
    val messages: List<AiMessage>,
    val sending: Boolean,
    val error: String?,
) {
    constructor() : this(emptyList(), false, null)

    companion object {
        /** A kept chat opened again: its messages ("you" / "jarvis", in order) become the conversation, ready for the next message. */
        fun resumed(lines: List<ChatLine>): AiState = AiState(
            Collections.unmodifiableList(lines.mapNotNull { (from, text, label, task) ->
                when {
                    text.isBlank() -> null
                    from == "you" -> AiMessage.User(text.trim(), label = label)
                    from == "jarvis" -> AiMessage.Iris(text.trim(), null, null, emptyList(), task)
                    else -> null  // a note is not part of the conversation
                }
            }.takeLast(50)),
            false, null,
        )
    }

    private val unanswered: AiMessage.User?
        get() = if (error != null) messages.lastOrNull { it !is AiMessage.Note } as? AiMessage.User else null

    val retryText: String? get() = unanswered?.text
    val retryAttached: List<ChatAttachment> get() = unanswered?.attached.orEmpty()

    fun retry(): AiState {
        if (retryText == null) return this
        return AiState(messages, true, null)
    }

    fun addUserMessage(text: String, attached: List<ChatAttachment> = emptyList()): AiState {
        val trimmed = text.trim()
        if (sending || trimmed.isEmpty()) return this
        // Only the newest message can be sent again, so only that one keeps its full pictures.
        val before = messages.map { if (it is AiMessage.User && it.attached.isNotEmpty()) it.copy(attached = it.attached.map(ChatAttachment::light)) else it }
        return AiState(before, false, null).append(AiMessage.User(trimmed, attached, ChatPictures.label(attached)), sending = true)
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
        return append(AiMessage.Iris(reply, label, seconds, Collections.unmodifiableList(names),
            (json.opt("task") as? String).orEmpty()), sending = false)
    }

    /** The tasks this conversation started, oldest first. */
    val tasks: List<String> get() = messages.mapNotNull { (it as? AiMessage.Iris)?.task?.takeIf(String::isNotEmpty) }

    /** "Try again" started [new] in place of [old]: the same card follows the new one. */
    fun retriedTask(old: String, new: String): AiState = AiState(Collections.unmodifiableList(messages.map {
        if (it is AiMessage.Iris && it.task == old) it.copy(task = new) else it }), sending, error)

    /** The answer the PC confirmed, kept in the conversation where it was asked. */
    fun answered(approval: HomeApproval, allow: Boolean): AiState {
        val line = AiMessage.Note((if (allow) "You approved: " else "You said no to: ") + approval.title)
        return AiState(Collections.unmodifiableList((messages + line).takeLast(50)), sending, error)
    }

    /** [reason]: the PC's own sentence, when it gave one. */
    fun applyError(status: Int? = null, reason: String? = null): AiState {
        val message = when (status) {
            409 -> "${Branding.ASSISTANT} is still working on another request. Wait a moment, then tap Retry."
            401 -> HomeState.Failed.NOT_ACCEPTED.label
            in 300..599 -> reason ?: "${Branding.ASSISTANT} couldn't answer that because of a problem on the PC. Tap Retry to ask again."
            else -> "${Branding.ASSISTANT} didn't answer. Check that your PC is on and connected, then tap Retry."
        }
        return AiState(messages, false, message)
    }

    private fun append(message: AiMessage, sending: Boolean): AiState =
        AiState(Collections.unmodifiableList((messages + message).takeLast(50)), sending, null)
}
