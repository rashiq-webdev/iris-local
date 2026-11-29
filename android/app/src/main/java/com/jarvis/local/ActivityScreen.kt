package com.jarvis.local

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

@Composable
internal fun ActivityScreen(state: ActivityState, modifier: Modifier = Modifier) {
    LazyColumn(modifier.fillMaxSize()) {
        item { ActivityHeading("Tasks") }
        if (state.tasks.isEmpty()) item { ListItem(headlineContent = { Text("No tasks") }) }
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
        if (state.steps.isEmpty()) item { ListItem(headlineContent = { Text("No recent steps") }) }
        items(state.steps) { ActivityEntry(it) }
        item { ActivityHeading("Notifications") }
        if (state.notifications.isEmpty()) item { ListItem(headlineContent = { Text("No notifications") }) }
        items(state.notifications) { ActivityEntry(it) }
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
