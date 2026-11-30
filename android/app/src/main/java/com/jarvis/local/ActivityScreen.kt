package com.jarvis.local

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

@Composable
internal fun ActivityScreen(
    state: ActivityState,
    tasksLoad: ShellLoadState,
    statusLoad: ShellLoadState,
    onRetryTasks: () -> Unit,
    onRetryStatus: () -> Unit,
    modifier: Modifier = Modifier,
) {
    LazyColumn(modifier.fillMaxSize()) {
        item { ActivityHeading("Tasks") }
        shellLoadItem(
            state = tasksLoad,
            empty = state.tasks.isEmpty(),
            loadingText = "Loading tasks…",
            emptyText = "No tasks",
            errorText = "Could not load tasks",
            onRetry = onRetryTasks,
        )
        items(state.tasks) { task ->
            val attempts = task.maxAttempts?.let { "Attempts ${task.attempts}/$it" }
                ?: "Attempts ${task.attempts}"
            ListItem(
                headlineContent = { Text(task.title) },
                supportingContent = {
                    Column {
                        if (task.waitingForApproval) {
                            Surface(
                                shape = MaterialTheme.shapes.small,
                                color = MaterialTheme.colorScheme.secondaryContainer,
                                contentColor = MaterialTheme.colorScheme.onSecondaryContainer,
                            ) {
                                Text(task.state, Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                                    style = MaterialTheme.typography.labelMedium)
                            }
                        } else {
                            Text(task.state)
                        }
                        Text(listOfNotNull(attempts, task.updated).joinToString(" · "))
                        task.summary?.let { Text(it) }
                    }
                },
            )
        }
        item { ActivityHeading("Recent steps") }
        shellLoadItem(
            state = statusLoad,
            empty = state.steps.isEmpty(),
            loadingText = "Loading recent activity…",
            emptyText = "No recent steps",
            errorText = "Could not load recent activity",
            onRetry = onRetryStatus,
        )
        items(state.steps) { ActivityEntry(it) }
        if (statusLoad == ShellLoadState.Ready || state.notifications.isNotEmpty()) {
            item { ActivityHeading("Notifications") }
            if (state.notifications.isEmpty()) {
                item { ListItem(headlineContent = { Text("No notifications") }) }
            }
            items(state.notifications) { ActivityEntry(it) }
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
            ListItem(
                headlineContent = { Text(loadingText) },
                supportingContent = { LinearProgressIndicator(modifier = Modifier.fillMaxWidth()) },
            )
        }
        ShellLoadState.Failed -> item {
            ListItem(
                headlineContent = { Text(errorText, color = MaterialTheme.colorScheme.error) },
                trailingContent = { TextButton(onClick = onRetry) { Text("Retry") } },
            )
        }
        ShellLoadState.Ready -> if (empty) {
            item { ListItem(headlineContent = { Text(emptyText) }) }
        }
    }
}

@Composable
private fun ActivityHeading(label: String) {
    Text(label, Modifier.padding(horizontal = 16.dp, vertical = 12.dp).semantics { heading() },
        style = MaterialTheme.typography.titleMedium)
}

@Composable
private fun ActivityEntry(entry: ActivityState.Entry) {
    val supporting = listOfNotNull(entry.time, entry.detail).joinToString("\n")
    ListItem(
        headlineContent = { Text(entry.label) },
        supportingContent = if (supporting.isEmpty()) null else {
            { Text(supporting) }
        },
    )
}
