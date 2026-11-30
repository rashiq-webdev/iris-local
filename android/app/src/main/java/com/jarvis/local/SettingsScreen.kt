package com.jarvis.local

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.jarvis.local.PhoneOverview.Switch as PhoneSwitch

internal sealed interface SettingsUpdateState {
    data object Idle : SettingsUpdateState
    data object Checking : SettingsUpdateState
    data class Finished(val result: AndroidUpdates.Result) : SettingsUpdateState
}

@Composable
internal fun SettingsScreen(
    overview: PhoneOverview,
    nativeFirst: Boolean,
    onNativeFirstChange: (Boolean) -> Unit,
    openSettings: (PhoneOverview.Settings) -> Unit,
    changeSwitch: (PhoneSwitch, Boolean) -> Unit,
    saveAddress: (String) -> Boolean,
    onSetup: () -> Unit,
    updateState: SettingsUpdateState,
    onCheckForUpdates: () -> Unit,
    onOpenRelease: (String) -> Unit,
    onClassicView: () -> Unit,
    appVersion: String,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
) {
    var pendingSwitch by rememberSaveable { mutableStateOf<PhoneSwitch?>(null) }
    var editingAddress by rememberSaveable { mutableStateOf(false) }
    var address by rememberSaveable { mutableStateOf("") }
    var addressError by rememberSaveable { mutableStateOf(false) }
    var showPairAgain by rememberSaveable { mutableStateOf(false) }

    Column(modifier = modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        onBack?.let { TextButton(onClick = it) { Text("Back") } }
        ListItem(
            headlineContent = { Text("Set up this phone") },
            supportingContent = { Text("A short guide to the permissions Jarvis uses") },
            trailingContent = { TextButton(onClick = onSetup) { Text("Open guide") } },
        )
        overview.sections().forEach { section ->
            Text(
                section.title,
                modifier = Modifier
                    .padding(start = 16.dp, end = 16.dp, top = 20.dp, bottom = 8.dp)
                    .semantics { heading() },
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.titleSmall,
            )
            section.rows.forEach { row ->
                when (row) {
                    is PhoneOverview.Row.Status -> ListItem(
                        headlineContent = { Text(row.label) },
                        supportingContent = { Text(row.value) },
                        trailingContent = if (row.label == "PC address") { {
                            TextButton(onClick = {
                                address = row.value
                                addressError = false
                                editingAddress = true
                            }) { Text("Change") }
                        } } else null,
                    )
                    is PhoneOverview.Row.Toggle -> ListItem(
                        headlineContent = { Text(row.id.label) },
                        supportingContent = { Text(row.id.description) },
                        trailingContent = {
                            Switch(
                                checked = row.enabled,
                                onCheckedChange = { enabled ->
                                    if (enabled && row.id.needsConfirm) pendingSwitch = row.id
                                    else changeSwitch(row.id, enabled)
                                },
                                modifier = Modifier.semantics { contentDescription = row.id.label },
                            )
                        },
                    )
                    is PhoneOverview.Row.PermissionState -> ListItem(
                        headlineContent = { Text(row.permission.label) },
                        leadingContent = {
                            Text(
                                if (row.allowed) "✓" else "⚠",
                                modifier = Modifier.clearAndSetSemantics {
                                    contentDescription = if (row.allowed) "Allowed" else "Not allowed"
                                },
                                color = if (row.allowed) MaterialTheme.colorScheme.primary
                                else MaterialTheme.colorScheme.error,
                            )
                        },
                        trailingContent = row.settings?.let { destination ->
                            { TextButton(onClick = { openSettings(destination) }) { Text("Open settings") } }
                        },
                    )
                    PhoneOverview.Row.CheckForUpdates -> SettingsUpdateRow(updateState, onCheckForUpdates, onOpenRelease)
                }
            }
        }
        ListItem(
            headlineContent = { Text("Open the new app first") },
            supportingContent = { Text("Preview · Applies when you launch Jarvis.") },
            trailingContent = {
                Switch(
                    checked = nativeFirst,
                    onCheckedChange = onNativeFirstChange,
                    modifier = Modifier.semantics { contentDescription = "Open the new app first" },
                )
            },
        )
        ListItem(
            headlineContent = { Text("Classic view") },
            supportingContent = { Text("Open the PC page to sign in or pair.") },
            trailingContent = { TextButton(onClick = onClassicView) { Text("Open classic view") } },
        )
        ListItem(
            headlineContent = { Text("About") },
            supportingContent = { Text("Version $appVersion") },
        )
    }

    if (editingAddress) {
        AlertDialog(
            onDismissRequest = { editingAddress = false },
            title = { Text("Change PC address") },
            text = {
                PcAddressField(address, addressError) {
                    address = it
                    addressError = false
                }
            },
            dismissButton = {
                TextButton(onClick = { editingAddress = false }) { Text("Cancel") }
            },
            confirmButton = {
                TextButton(onClick = {
                    val normalized = PcAddress.normalize(address)
                    if (normalized == null) {
                        addressError = true
                    } else {
                        showPairAgain = saveAddress(normalized)
                        editingAddress = false
                    }
                }) { Text("Save") }
            },
        )
    }
    if (showPairAgain) {
        AlertDialog(
            onDismissRequest = { showPairAgain = false },
            text = { Text("Pair again from Jarvis Desktop: the new PC doesn't know this phone yet.") },
            confirmButton = { TextButton(onClick = { showPairAgain = false }) { Text("OK") } },
        )
    }
    pendingSwitch?.let { id ->
        AlertDialog(
            onDismissRequest = { pendingSwitch = null },
            title = { Text(id.label) },
            text = { Text("${id.description}. Turn on this access?") },
            dismissButton = {
                TextButton(onClick = { pendingSwitch = null }) { Text("Cancel") }
            },
            confirmButton = {
                TextButton(onClick = {
                    pendingSwitch = null
                    changeSwitch(id, true)
                }) { Text("Turn on") }
            },
        )
    }
}

@Composable
private fun SettingsUpdateRow(
    state: SettingsUpdateState,
    onCheck: () -> Unit,
    onOpenRelease: (String) -> Unit,
) {
    ListItem(
        headlineContent = {
            TextButton(onClick = onCheck, enabled = state != SettingsUpdateState.Checking) {
                Text("Check for updates")
            }
        },
        supportingContent = {
            when (state) {
                SettingsUpdateState.Idle -> Unit
                SettingsUpdateState.Checking -> Text("Checking for updates...")
                is SettingsUpdateState.Finished -> when (val result = state.result) {
                    AndroidUpdates.Result.UpToDate -> Text("Jarvis is up to date")
                    AndroidUpdates.Result.Failed -> Text("Couldn't check for updates. Try again.")
                    is AndroidUpdates.Result.Available -> Column {
                        Text("Jarvis ${result.version} is available")
                        val apk = result.apk
                        if (apk == null) Text("No APK with verified release metadata is listed")
                        else Text("${apk.sizeBytes} bytes\nSHA-256: ${apk.sha256}")
                        TextButton(onClick = { onOpenRelease(result.releaseUrl) }) {
                            Text("Open release page")
                        }
                    }
                }
            }
        },
    )
}
