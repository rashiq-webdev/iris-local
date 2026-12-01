package com.jarvis.local

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@Composable
internal fun HomeScreen(
    state: HomeState,
    onTalk: () -> Unit,
    onAsk: () -> Unit,
    onLive: () -> Unit,
    onPcScreen: () -> Unit,
    onSetPaused: (Boolean) -> Unit,
    onApprove: (id: String, allow: Boolean) -> Unit,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val status = state as? HomeState.Ready
    Column(
        modifier = modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("Home", style = MaterialTheme.typography.headlineSmall)
            OutlinedButton(onClick = onRefresh, enabled = state != HomeState.Loading) {
                Text(if (state is HomeState.Failed) "Retry" else "Refresh")
            }
        }
        when (state) {
            HomeState.Loading -> {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                Text("Checking PC status…")
            }
            is HomeState.Failed -> Text(
                text = state.label,
                color = MaterialTheme.colorScheme.error,
            )
            is HomeState.Ready -> {
                Text("PC reachable")
                Text(if (state.busy) "Jarvis is busy" else "Jarvis is idle")
                if (state.busy) state.request?.let { Text(it) }
                Text(if (state.paused) "Paused" else "Running")
                Text("Permission mode: ${state.permissionMode ?: "Unknown"}")
                Text(
                    if (state.cloudOn) "Cloud brain: ${state.cloudLabel ?: "On"}"
                    else "Cloud brain off",
                )
                state.pending?.let { pending ->
                    Text("Approval needed", style = MaterialTheme.typography.titleMedium)
                    pending.summary?.let { Text(it) }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { onApprove(pending.id, true) }) { Text("Allow") }
                        OutlinedButton(onClick = { onApprove(pending.id, false) }) { Text("Deny") }
                    }
                }
                state.lastReply?.let {
                    Text("Last reply", style = MaterialTheme.typography.titleMedium)
                    Text(it)
                }
                if (state.pending == null && state.lastReply == null) {
                    Text("No pending approvals or recent replies")
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onTalk) { Text("Talk") }
            OutlinedButton(onClick = onAsk) { Text("Ask") }
            OutlinedButton(onClick = onPcScreen) { Text("PC screen") }
        }
        OutlinedButton(onClick = onLive, modifier = Modifier.fillMaxWidth()) {
            Text("Jarvis Live (preview)")
        }
        if (status != null) {
            OutlinedButton(onClick = { onSetPaused(!status.paused) }) {
                Text(if (status.paused) "Resume" else "Pause")
            }
        } else {
            OutlinedButton(onClick = {}, enabled = false) { Text("Pause") }
        }
    }
}
