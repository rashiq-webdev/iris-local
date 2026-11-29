package com.jarvis.local

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.jarvis.local.SetupGuide.Step

class SetupActivity : ComponentActivity() {
    private var includeAddress = false
    private val permissionStates = mutableStateOf<Map<Step, Boolean>>(emptyMap())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        includeAddress = savedInstanceState?.getBoolean("includeAddress") ?: !Jarvis.hasAddress
        enableEdgeToEdge()
        setContent {
            SetupScreen(
                SetupGuide.steps(Build.VERSION.SDK_INT, includeAddress),
                permissionStates.value,
                ::openSettings,
                ::refreshPermissions,
                ::finish,
            )
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean("includeAddress", includeAddress)
    }

    override fun onResume() {
        super.onResume()
        refreshPermissions()
    }

    private fun refreshPermissions() {
        permissionStates.value = buildMap {
            for (step in SetupGuide.steps(Build.VERSION.SDK_INT)) when (step) {
                Step.MICROPHONE -> put(step, hasPermission(Manifest.permission.RECORD_AUDIO))
                Step.NOTIFICATIONS -> put(step, hasPermission(Manifest.permission.POST_NOTIFICATIONS))
                Step.PHONE_NOTIFICATIONS_TO_PC -> put(step, JarvisNotifications.accessGranted(this@SetupActivity))
                Step.PHONE_CONTROL -> put(step, phoneControlEnabled(this@SetupActivity))
                Step.OVERLAY -> put(step, Settings.canDrawOverlays(this@SetupActivity))
                Step.BACKGROUND -> put(step, getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName))
                Step.PC_ADDRESS, Step.WELCOME, Step.DONE -> Unit
            }
        }
    }

    private fun hasPermission(permission: String): Boolean =
        checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun openSettings(step: Step) {
        val intent = when (step) {
            Step.PHONE_NOTIFICATIONS_TO_PC -> Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            Step.PHONE_CONTROL -> Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
            Step.OVERLAY -> Intent(
                Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.fromParts("package", packageName, null),
            )
            Step.BACKGROUND -> Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
            else -> return
        }
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, "This settings screen is unavailable", Toast.LENGTH_SHORT).show()
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SetupScreen(
    steps: List<Step>,
    permissionStates: Map<Step, Boolean>,
    openSettings: (Step) -> Unit,
    refreshPermissions: () -> Unit,
    finish: () -> Unit,
) {
    var step by rememberSaveable { mutableStateOf(steps.first()) }
    var address by rememberSaveable { mutableStateOf(Jarvis.base) }
    var addressError by rememberSaveable { mutableStateOf(false) }
    val advance = { step = SetupGuide.next(step, steps) }
    val permissionRequest = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        refreshPermissions()
        advance()
    }
    val context = LocalContext.current
    val dark = isSystemInDarkTheme()
    val colors = when {
        Build.VERSION.SDK_INT >= 31 && dark -> dynamicDarkColorScheme(context)
        Build.VERSION.SDK_INT >= 31 -> dynamicLightColorScheme(context)
        dark -> darkColorScheme()
        else -> lightColorScheme()
    }

    // A step whose permission is already given just says so and moves on (seen on the owner's phone: the microphone
    // step showed "Allowed" and still offered Allow / Not now).
    val alreadyAllowed = permissionStates[step] == true
    val primaryLabel = when {
        step == Step.PC_ADDRESS -> "Save"
        step == Step.WELCOME -> "Get started"
        step == Step.DONE -> "Finish"
        alreadyAllowed -> "Continue"
        step == Step.MICROPHONE || step == Step.NOTIFICATIONS -> "Allow"
        else -> "Open settings"
    }

    MaterialTheme(colorScheme = colors) {
        Scaffold(
            modifier = Modifier.fillMaxSize(),
            topBar = {
                TopAppBar(
                    title = { Text("Set up this phone") },
                    navigationIcon = {
                        IconButton(onClick = finish) {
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
                    .verticalScroll(rememberScrollState())
                    .padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text("Step ${steps.indexOf(step) + 1} of ${steps.size}")
                Text(
                    step.title,
                    modifier = Modifier.semantics { heading() },
                    style = MaterialTheme.typography.headlineMedium,
                )
                Text(step.explanation, style = MaterialTheme.typography.bodyLarge)
                if (step == Step.PC_ADDRESS) {
                    PcAddressField(address, addressError) {
                        address = it
                        addressError = false
                    }
                }
                val allowed = permissionStates[step]
                if (allowed != null) {
                    Text(
                        if (allowed) "✓ Already allowed" else "Not allowed yet",
                        color = if (allowed) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.titleMedium,
                    )
                }
                Button(
                    onClick = {
                        when {
                            step == Step.PC_ADDRESS -> {
                                val normalized = PcAddress.normalize(address)
                                if (normalized == null) {
                                    addressError = true
                                } else {
                                    Jarvis.setAddress(context, normalized)
                                    address = normalized
                                    advance()
                                }
                            }
                            alreadyAllowed -> advance()
                            step == Step.WELCOME -> advance()
                            step == Step.DONE -> finish()
                            step == Step.MICROPHONE -> permissionRequest.launch(Manifest.permission.RECORD_AUDIO)
                            step == Step.NOTIFICATIONS -> permissionRequest.launch(Manifest.permission.POST_NOTIFICATIONS)
                            else -> openSettings(step)
                        }
                    },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
                ) { Text(primaryLabel) }
                if (!alreadyAllowed && (step.optional || step == Step.MICROPHONE || step == Step.NOTIFICATIONS)) {
                    TextButton(onClick = advance, modifier = Modifier.fillMaxWidth()) {
                        Text(if (step.optional) "Skip" else "Not now")
                    }
                }
                if (step != steps.first()) {
                    TextButton(onClick = { step = SetupGuide.previous(step, steps) }, modifier = Modifier.fillMaxWidth()) { Text("Back") }
                }
            }
        }
    }
}

@Composable
internal fun PcAddressField(value: String, invalid: Boolean, onValueChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        modifier = Modifier.fillMaxWidth(),
        label = { Text("PC address") },
        placeholder = { Text("your-pc.your-tailnet.ts.net") },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        singleLine = true,
        isError = invalid,
        supportingText = if (invalid) ({ Text("That isn't an https address Jarvis can use.") }) else null,
    )
}
