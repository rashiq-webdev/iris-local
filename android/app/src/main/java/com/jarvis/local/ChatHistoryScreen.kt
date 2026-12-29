package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import org.json.JSONObject

private data class ChatRow(val id: String, val title: String, val updated: String, val count: Int)
/** One kept message; [attached]: what was sent with it ("a photo"), the pictures themselves aren't kept. */
internal data class ChatLine(val from: String, val text: String, val attached: String = "", val task: String = "")

private sealed interface HistoryState {
    data object Loading : HistoryState
    data class Failed(val reason: String) : HistoryState
    data class List(val rows: kotlin.collections.List<ChatRow>) : HistoryState
    data class Chat(val id: String, val title: String, val lines: kotlin.collections.List<ChatLine>, val count: Int) : HistoryState
}

/**
 * Chat history: the chats this phone started, kept on the PC ([load] = GET on the PC: the list at /api/v1/chat/sessions, one chat
 * at /api/v1/chat/sessions/{id}). A tap on a chat opens it as the conversation ([onContinue]); when the PC can't do that right now,
 * the chat is shown to read, with a button to try again. The PC answers {"enabled": false} when history is switched off there. Text is shown
 * as plain text: a chat can contain anything the assistant or a web page said.
 */
@Composable
internal fun ChatHistoryScreen(
    onBack: () -> Unit,
    load: (path: String, done: (JSONObject?) -> Unit) -> Unit,
    onContinue: (id: String, title: String, lines: kotlin.collections.List<ChatLine>, count: Int, failed: () -> Unit) -> Unit =
        { _, _, _, _, failed -> failed() },
    modifier: Modifier = Modifier,
) {
    var state by remember { mutableStateOf<HistoryState>(HistoryState.Loading) }
    var attempt by remember { mutableStateOf(0) }
    fun openList() {
        state = HistoryState.Loading
        load("/api/v1/chat/sessions") { json ->
            state = when {
                json == null -> HistoryState.Failed("Can't reach your PC right now, so the history can't load. Try again when it is online.")
                json.opt("enabled") == false -> HistoryState.Failed("Chat history is switched off on your PC, so nothing is kept.")
                else -> {
                    val arr = json.optJSONArray("sessions")
                    val rows = (0 until (arr?.length() ?: 0)).mapNotNull { arr?.optJSONObject(it) }.map {
                        ChatRow(it.optString("id"), it.optString("title").ifBlank { "Chat" }, it.optString("updated"), it.optInt("count"))
                    }.filter { it.id.isNotEmpty() }.sortedByDescending { it.updated }
                    HistoryState.List(rows)
                }
            }
        }
    }
    fun carryOn(chat: HistoryState.Chat) {
        state = HistoryState.Loading
        onContinue(chat.id, chat.title, chat.lines, chat.count) { state = chat }
    }
    fun openChat(row: ChatRow) {
        state = HistoryState.Loading
        load("/api/v1/chat/sessions/" + row.id) { json ->
            if (json == null) state = HistoryState.Failed("That chat couldn't be loaded.") else {
                val arr = json.optJSONArray("messages")
                val lines = (0 until (arr?.length() ?: 0)).mapNotNull { arr?.optJSONObject(it) }
                    .filter { it.optString("text").isNotBlank() }
                    .map { ChatLine(it.optString("from"), it.optString("text"), it.optString("attached"), it.optString("task")) }
                val chat = HistoryState.Chat(row.id, row.title, lines, arr?.length() ?: 0)
                if (lines.isEmpty()) state = chat else carryOn(chat)
            }
        }
    }
    LaunchedEffect(attempt) { openList() }
    val inChat = state is HistoryState.Chat
    androidx.activity.compose.BackHandler(enabled = inChat) { attempt++ }  // Back from one chat returns to the list
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = { if (inChat) attempt++ else onBack() })
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(if (state is HistoryState.Chat) (state as HistoryState.Chat).title else "Chat history",
                style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
            when (val s = state) {
                HistoryState.Loading -> Text("Loading…", style = JType.BodyMd, color = JColors.TextMuted)
                is HistoryState.Failed -> {
                    Text(s.reason, style = JType.BodyMd, color = JColors.TextMuted)
                    SecondaryButton("Try again", { attempt++ })
                }
                is HistoryState.List -> {
                    Text("Chats you had with Iris from this phone, kept on your PC. Tap one to open it and carry on.", style = JType.BodySm, color = JColors.TextMuted)
                    if (s.rows.isEmpty()) Text("No chats yet. They appear here after you ask Iris something.", style = JType.BodyMd, color = JColors.TextMuted)
                    s.rows.forEach { row ->
                        JCard(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { openChat(row) }) {
                            Text(row.title, style = JType.BodyMd, color = JColors.Text, maxLines = 2)
                            Text(listOfNotNull(stamp(row.updated), "${row.count} message${if (row.count == 1) "" else "s"}").joinToString(" · "),
                                style = JType.BodySm, color = JColors.TextMuted)
                        }
                    }
                }
                is HistoryState.Chat -> {
                    PrimaryButton("Continue this chat", { carryOn(s) }, enabled = s.lines.isNotEmpty())
                    if (s.lines.isEmpty()) Text("This chat has no messages.", style = JType.BodyMd, color = JColors.TextMuted)
                    s.lines.forEach { line ->
                        val who = when (line.from) { "you" -> "You"; "jarvis" -> Branding.ASSISTANT; else -> "Note" }
                        JCard(Modifier.fillMaxWidth()) {
                            Text(who, style = JType.BodySm, color = JColors.TextMuted)
                            if (line.attached.isNotBlank()) Text("With ${line.attached}", style = JType.BodySm, color = JColors.TextMuted)
                            Text(line.text, style = JType.BodyMd, color = JColors.Text)
                        }
                    }
                }
            }
        }
    }
}

/** "2026-12-11T09:14:00" -> "11 Dec 09:14"; anything unexpected is left out rather than shown raw. */
private fun stamp(iso: String): String? = try {
    val t = java.time.LocalDateTime.parse(iso.take(19))
    t.format(java.time.format.DateTimeFormatter.ofPattern("d MMM HH:mm", java.util.Locale.getDefault()))
} catch (_: Exception) { null }
