package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Warning
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.material.icons.automirrored.outlined.Send
import androidx.compose.foundation.border
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.text
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.util.Locale

private enum class TaskFilter(val label: String) {
    All("All"), Waiting("Waiting"), Running("Running"), Done("Done"), Failed("Failed"),
}

private fun ActivityState.Task.filterGroup(): TaskFilter? {
    if (waitingForApproval) return TaskFilter.Waiting
    return when (state.lowercase(Locale.ROOT)) {
        "waiting", "queued", "pending", "scheduled", "retry scheduled" -> TaskFilter.Waiting
        "running", "in progress", "executing" -> TaskFilter.Running
        "done", "completed", "succeeded", "success", "finished" -> TaskFilter.Done
        "failed", "error", "timed out" -> TaskFilter.Failed
        else -> null
    }
}

@Composable
internal fun ActivityScreen(
    state: ActivityState,
    tasksLoad: ShellLoadState,
    statusLoad: ShellLoadState,
    onRetryTasks: () -> Unit,
    onRetryStatus: () -> Unit,
    modifier: Modifier = Modifier,
    sender: SessionSender? = null,
) {
    var selected by rememberSaveable { mutableStateOf(TaskFilter.All) }
    val groups = state.tasks.groupBy { it.filterGroup() }
    val visible = if (selected == TaskFilter.All) state.tasks else groups[selected].orEmpty()
    val (approvals, otherTasks) = visible.partition { it.waitingForApproval }

    LazyColumn(
        modifier = modifier.fillMaxSize().background(JColors.Ground),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            ScreenHeader(title = "Activity", modifier = Modifier.semantics { heading() })
        }
        // The Claude Code sessions on the PC, the working one first (owner, 2026-12-02).
        if (statusLoad == ShellLoadState.Ready || state.sessions.isNotEmpty()) {
            item { ActivityHeading("Claude & Codex sessions") }
            if (state.sessions.isEmpty()) item { EmptyCard("No Claude or Codex sessions") }
            items(state.sessions, key = { "${it.kind}:${it.id ?: it.name}" }) { SessionCard(it, sender) }
        }
        item { ActivityHeading("Tasks") }
        item {
            TaskFilters(
                selected = selected,
                count = { filter ->
                    val tasks = if (filter == TaskFilter.All) state.tasks else groups[filter].orEmpty()
                    tasks.sumOf { it.count }
                },
                onSelect = { selected = it },
            )
        }
        shellLoadItem(
            state = tasksLoad,
            empty = visible.isEmpty(),
            loadingText = "Loading tasks…",
            emptyText = if (state.tasks.isEmpty()) "No tasks" else "No tasks match this filter",
            errorText = "Could not load tasks",
            onRetry = onRetryTasks,
        )
        items(approvals) { ApprovalCard(it) }
        items(otherTasks) { TaskCard(it) }

        item { ActivityHeading("Recent steps") }
        shellLoadItem(
            state = statusLoad,
            empty = state.steps.isEmpty(),
            loadingText = "Loading recent activity…",
            emptyText = "No recent steps",
            errorText = "Could not load recent activity",
            onRetry = onRetryStatus,
        )
        items(state.steps) { ActivityEntry(it, Icons.Outlined.History) }

        if (statusLoad == ShellLoadState.Ready || state.notifications.isNotEmpty()) {
            item { ActivityHeading("Notifications") }
            if (state.notifications.isEmpty()) {
                item { EmptyCard("No notifications") }
            }
            items(state.notifications) { ActivityEntry(it, Icons.Outlined.Notifications) }
        }
    }
}

@Composable
private fun TaskFilters(
    selected: TaskFilter,
    count: (TaskFilter) -> Int,
    onSelect: (TaskFilter) -> Unit,
) {
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).selectableGroup(),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        for (filter in TaskFilter.values()) {
            val active = selected == filter
            val foreground = if (active) JColors.OnCyan else JColors.TextMuted
            Box(
                Modifier
                    .heightIn(min = 48.dp)
                    .clip(CircleShape)
                    .selectable(
                        selected = active,
                        role = Role.RadioButton,
                        onClick = { onSelect(filter) },
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Row(
                    Modifier
                        .background(if (active) JColors.Cyan else JColors.Card, CircleShape)
                        .padding(horizontal = 12.dp, vertical = 7.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(filter.label, style = JType.Label, color = foreground)
                    Text(
                        count(filter).toString(),
                        Modifier
                            .background(if (active) JColors.OnCyan else JColors.CardHighest, CircleShape)
                            .padding(horizontal = 6.dp),
                        style = JType.Section,
                        color = if (active) JColors.CyanSoft else JColors.TextMuted,
                    )
                }
            }
        }
    }
}

@Composable
private fun ApprovalCard(task: ActivityState.Task) {
    JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(0.dp)) {
        Column(
            Modifier
                .fillMaxWidth()
                .drawBehind {
                    drawRect(JColors.Amber, size = Size(4.dp.toPx(), size.height))
                }
                .padding(start = 20.dp, end = 16.dp, top = 16.dp, bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            StatusChip(
                text = "Action required",
                tone = Tone.Warn,
                modifier = Modifier.semantics { stateDescription = task.state },
            )
            TaskTitle(task, prominent = true)
            TaskDetails(task)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TaskCard(task: ActivityState.Task) {
    val group = task.filterGroup()
    val (icon, tone) = when (group) {
        TaskFilter.Waiting -> Icons.Outlined.Schedule to Tone.Warn
        TaskFilter.Running -> Icons.Outlined.PlayArrow to Tone.Info
        TaskFilter.Done -> Icons.Outlined.Check to Tone.Ok
        TaskFilter.Failed -> Icons.Outlined.Warning to Tone.Danger
        else -> Icons.Outlined.History to Tone.Neutral
    }
    JCard(modifier = Modifier.fillMaxWidth()) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            ActivityIcon(
                icon,
                tint = when (tone) {
                    Tone.Danger -> JColors.Red
                    Tone.Info -> JColors.Cyan
                    else -> JColors.TextMuted
                },
            )
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                FlowRow(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    TaskTitle(task, modifier = Modifier.padding(end = 8.dp))
                    StatusChip(task.state, tone)
                }
                TaskDetails(task)
            }
        }
    }
}

@Composable
private fun TaskTitle(
    task: ActivityState.Task,
    modifier: Modifier = Modifier,
    prominent: Boolean = false,
) {
    Row(
        modifier,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            task.title,
            Modifier.weight(1f, fill = false),
            style = if (prominent) JType.HeadlineMd else JType.BodyLg.copy(fontWeight = FontWeight.Medium),
            color = JColors.Text,
        )
        if (task.count > 1) {
            Text(
                "×${task.count}",
                Modifier.background(JColors.CardHighest, RoundedCornerShape(4.dp))
                    .padding(horizontal = 6.dp, vertical = 1.dp),
                style = JType.Section,
                color = JColors.TextMuted,
            )
        }
    }
}

@Composable
private fun TaskDetails(task: ActivityState.Task) {
    val attempts = task.maxAttempts?.let { "Attempts ${task.attempts}/$it" }
        ?: "Attempts ${task.attempts}"
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(
            listOfNotNull(attempts, task.updated).joinToString(" · "),
            style = JType.BodySm,
            color = JColors.TextMuted,
        )
        task.summary?.let { Text(it, style = JType.BodySm, color = JColors.TextMuted) }
    }
}

@Composable
private fun ActivityEntry(entry: ActivityState.Entry, icon: ImageVector) {
    JCard(modifier = Modifier.fillMaxWidth()) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            ActivityIcon(icon)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(entry.label, style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text)
                entry.time?.let { Text(it, style = JType.BodySm, color = JColors.TextFaint) }
                entry.detail?.let { Text(it, style = JType.BodySm, color = JColors.TextMuted) }
            }
        }
    }
}

@Composable
private fun ActivityIcon(icon: ImageVector, tint: Color = JColors.TextMuted) {
    Box(
        Modifier.size(32.dp).background(JColors.CardHighest, RoundedCornerShape(8.dp)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp), tint = tint)
    }
}

/** What the PC said about a message to a session: sent, needs a delivery choice (idle Claude session), or failed. */
internal data class SendOutcome(val ok: Boolean, val needsChoice: Boolean = false, val message: String = "")

/** Sends the owner's message to a session; `idle` is "", "wait" or "copy" (Claude only). */
internal fun interface SessionSender {
    fun send(session: ActivityState.Session, text: String, idle: String, done: (SendOutcome) -> Unit)
}

@Composable
internal fun SessionCard(session: ActivityState.Session, sender: SessionSender?) {
    val (chip, tone) = when {
        session.needsYou -> "Needs you" to Tone.Warn
        session.working -> "Working" to Tone.Info
        session.state == "quiet" -> "Quiet" to Tone.Neutral
        else -> "Idle" to Tone.Neutral
    }
    var open by rememberSaveable(session.id) { mutableStateOf(false) }
    var draft by rememberSaveable(session.id) { mutableStateOf("") }
    var confirming by remember { mutableStateOf(false) }
    var sending by remember { mutableStateOf(false) }
    var choice by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<String?>(null) }
    val limit = if (session.kind == "codex") 4000 else 2000
    fun send(idle: String) {
        val text = draft.trim()
        if (text.isEmpty() || sender == null) return
        sending = true
        sender.send(session, text, idle) { outcome ->
            sending = false
            choice = outcome.needsChoice
            result = when {
                outcome.needsChoice -> "This session is idle. Deliver the message when it next replies, or continue now as a copy?"
                outcome.ok -> outcome.message.ifBlank { "Sent." }
                else -> outcome.message.ifBlank { "Couldn't send it." }
            }
            if (outcome.ok) draft = ""
        }
    }
    JCard(modifier = Modifier.fillMaxWidth(),
        border = if (session.needsYou) JColors.Amber else if (session.working) JColors.LineStrong else JColors.Line) {
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.Top) {
                ActivityIcon(Icons.Outlined.Terminal, tint = if (session.working) JColors.Cyan else JColors.TextMuted)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(session.name, style = JType.BodyLg.copy(fontWeight = FontWeight.Medium),
                        color = JColors.Text, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    session.doing?.let {
                        Text(it, style = JType.BodySm, color = JColors.TextMuted, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                    listOfNotNull(session.project, session.updated).joinToString(" · ").takeIf { it.isNotEmpty() }?.let {
                        Text(it, style = JType.BodySm, color = JColors.TextFaint)
                    }
                }
                StatusChip(chip, tone)
            }
            if (sender != null && session.id != null) {
                if (!open) {
                    SecondaryButton("Message", onClick = { open = true; result = null }, modifier = Modifier.fillMaxWidth(),
                        icon = { Icon(Icons.AutoMirrored.Outlined.Send, contentDescription = null, modifier = Modifier.size(18.dp)) })
                } else {
                    Row(
                        Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(JColors.CardHigh)
                            .border(1.dp, JColors.LineStrong, RoundedCornerShape(8.dp)).padding(horizontal = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        BasicTextField(
                            value = draft,
                            onValueChange = { if (it.length <= limit) { draft = it; choice = false } },
                            modifier = Modifier.weight(1f).semantics { contentDescription = "Message to ${session.name}" },
                            textStyle = JType.BodyMd.copy(color = JColors.Text),
                            cursorBrush = SolidColor(JColors.Cyan),
                            maxLines = 5,
                            enabled = !sending,
                            decorationBox = { inner ->
                                Box(Modifier.fillMaxWidth().padding(vertical = 14.dp), contentAlignment = Alignment.CenterStart) {
                                    if (draft.isEmpty()) Text(
                                        if (session.kind == "codex") "Message Codex…" else "Message Claude…",
                                        style = JType.BodyMd, color = JColors.TextFaint)
                                    inner()
                                }
                            },
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        SecondaryButton("Close", onClick = { open = false; choice = false; result = null }, modifier = Modifier.weight(1f))
                        PrimaryButton(if (sending) "Sending…" else "Send", onClick = { confirming = true },
                            modifier = Modifier.weight(1f), enabled = draft.isNotBlank() && !sending)
                    }
                    result?.let { Text(it, style = JType.BodySm, color = if (choice) JColors.Amber else JColors.TextMuted) }
                    if (choice) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            SecondaryButton("At next reply", onClick = { send("wait") }, modifier = Modifier.weight(1f), enabled = !sending)
                            PrimaryButton("Copy now", onClick = { send("copy") }, modifier = Modifier.weight(1f), enabled = !sending)
                        }
                    }
                }
            }
        }
    }
    if (confirming) {
        // The tap after seeing the exact text is the approval (as on the HUD and the desktop app).
        AlertDialog(
            onDismissRequest = { confirming = false },
            containerColor = JColors.CardHigh,
            titleContentColor = JColors.Text,
            textContentColor = JColors.TextMuted,
            title = { Text("Send to ${session.name}?") },
            text = { Text(draft.trim(), maxLines = 12, overflow = TextOverflow.Ellipsis) },
            dismissButton = { TextButton(onClick = { confirming = false }) { Text("Cancel", color = JColors.TextMuted) } },
            confirmButton = { TextButton(onClick = { confirming = false; send("") }) { Text("Send", color = JColors.Cyan) } },
        )
    }
}

@Composable
private fun ActivityHeading(label: String) {
    SectionLabel(label, modifier = Modifier.clearAndSetSemantics {
        heading()
        text = AnnotatedString(label)
    })
}

@Composable
private fun EmptyCard(message: String) {
    JCard(modifier = Modifier.fillMaxWidth()) {
        Text(message, style = JType.BodyMd, color = JColors.TextMuted)
    }
}

/** After 8 s of loading, say why it may be slow and offer Try again (an unreachable PC otherwise looks like an endless spinner). */
@Composable
private fun SlowLoadHint(onRetry: () -> Unit) {
    var slow by remember { mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(Unit) { kotlinx.coroutines.delay(8_000); slow = true }
    if (slow) {
        Column(Modifier.fillMaxWidth().padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Taking longer than usual. Your PC may be off or out of reach.", style = JType.BodyMd, color = JColors.Text)
            SecondaryButton(text = "Try again", onClick = onRetry)
        }
    }
}

internal fun LazyListScope.shellLoadItem(
    state: ShellLoadState,
    empty: Boolean,
    loadingText: String,
    emptyText: String,
    errorText: String,
    onRetry: () -> Unit,
) {
    when (state) {
        ShellLoadState.Loading -> item {
            JCard(modifier = Modifier.fillMaxWidth()) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(20.dp),
                        color = JColors.Cyan,
                        strokeWidth = 2.dp,
                    )
                    Text(loadingText, style = JType.BodyMd, color = JColors.TextMuted)
                }
                SlowLoadHint(onRetry)
            }
        }
        ShellLoadState.Failed -> item {
            JCard(modifier = Modifier.fillMaxWidth()) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(errorText, Modifier.weight(1f), style = JType.BodyMd, color = JColors.Red)
                    SecondaryButton(text = "Retry", onClick = onRetry)
                }
            }
        }
        ShellLoadState.Ready -> if (empty) {
            item { EmptyCard(emptyText) }
        }
    }
}
