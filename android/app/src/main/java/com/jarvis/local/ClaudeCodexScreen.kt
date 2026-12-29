package com.jarvis.local

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import org.json.JSONObject

/**
 * Claude Code and Codex on the PC, from the phone: waiting permission prompts, the sessions (message each), and a new
 * Claude task. Every send, start and answer is confirmed first, showing the exact text. Message text is never logged.
 */
@Composable
internal fun ClaudeCodexScreen(
    sessions: List<ActivityState.Session>,
    prompts: List<AgentPrompt>,
    statusLoad: ShellLoadState,
    onBack: () -> Unit,
    onRetry: () -> Unit,
    sender: SessionSender?,
    onStart: (String, (SendOutcome) -> Unit) -> Unit,
    onAnswer: (JSONObject, (SendOutcome) -> Unit) -> Unit,
    modifier: Modifier = Modifier,
) {
    BackHandler { onBack() }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        LazyColumn(
            Modifier.weight(1f),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item {
                Column {
                    Text("Claude & Codex", style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                    Text("The coding agents running on your PC. Nothing is sent or answered until you confirm it.",
                        style = JType.BodyMd, color = JColors.TextMuted)
                }
            }
            if (statusLoad == ShellLoadState.Failed) item {
                JCard(Modifier.fillMaxWidth()) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("Couldn't reach the PC, so this list may be out of date.", style = JType.BodyMd, color = JColors.Amber)
                        SecondaryButton("Try again", onClick = onRetry, modifier = Modifier.fillMaxWidth())
                    }
                }
            }
            items(prompts, key = { "prompt:${it.id}" }) { PromptCard(it, onAnswer) }
            item { SectionLabel("Start a new Claude task") }
            item { StartTaskCard(onStart) }
            item { SectionLabel("Sessions") }
            if (sessions.isEmpty()) item {
                JCard(Modifier.fillMaxWidth()) {
                    Text(if (statusLoad == ShellLoadState.Ready) "No Claude or Codex sessions are open on the PC."
                    else "Loading sessions…", style = JType.BodyMd, color = JColors.TextMuted)
                }
            }
            items(sessions, key = { "${it.kind}:${it.id ?: it.name}" }) { SessionCard(it, sender) }
        }
    }
}

/** One waiting prompt with all its choices: here and on Home. */
@Composable
internal fun PromptCard(prompt: AgentPrompt, onAnswer: (JSONObject, (SendOutcome) -> Unit) -> Unit) {
    var note by rememberSaveable(prompt.id) { mutableStateOf("") }
    var picks by remember(prompt.id) { mutableStateOf<Map<String, List<String>>>(emptyMap()) }
    var sending by remember(prompt.id) { mutableStateOf(false) }
    var result by remember(prompt.id) { mutableStateOf<String?>(null) }
    // What the owner is about to answer, shown in full in the confirm dialog: the body to send and its plain words.
    var pending by remember(prompt.id) { mutableStateOf<Pair<JSONObject, String>?>(null) }
    val isQuestion = prompt.kind == "question"

    JCard(Modifier.fillMaxWidth(), border = JColors.Amber) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("${prompt.agent} is waiting for you", style = JType.BodyLg, color = JColors.Text,
                        modifier = Modifier.semantics { heading() })
                    listOf(prompt.project, prompt.tool).filter { it.isNotBlank() }.joinToString(" · ").takeIf { it.isNotEmpty() }?.let {
                        Text(it, style = JType.BodySm, color = JColors.TextFaint)
                    }
                }
                StatusChip("Needs you", Tone.Warn)
            }
            FullText(prompt.action)
            if (prompt.kind == "plan" && prompt.plan.isNotBlank()) FullText(prompt.plan)
            if (isQuestion) {
                for (question in prompt.questions) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(question.question, style = JType.BodyMd, color = JColors.Text)
                        for (choice in question.options) {
                            val on = choice.label in picks[question.question].orEmpty()
                            Row(
                                Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp))
                                    .background(if (on) JColors.CyanTint else JColors.CardHigh)
                                    .toggleable(value = on, enabled = !sending, role = if (question.multiSelect) Role.Checkbox else Role.RadioButton) {
                                        picks = ClaudeCodexModel.toggled(picks, question, choice.label)
                                    }.padding(12.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text((if (on) "✓ " else "") + choice.label, style = JType.BodyMd, color = if (on) JColors.CyanSoft else JColors.Text)
                                    if (choice.description.isNotBlank()) Text(choice.description, style = JType.BodySm, color = JColors.TextMuted)
                                }
                            }
                        }
                    }
                }
                PrimaryButton("Send answers", modifier = Modifier.fillMaxWidth(),
                    enabled = !sending && ClaudeCodexModel.answersComplete(prompt, picks),
                    onClick = {
                        val words = prompt.questions.joinToString("\n") { "${it.question}: ${picks[it.question].orEmpty().joinToString(", ")}" }
                        pending = ClaudeCodexModel.answersBody(prompt, picks) to words
                    })
            } else {
                Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(JColors.CardHigh)
                        .border(1.dp, JColors.LineStrong, RoundedCornerShape(8.dp)).padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    BasicTextField(
                        value = note,
                        onValueChange = { if (it.length <= 1000) note = it },
                        modifier = Modifier.weight(1f).semantics { contentDescription = "Optional note sent with your choice" },
                        textStyle = JType.BodyMd.copy(color = JColors.Text),
                        cursorBrush = SolidColor(JColors.Cyan),
                        maxLines = 3,
                        enabled = !sending,
                        decorationBox = { inner ->
                            Box(Modifier.fillMaxWidth().padding(vertical = 12.dp), contentAlignment = Alignment.CenterStart) {
                                if (note.isEmpty()) Text("Optional note (sent with your choice)", style = JType.BodyMd, color = JColors.TextFaint)
                                inner()
                            }
                        },
                    )
                }
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (option in prompt.options) {
                        val body = { pending = ClaudeCodexModel.decisionBody(prompt.id, option.id, note) to option.label }
                        if (option.id == "allow") PrimaryButton(option.label, onClick = body, modifier = Modifier.fillMaxWidth(), enabled = !sending)
                        else SecondaryButton(option.label, onClick = body, modifier = Modifier.fillMaxWidth(), enabled = !sending)
                    }
                }
            }
            result?.let { Text(it, style = JType.BodySm, color = JColors.TextMuted) }
        }
    }
    pending?.let { (body, words) ->
        AlertDialog(
            onDismissRequest = { pending = null },
            containerColor = JColors.CardHigh,
            titleContentColor = JColors.Text,
            textContentColor = JColors.TextMuted,
            title = { Text(if (isQuestion) "Answer ${prompt.agent}?" else "Tell ${prompt.agent}: $words?") },
            text = {
                Column(Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (prompt.action.isNotBlank()) Text(prompt.action)
                    if (isQuestion) Text(words)
                    body.optString("message").takeIf { it.isNotBlank() }?.let { Text("Note: $it") }
                }
            },
            dismissButton = { TextButton(onClick = { pending = null }) { Text("Cancel", color = JColors.TextMuted) } },
            confirmButton = {
                TextButton(onClick = {
                    pending = null; sending = true; result = null
                    onAnswer(body) { outcome ->
                        sending = false
                        result = outcome.message.ifBlank { if (outcome.ok) "Sent to the PC." else "Couldn't send it." }
                    }
                }) { Text(if (isQuestion) "Send" else "Confirm", color = JColors.Cyan) }
            },
        )
    }
}

/** Text from the PC shown whole: it scrolls rather than being cut off, because the owner decides on it. */
@Composable
private fun FullText(text: String) {
    if (text.isBlank()) return
    Box(
        Modifier.fillMaxWidth().heightIn(max = 220.dp).clip(RoundedCornerShape(8.dp)).background(JColors.Well)
            .verticalScroll(rememberScrollState()).padding(10.dp),
    ) { Text(text, style = JType.BodySm, color = JColors.Text) }
}

@Composable
private fun StartTaskCard(onStart: (String, (SendOutcome) -> Unit) -> Unit) {
    var draft by rememberSaveable { mutableStateOf("") }
    var confirming by remember { mutableStateOf(false) }
    var sending by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<SendOutcome?>(null) }
    val problem = ClaudeCodexModel.startProblem(draft)
    JCard(Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(JColors.CardHigh)
                    .border(1.dp, JColors.LineStrong, RoundedCornerShape(8.dp)).padding(horizontal = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                BasicTextField(
                    value = draft,
                    onValueChange = { if (it.length <= ClaudeCodexModel.START_LIMIT) { draft = it; result = null } },
                    modifier = Modifier.weight(1f).semantics { contentDescription = "New Claude Code task" },
                    textStyle = JType.BodyMd.copy(color = JColors.Text),
                    cursorBrush = SolidColor(JColors.Cyan),
                    minLines = 3,
                    maxLines = 8,
                    enabled = !sending,
                    decorationBox = { inner ->
                        Box(Modifier.fillMaxWidth().padding(vertical = 14.dp), contentAlignment = Alignment.CenterStart) {
                            if (draft.isEmpty()) Text("Describe what Claude Code should do on the PC…", style = JType.BodyMd, color = JColors.TextFaint)
                            inner()
                        }
                    },
                )
            }
            Text("${draft.length} / ${ClaudeCodexModel.START_LIMIT}", style = JType.BodySm, color = JColors.TextFaint)
            PrimaryButton(if (sending) "Starting…" else "Start task", onClick = { confirming = true },
                modifier = Modifier.fillMaxWidth(), enabled = problem == null && !sending)
            result?.let {
                Text(it.message, style = JType.BodySm, color = if (it.ok) JColors.Green else JColors.Red)
            }
        }
    }
    if (confirming) {
        AlertDialog(
            onDismissRequest = { confirming = false },
            containerColor = JColors.CardHigh,
            titleContentColor = JColors.Text,
            textContentColor = JColors.TextMuted,
            title = { Text("Start a Claude Code task on the PC?") },
            text = {
                Column(Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState())) { Text(draft.trim()) }
            },
            dismissButton = { TextButton(onClick = { confirming = false }) { Text("Cancel", color = JColors.TextMuted) } },
            confirmButton = {
                TextButton(onClick = {
                    confirming = false; sending = true; result = null
                    onStart(draft.trim()) { outcome ->
                        sending = false
                        result = outcome
                        if (outcome.ok) draft = ""
                    }
                }) { Text("Start", color = JColors.Cyan) }
            },
        )
    }
}
