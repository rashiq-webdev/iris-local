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
            item { ActivityHeading("Claude sessions") }
            if (state.sessions.isEmpty()) item { EmptyCard("No Claude sessions") }
            items(state.sessions) { SessionCard(it) }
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

@Composable
private fun SessionCard(session: ActivityState.Session) {
    val (chip, tone) = when {
        session.needsYou -> "Needs you" to Tone.Warn
        session.working -> "Working" to Tone.Info
        session.state == "quiet" -> "Quiet" to Tone.Neutral
        else -> "Idle" to Tone.Neutral
    }
    JCard(modifier = Modifier.fillMaxWidth(),
        border = if (session.needsYou) JColors.Amber else if (session.working) JColors.LineStrong else JColors.Line) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.Top) {
            ActivityIcon(Icons.Outlined.Terminal, tint = if (session.working) JColors.Cyan else JColors.TextMuted)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(session.name, style = JType.BodyLg.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.Medium),
                    color = JColors.Text, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                session.doing?.let {
                    Text(it, style = JType.BodySm, color = JColors.TextMuted, maxLines = 2,
                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                }
                listOfNotNull(session.project, session.updated).joinToString(" · ").takeIf { it.isNotEmpty() }?.let {
                    Text(it, style = JType.BodySm, color = JColors.TextFaint)
                }
            }
            StatusChip(chip, tone)
        }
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
