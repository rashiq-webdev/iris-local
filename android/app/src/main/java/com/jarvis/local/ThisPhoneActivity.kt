package com.jarvis.local

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.jarvis.local.PhoneOverview.Permission
import com.jarvis.local.PhoneOverview.Switch as PhoneSwitch
import java.io.IOException
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL
import org.json.JSONException

/** Refresh the overview when the user returns from Android settings. */
class ThisPhoneActivity : ComponentActivity() {
    private val sections = mutableStateOf(emptyList<PhoneOverview.Section>())
    private var updateState by mutableStateOf<UpdateCheckState>(UpdateCheckState.Idle)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        enableEdgeToEdge(  // dark app: light bar icons (2026-12-01)
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent {
            ThisPhoneScreen(
                sections = sections.value,
                openSettings = ::openSettings,
                changeSwitch = ::changeSwitch,
                saveAddress = { address ->
                    val pairingDropped = Jarvis.setAddress(this, address)
                    sections.value = readOverview()
                    pairingDropped
                },
                onSetup = { startActivity(Intent(this, SetupActivity::class.java)) },
                updateState = updateState,
                onCheckForUpdates = ::checkForUpdates,
                onOpenRelease = ::openRelease,
                onBack = ::finish,
            )
        }
    }

    override fun onResume() {
        super.onResume()
        sections.value = readOverview()
    }

    private fun checkForUpdates() {
        if (updateState == UpdateCheckState.Checking) return
        updateState = UpdateCheckState.Checking
        Thread {
            val result = try {
                fetchAndroidUpdate()
            } catch (_: IOException) {
                AndroidUpdates.Result.Failed
            } catch (_: JSONException) {
                AndroidUpdates.Result.Failed
            }
            runOnUiThread {
                if (!isDestroyed && !isFinishing) updateState = UpdateCheckState.Finished(result)
            }
        }.start()
    }

    private fun openRelease(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, "No browser is available", Toast.LENGTH_SHORT).show()
        }
    }

    private fun readOverview(): List<PhoneOverview.Section> {
        val missingCallPermissions = Calls.permissionsMissing(this)
        return PhoneOverview(
            paired = Jarvis.deviceKey(this) != null,
            wakeModelMissing = !HeyIrisModel.present(this),
            pcAddress = Jarvis.base,
            switches = linkedMapOf(
                PhoneSwitch.RING_MEDIA to Continuity.ringAndMediaAllowed(this),
                PhoneSwitch.CALLS to Calls.allowed(this),
                PhoneSwitch.NOTIFICATIONS to JarvisNotifications.enabled(this),
                PhoneSwitch.MIRROR_CONTROL to MirrorService.controlAllowed(this),
            ),
            permissions = buildMap {
                put(Permission.MICROPHONE, hasPermission(Manifest.permission.RECORD_AUDIO))
                if (Build.VERSION.SDK_INT >= 33) {
                    put(Permission.NOTIFICATIONS, hasPermission(Manifest.permission.POST_NOTIFICATIONS))
                }
                put(Permission.NOTIFICATION_LISTENER, JarvisNotifications.accessGranted(this@ThisPhoneActivity))
                put(Permission.PHONE_CONTROL, phoneControlEnabled(this@ThisPhoneActivity))
                put(Permission.MAKE_CALLS, Manifest.permission.CALL_PHONE !in missingCallPermissions)
                put(Permission.ANSWER_CALLS, Manifest.permission.ANSWER_PHONE_CALLS !in missingCallPermissions)
                put(Permission.PHONE_STATE, Manifest.permission.READ_PHONE_STATE !in missingCallPermissions)
                put(Permission.OVERLAY, Settings.canDrawOverlays(this@ThisPhoneActivity))
            },
        ).sections()
    }

    private fun changeSwitch(id: PhoneSwitch, enabled: Boolean) {
        when (id) {
            PhoneSwitch.RING_MEDIA -> Continuity.setRingAndMediaAllowed(this, enabled)
            PhoneSwitch.CALLS -> Calls.setAllowed(this, enabled)
            PhoneSwitch.NOTIFICATIONS -> JarvisNotifications.setEnabled(this, enabled)
            PhoneSwitch.MIRROR_CONTROL -> MirrorService.setControlAllowed(this, enabled)
        }
        sections.value = readOverview()
    }

    private fun hasPermission(permission: String): Boolean =
        checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun openSettings(destination: PhoneOverview.Settings) {
        val app = Uri.fromParts("package", packageName, null)
        val intent = when (destination) {
            PhoneOverview.Settings.APP -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, app)
            PhoneOverview.Settings.NOTIFICATIONS -> Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
            PhoneOverview.Settings.NOTIFICATION_LISTENER -> Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            PhoneOverview.Settings.ACCESSIBILITY -> Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
            PhoneOverview.Settings.OVERLAY -> Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, app)
        }
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, "This settings screen is unavailable", Toast.LENGTH_SHORT).show()
        }
    }
}

private sealed interface UpdateCheckState {
    data object Idle : UpdateCheckState
    data object Checking : UpdateCheckState
    data class Finished(val result: AndroidUpdates.Result) : UpdateCheckState
}

private fun fetchAndroidUpdate(): AndroidUpdates.Result {
    val connection = AndroidUpdates.openLatest("Jarvis-Android")
    try {
        val status = connection.responseCode
        val release = if (status == HttpURLConnection.HTTP_OK) {
            val body = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            org.json.JSONObject(body).toUpdateMetadata()
        } else {
            null
        }
        return AndroidUpdates.evaluate(BuildConfig.VERSION_NAME, status, release)
    } finally {
        connection.disconnect()
    }
}

@Composable
private fun UpdateCheckRow(
    state: UpdateCheckState,
    onCheck: () -> Unit,
    onOpenRelease: (String) -> Unit,
) {
    ListItem(
        headlineContent = {
            TextButton(onClick = onCheck, enabled = state != UpdateCheckState.Checking) {
                Text("Check for updates")
            }
        },
        supportingContent = {
            when (state) {
                UpdateCheckState.Idle -> Unit
                UpdateCheckState.Checking -> Text("Checking for updates...")
                is UpdateCheckState.Finished -> when (val result = state.result) {
                    AndroidUpdates.Result.UpToDate -> Text("${Branding.ASSISTANT} is up to date")
                    AndroidUpdates.Result.Failed -> Text("Couldn't check for updates. Try again.")
                    is AndroidUpdates.Result.Available -> Column {
                        Text("${Branding.ASSISTANT} ${result.version} is available")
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ThisPhoneScreen(
    sections: List<PhoneOverview.Section>,
    openSettings: (PhoneOverview.Settings) -> Unit,
    changeSwitch: (PhoneSwitch, Boolean) -> Unit,
    saveAddress: (String) -> Boolean,
    onSetup: () -> Unit,
    updateState: UpdateCheckState,
    onCheckForUpdates: () -> Unit,
    onOpenRelease: (String) -> Unit,
    onBack: () -> Unit,
) {
    var pendingSwitch by rememberSaveable { mutableStateOf<PhoneSwitch?>(null) }
    var editingAddress by rememberSaveable { mutableStateOf(false) }
    var address by rememberSaveable { mutableStateOf("") }
    var addressError by rememberSaveable { mutableStateOf(false) }
    var showPairAgain by rememberSaveable { mutableStateOf(false) }
    var confirmDrop by rememberSaveable { mutableStateOf<String?>(null) }
    val addressContext = LocalContext.current
    val context = LocalContext.current
    JarvisTheme {  // the redesign's look, like the rest of the app (2026-12-01)
        Scaffold(
            modifier = Modifier.fillMaxSize(),
            topBar = {
                TopAppBar(
                    title = { Text("This phone") },
                    navigationIcon = {
                        IconButton(onClick = onBack) {
                            Text(
                                "←",
                                modifier = Modifier.clearAndSetSemantics { contentDescription = "Back" },
                                style = MaterialTheme.typography.headlineSmall,
                            )
                        }
                    },
                )
            },
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .consumeWindowInsets(innerPadding)
                    .verticalScroll(rememberScrollState()),
            ) {
                ListItem(
                    headlineContent = { Text("Set up this phone") },
                    supportingContent = { Text("A short guide to the permissions ${Branding.ASSISTANT} uses") },
                    trailingContent = {
                        TextButton(onClick = onSetup) { Text("Open guide") }
                    },
                )
                sections.forEach { section ->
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
                                trailingContent = if (row.label == "PC address") {
                                    {
                                        TextButton(onClick = {
                                            address = Jarvis.base
                                            addressError = false
                                            editingAddress = true
                                        }) { Text("Change") }
                                    }
                                } else null,
                            )
                            is PhoneOverview.Row.Toggle -> ListItem(
                                headlineContent = { Text(row.id.label) },
                                supportingContent = { Text(row.id.description) },
                                trailingContent = {
                                    Switch(
                                        checked = row.enabled,
                                        onCheckedChange = { enabled ->
                                            if (enabled && row.id.needsConfirm) {
                                                pendingSwitch = row.id
                                            } else {
                                                changeSwitch(row.id, enabled)
                                            }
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
                            PhoneOverview.Row.CheckForUpdates -> UpdateCheckRow(
                                state = updateState,
                                onCheck = onCheckForUpdates,
                                onOpenRelease = onOpenRelease,
                            )
                        }
                    }
                }
            }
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
                            editingAddress = false
                            AddressChange.check(addressContext, normalized) { drops ->
                                if (drops) confirmDrop = normalized else showPairAgain = saveAddress(normalized)
                            }
                        }
                    }) { Text("Save") }
                },
            )
        }
        confirmDrop?.let { target ->
            AlertDialog(
                onDismissRequest = { confirmDrop = null },
                title = { Text("Another PC?") },
                text = { Text(AddressChange.DROP_MESSAGE) },
                dismissButton = { TextButton(onClick = { confirmDrop = null }) { Text("Cancel") } },
                confirmButton = { TextButton(onClick = { confirmDrop = null; showPairAgain = saveAddress(target) }) { Text("Switch and pair again") } },
            )
        }
        if (showPairAgain) {
            AlertDialog(
                onDismissRequest = { showPairAgain = false },
                text = { Text("Pair again from ${Branding.DESKTOP_APP}: the new PC doesn't know this phone yet.") },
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
}
