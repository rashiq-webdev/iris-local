package com.jarvis.local.companion.ui

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.jarvis.local.Branding
import com.jarvis.local.JColors
import com.jarvis.local.JType
import com.jarvis.local.Jarvis
import com.jarvis.local.JarvisTheme
import com.jarvis.local.startPairedListener
import com.jarvis.local.companion.CompanionRuntime
import com.jarvis.local.companion.CompanionScheduler
import com.jarvis.local.companion.FeatureRegistry

/**
 * Opt-in and customization for the floating orb. A fresh install shows only the explanation; nothing is enabled until
 * the user taps "Turn on" and Android's own "Display over other apps" screen has granted the permission. Changes are
 * written to the overlay config file and the running service is told with a package-scoped broadcast. This screen is a
 * normal activity, so its text fields work without any overlay focus tricks.
 */
class CompanionSetupActivity : ComponentActivity() {
    private var config by mutableStateOf(OrbConfig.DISABLED)
    private var permitted by mutableStateOf(false)
    private var waitingForPermission = false
    private var nameDraft by mutableStateOf<String?>(null)     // what is typed (not trimmed); the saved name is the clean one
    private var sizeDraft by mutableStateOf<Float?>(null)      // sliders move a draft and save once, when released
    private var opacityDraft by mutableStateOf<Float?>(null)
    private var updatesOn by mutableStateOf(false)

    private companion object { const val MIC_REQUEST = 41 }

    private val file get() = CompanionOverlayController.configFile(this)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Android 15 draws apps edge to edge: without this the title sat under the status bar (real phone, 2026-12-07).
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent { JarvisTheme { Screen() } }
    }

    override fun onResume() {
        super.onResume()
        config = OrbConfig.read(file)
        nameDraft = null; sizeDraft = null; opacityDraft = null
        updatesOn = try { CompanionRuntime.get(this).prefs.current.enabled } catch (_: Exception) { false }
        permitted = Settings.canDrawOverlays(this)
        // Back from Android's permission screen after the user chose "Turn on": finish enabling only if granted.
        if (waitingForPermission) {
            waitingForPermission = false
            if (permitted) { update { it.copy(enabled = true, paused = false) }; startCompanionService() }
        }
        // Permission revoked while the orb was on: say so (the service has already removed the windows).
    }

    /**
     * The orb and live updates run inside JarvisService, which a cold start of the native app does not start by itself
     * (found on the emulator, F-2). Called only when the user turns the orb or the update sync ON. The service is a
     * microphone foreground service, so Android needs the microphone permission first: ask for it, then start.
     */
    private fun startCompanionService() {
        if (!Jarvis.hasAddress || Jarvis.deviceKey(this) == null) return
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED) startPairedListener()
        else requestPermissions(arrayOf(android.Manifest.permission.RECORD_AUDIO), MIC_REQUEST)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == MIC_REQUEST && grantResults.firstOrNull() == android.content.pm.PackageManager.PERMISSION_GRANTED) startPairedListener()
    }

    private fun update(change: (OrbConfig) -> OrbConfig) {
        // Read the file first: the orb may have been dragged (and its position saved) while this screen was open.
        config = change(OrbConfig.read(file)).sane()
        OrbConfig.write(file, config)
        CompanionOverlayController.notifyChanged(this)
        // One opt-in: the tile, widgets, shortcuts and share target follow the orb switch.
        try { com.jarvis.local.companion.access.CompanionAccess.sync(this, config.enabled) } catch (_: Exception) { }
    }

    private fun turnOn() {
        if (Settings.canDrawOverlays(this)) { update { it.copy(enabled = true, paused = false) }; startCompanionService(); return }
        waitingForPermission = true
        startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName")))
    }

    @Composable
    private fun Screen() {
        Column(
            Modifier.fillMaxSize().background(JColors.Ground).systemBarsPadding().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Floating orb", style = JType.HeadlineLg, color = JColors.Text)
            if (!config.enabled) Explanation() else Controls()
            OutlinedButton(onClick = { finish() }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Back") }
        }
    }

    @Composable
    private fun Card(content: @Composable () -> Unit) {
        Column(
            Modifier.fillMaxWidth().background(JColors.Card, RoundedCornerShape(12.dp)).border(1.dp, JColors.Line, RoundedCornerShape(12.dp)).padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) { content() }
    }

    @Composable
    private fun Explanation() {
        Card {
            Text("An optional shortcut bubble for ${Branding.ASSISTANT}", style = JType.HeadlineMd, color = JColors.Text)
            Text("A small orb floats over other apps. Tap it for shortcuts, double tap to talk to ${Branding.ASSISTANT}, drag it anywhere, or drop it on the cross to hide it. It also shows what ${Branding.ASSISTANT} is doing and your unread updates.", style = JType.BodyMd, color = JColors.TextMuted)
        }
        Card {
            Text("What it does not do", style = JType.HeadlineMd, color = JColors.Text)
            for (line in listOf(
                "It never records by itself. Talking uses the same \"${Branding.WAKE_PHRASE}\" microphone loop that already runs; showing the orb does not turn the microphone on.",
                "It never gives itself permissions. Anything about your PC still goes through your PC's permission checks, and you approve actions here or in the app.",
                "It shows where a request is handled (this phone, your Windows PC, or your cloud brain if you set one up) and never switches to the cloud on its own.",
                "Text from notifications or shared items is shown as plain text and never treated as an instruction.",
                "You can hide, pause or turn it off here at any time. Turning it off removes it at once and deletes nothing.",
                "It appears only while ${Branding.ASSISTANT} itself is running on this phone.",
            )) Text("•  $line", style = JType.BodyMd, color = JColors.TextMuted)
        }
        Card {
            Text("Android needs your permission first", style = JType.HeadlineMd, color = JColors.Text)
            Text(
                if (permitted) "\"Display over other apps\" is already allowed for ${Branding.ASSISTANT}."
                else "Tapping Turn on opens Android's \"Display over other apps\" screen. Allow it for ${Branding.ASSISTANT}, then come back.",
                style = JType.BodyMd, color = JColors.TextMuted,
            )
            Button(
                onClick = { turnOn() }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
                colors = ButtonDefaults.buttonColors(containerColor = JColors.Cyan, contentColor = JColors.OnCyan),
            ) { Text("Turn on") }
        }
    }

    @Composable
    private fun Controls() {
        Card {
            Text(
                when {
                    !permitted -> "On, but Android's \"Display over other apps\" permission is off, so the orb is hidden."
                    config.paused -> "On, but hidden. Show it again below."
                    else -> "On. The orb shows while ${Branding.ASSISTANT} is running."
                },
                style = JType.BodyMd, color = if (permitted) JColors.TextMuted else JColors.Amber,
            )
            if (!permitted) Button(onClick = { turnOn() }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Allow display over other apps") }
            SwitchRow("Show Companion updates from my PC", updatesOn) { setUpdates(it) }
            Text("Separate from the orb: this turns on the Companion's update sync and its notifications. Without it the orb's badge and Updates panel stay empty.", style = JType.BodySm, color = JColors.TextFaint)
            SwitchRow("Show the orb", !config.paused) { update { c -> c.copy(paused = !it) } }
            SwitchRow("Reduce motion", config.reducedMotion) { update { c -> c.copy(reducedMotion = it) } }
            Text("The system's animation scale also applies: with animations removed, the orb never moves.", style = JType.BodySm, color = JColors.TextFaint)
        }
        Card {
            Text("Look", style = JType.HeadlineMd, color = JColors.Text)
            OutlinedTextField(
                value = nameDraft ?: config.name, onValueChange = { v -> nameDraft = v; update { it.copy(name = v) } }, singleLine = true,
                label = { Text("Name") }, modifier = Modifier.fillMaxWidth(),
            )
            Choice("Accent", OrbAccent.values().toList(), config.accent, { it.label }) { v -> update { it.copy(accent = v) } }
            Text("Size: ${(sizeDraft ?: config.sizeDp.toFloat()).toInt()} dp", style = JType.BodyMd, color = JColors.TextMuted)
            Slider(value = sizeDraft ?: config.sizeDp.toFloat(), onValueChange = { v -> sizeDraft = v },
                onValueChangeFinished = { sizeDraft?.let { v -> update { it.copy(sizeDp = v.toInt()) } }; sizeDraft = null },
                valueRange = OrbConfig.SIZE_MIN.toFloat()..OrbConfig.SIZE_MAX.toFloat(),
                modifier = Modifier.semantics { contentDescription = "Orb size" })
            Text("Opacity: ${(opacityDraft ?: config.opacityPercent.toFloat()).toInt()}%", style = JType.BodyMd, color = JColors.TextMuted)
            Slider(value = opacityDraft ?: config.opacityPercent.toFloat(), onValueChange = { v -> opacityDraft = v },
                onValueChangeFinished = { opacityDraft?.let { v -> update { it.copy(opacityPercent = v.toInt()) } }; opacityDraft = null },
                valueRange = OrbConfig.OPACITY_MIN.toFloat()..100f, modifier = Modifier.semantics { contentDescription = "Orb opacity" })
            Choice("Animation", AnimationIntensity.values().toList(), config.intensity, { it.label }) { v -> update { it.copy(intensity = v) } }
            Choice("New updates", UpdateStyle.values().toList(), config.updateStyle, { it.label }) { v -> update { it.copy(updateStyle = v) } }
            OutlinedButton(onClick = { update { it.copy(portrait = OrbConfig().portrait, landscape = OrbConfig().landscape) } },
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Reset position") }
        }
        Card {
            Text("Gestures", style = JType.HeadlineMd, color = JColors.Text)
            Text("Dragging, snapping to an edge and dropping on the cross to hide are fixed. Everything else can be reassigned, and every action is also in the panel and in the screen reader's actions menu.", style = JType.BodySm, color = JColors.TextFaint)
            OrbGesture.values().forEach { g ->
                Choice(g.label, OrbAction.values().toList(), config.gestures.action(g), { it.label }) { v -> update { it.copy(gestures = it.gestures.with(g, v)) } }
            }
        }
        Card {
            Text("Shortcuts in the panel", style = JType.HeadlineMd, color = JColors.Text)
            Text("Pick up to 12 features. Ones that need your PC or a permission you haven't given are shown greyed out in the panel.", style = JType.BodySm, color = JColors.TextFaint)
            val pinned = config.pinned
            FeatureRegistry.ALL.filter { it.stable }.forEach { f ->
                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(role = Role.Checkbox) { toggle(f.id) }, verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Checkbox(checked = f.id in pinned, onCheckedChange = { toggle(f.id) })
                    Text(f.title, style = JType.BodyMd, color = JColors.Text)
                }
            }
        }
        Card {
            Text("Turn off", style = JType.HeadlineMd, color = JColors.Text)
            Text("Removes the orb immediately. Nothing is deleted; turn it on again whenever you like.", style = JType.BodySm, color = JColors.TextFaint)
            OutlinedButton(onClick = { update { it.copy(enabled = false) } }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Turn off the orb") }
        }
    }

    /** The Companion's own opt-in (core lane): the update sync and its notifications. Done here, in the app process. */
    private fun setUpdates(on: Boolean) {
        try {
            val runtime = CompanionRuntime.get(this)
            runtime.prefs.update { it.copy(enabled = on) }
            if (on) { CompanionScheduler.apply(this, true); startCompanionService() } else CompanionScheduler.cancel(this)
            updatesOn = runtime.prefs.current.enabled
        } catch (_: Exception) { updatesOn = false }
    }

    private fun toggle(id: String) = update { c ->
        val base = c.pinned
        c.copy(pinned = if (id in base) base - id else if (base.size < 12) base + id else base)
    }

    @Composable
    private fun SwitchRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text(label, style = JType.BodyLg, color = JColors.Text, modifier = Modifier.weight(1f))
            Switch(checked = checked, onCheckedChange = onChange)
        }
    }

    @Composable
    private fun <T> Choice(label: String, options: List<T>, selected: T, name: (T) -> String, onPick: (T) -> Unit) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(label, style = JType.BodyMd, color = JColors.TextMuted)
            // Wrap into rows of three so long names stay readable at large font sizes.
            options.chunked(3).forEach { row ->
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    row.forEach { o ->
                        val on = o == selected
                        Text(
                            name(o), style = JType.Label, color = if (on) JColors.OnCyan else JColors.Text,
                            modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                                .background(if (on) JColors.Cyan else JColors.CardHigh, RoundedCornerShape(10.dp))
                                .clickable(role = Role.RadioButton) { onPick(o) }.padding(horizontal = 8.dp, vertical = 14.dp),
                        )
                    }
                }
            }
        }
    }
}
