package com.jarvis.local

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

@Composable
internal fun DevicesScreen(
    state: DevicesState,
    pcLoad: ShellLoadState,
    onPhoneScreen: () -> Unit,
    onPcScreen: () -> Unit,
    onPcTools: () -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    LazyColumn(modifier.fillMaxSize()) {
        item { DeviceHeading("PC") }
        shellLoadItem(
            state = pcLoad,
            empty = state.pc.isEmpty(),
            loadingText = "Loading PC status…",
            emptyText = "No PC readings",
            errorText = "Could not load PC status",
            onRetry = onRetry,
        )
        items(state.pc) { reading ->
            ListItem(headlineContent = { Text(reading.label) }, supportingContent = { Text(reading.value) })
        }
        item {
            ListItem(headlineContent = { Text("PC live screen") },
                modifier = Modifier.clickable(role = Role.Button, onClick = onPcScreen))
        }
        item {
            ListItem(headlineContent = { Text("Files on the PC") },
                modifier = Modifier.clickable(role = Role.Button, onClick = onPcTools))
        }
        item {
            ListItem(headlineContent = { Text("Clipboard") },
                modifier = Modifier.clickable(role = Role.Button, onClick = onPcTools))
        }
        item { DeviceHeading("This phone") }
        if (state.phone.isEmpty()) {
            item { ListItem(headlineContent = { Text("Phone status unavailable") }) }
        }
        items(state.phone) { reading ->
            ListItem(headlineContent = { Text(reading.label) }, supportingContent = { Text(reading.value) })
        }
        item {
            ListItem(headlineContent = { Text("Phone screen on the PC") },
                modifier = Modifier.clickable(role = Role.Button, onClick = onPhoneScreen))
        }
    }
}

@Composable
private fun DeviceHeading(label: String) {
    Text(label, Modifier.padding(horizontal = 16.dp, vertical = 12.dp).semantics { heading() },
        style = MaterialTheme.typography.titleMedium)
}
