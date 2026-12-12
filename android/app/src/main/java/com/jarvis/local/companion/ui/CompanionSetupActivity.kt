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
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jarvis.local.Branding
import com.jarvis.local.JColors
import com.jarvis.local.JType
import com.jarvis.local.IrisHeader
import com.jarvis.local.JCard
import com.jarvis.local.PrimaryButton
import com.jarvis.local.SecondaryButton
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
            statusBarStyle = androidx.activity.SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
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
        Column(Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding()) {
            IrisHeader(onBack = { finish() })
            Column(
                Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 16.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Column {
                    Text("Companion settings", Modifier.semantics { heading() }, style = JType.HeadlineLg, color = JColors.Text)
                    Text("Settings > Companion > Floating orb", style = JType.BodySm, color = JColors.TextMuted)
                }
                if (!config.enabled) Explanation() else Controls()
            }
            // The one action for the current state stays at the bottom, like the design.
            Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!config.enabled) PrimaryButton("Turn on", onClick = { turnOn() }, modifier = Modifier.fillMaxWidth())
                else SecondaryButton("Turn off the orb", onClick = { update { it.copy(enabled = false) } }, modifier = Modifier.fillMaxWidth(), danger = true)
            }
        }
    }

    @Composable
    private fun Card(content: @Composable () -> Unit) {
        JCard(Modifier.fillMaxWidth(), padding = PaddingValues(16.dp)) { content() }
    }

    /** A label on the left, the real value on the right, over a hairline: the design's summary card rows. */
    @Composable
    private fun InfoRow(label: String, value: String, valueColor: androidx.compose.ui.graphics.Color = JColors.Text, divider: Boolean = true) {
        Row(Modifier.fillMaxWidth().heightIn(min = 44.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text(label, style = JType.BodySm, color = JColors.TextMuted, modifier = Modifier.weight(1f))
            Text(value, style = JType.BodyLg.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.Medium), color = valueColor)
        }
        if (divider) HorizontalDivider(color = JColors.Line)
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
            Text(if (permitted) "Android permission: allowed" else "Android needs your permission first", style = JType.HeadlineMd, color = JColors.Text)
            Text(
                if (permitted) "\"Display over other apps\" is already allowed for ${Branding.ASSISTANT}."
                else "Tapping Turn on opens Android's \"Display over other apps\" screen. Allow it for ${Branding.ASSISTANT}, then come back.",
                style = JType.BodyMd, color = JColors.TextMuted,
            )
        }
    }

    @Composable
    private fun Controls() {
        JCard(Modifier.fillMaxWidth(), padding = PaddingValues(horizontal = 16.dp, vertical = 4.dp)) {
            InfoRow("Orb", when { !permitted -> "Hidden"; config.paused -> "Hidden by you"; else -> "Showing" },
                if (!permitted) JColors.Amber else if (config.paused) JColors.TextMuted else JColors.CyanSoft)
            InfoRow("Display over other apps", if (permitted) "Allowed" else "Off", if (permitted) JColors.Text else JColors.Amber)
            InfoRow("Companion updates", if (updatesOn) "On" else "Off", if (updatesOn) JColors.CyanSoft else JColors.TextMuted, divider = false)
        }
        Card {
            Text(
                when {
                    !permitted -> "On, but Android's \"Display over other apps\" permission is off, so the orb is hidden."
                    config.paused -> "The orb is hidden because \"Show the orb\" is off. Turn it on below to see it again."
                    else -> "On. The orb shows while ${Branding.ASSISTANT} is running."
                },
                style = JType.BodyMd, color = if (permitted) JColors.TextMuted else JColors.Amber,
            )
            if (!permitted) PrimaryButton("Allow display over other apps", onClick = { turnOn() }, modifier = Modifier.fillMaxWidth())
        }
        JCard(Modifier.fillMaxWidth(), padding = PaddingValues(0.dp)) {
            SwitchRow("Show Companion updates from my PC", updatesOn,
                "Separate from the orb: this turns on the Companion's update sync and its notifications. Without it the orb's badge and Updates panel stay empty.") { setUpdates(it) }
            HorizontalDivider(color = JColors.Line)
            SwitchRow("Show the orb", !config.paused, null) { update { c -> c.copy(paused = !it) } }
            HorizontalDivider(color = JColors.Line)
            SwitchRow("Reduce motion", config.reducedMotion,
                "The system's animation scale also applies: with animations removed, the orb never moves.") { update { c -> c.copy(reducedMotion = it) } }
        }
        Card {
            Text("Look", style = JType.HeadlineMd, color = JColors.Text)
            OutlinedTextField(
                value = nameDraft ?: config.name, onValueChange = { v -> nameDraft = v; update { it.copy(name = v) } }, singleLine = true,
                label = { Text("Name") }, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(8.dp),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = JColors.Cyan, unfocusedBorderColor = JColors.Line,
                    focusedContainerColor = JColors.CardHigh, unfocusedContainerColor = JColors.CardHigh,
                    focusedLabelColor = JColors.CyanSoft, unfocusedLabelColor = JColors.TextMuted,
                    focusedTextColor = JColors.Text, unfocusedTextColor = JColors.Text, cursorColor = JColors.Cyan),
            )
            Choice("Accent", OrbAccent.values().toList(), config.accent, { it.label }) { v -> update { it.copy(accent = v) } }
            Text("Size: ${(sizeDraft ?: config.sizeDp.toFloat()).toInt()} dp", style = JType.BodyMd, color = JColors.TextMuted)
            Slider(value = sizeDraft ?: config.sizeDp.toFloat(), onValueChange = { v -> sizeDraft = v },
                onValueChangeFinished = { sizeDraft?.let { v -> update { it.copy(sizeDp = v.toInt()) } }; sizeDraft = null },
                valueRange = OrbConfig.SIZE_MIN.toFloat()..OrbConfig.SIZE_MAX.toFloat(),
                colors = sliderColors(), modifier = Modifier.semantics { contentDescription = "Orb size" })
            Text("Opacity: ${(opacityDraft ?: config.opacityPercent.toFloat()).toInt()}%", style = JType.BodyMd, color = JColors.TextMuted)
            Slider(value = opacityDraft ?: config.opacityPercent.toFloat(), onValueChange = { v -> opacityDraft = v },
                onValueChangeFinished = { opacityDraft?.let { v -> update { it.copy(opacityPercent = v.toInt()) } }; opacityDraft = null },
                valueRange = OrbConfig.OPACITY_MIN.toFloat()..100f, colors = sliderColors(), modifier = Modifier.semantics { contentDescription = "Orb opacity" })
            Choice("Animation", AnimationIntensity.values().toList(), config.intensity, { it.label }) { v -> update { it.copy(intensity = v) } }
            Choice("New updates", UpdateStyle.values().toList(), config.updateStyle, { it.label }) { v -> update { it.copy(updateStyle = v) } }
            SecondaryButton("Reset position", onClick = { update { it.copy(portrait = OrbConfig().portrait, landscape = OrbConfig().landscape) } },
                modifier = Modifier.fillMaxWidth())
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
                    Checkbox(checked = f.id in pinned, onCheckedChange = { toggle(f.id) },
                        colors = CheckboxDefaults.colors(checkedColor = JColors.Cyan, checkmarkColor = JColors.OnCyan, uncheckedColor = JColors.TextFaint))
                    Text(f.title, style = JType.BodyMd, color = JColors.Text)
                }
            }
        }
        Card {
            Text("Turn off", style = JType.HeadlineMd, color = JColors.Text)
            Text("Removes the orb immediately. Nothing is deleted; turn it on again whenever you like. The Turn off button is at the bottom of the screen.", style = JType.BodySm, color = JColors.TextFaint)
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
    private fun sliderColors() = SliderDefaults.colors(
        thumbColor = JColors.Cyan, activeTrackColor = JColors.Cyan, inactiveTrackColor = JColors.CardHighest)

    @Composable
    private fun SwitchRow(label: String, checked: Boolean, description: String?, onChange: (Boolean) -> Unit) {
        Row(Modifier.fillMaxWidth().heightIn(min = 60.dp).padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Column(Modifier.weight(1f).padding(end = 12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(label, style = JType.BodyLg.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.Medium), color = JColors.Text)
                if (description != null) Text(description, style = JType.BodySm.copy(fontSize = 12.sp), color = JColors.TextMuted)
            }
            Switch(checked = checked, onCheckedChange = onChange, colors = SwitchDefaults.colors(
                checkedTrackColor = JColors.Cyan, checkedThumbColor = JColors.OnCyan, checkedBorderColor = JColors.Cyan,
                uncheckedTrackColor = JColors.CardHighest, uncheckedThumbColor = JColors.TextMuted, uncheckedBorderColor = JColors.LineStrong))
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
                                .background(if (on) JColors.Cyan else JColors.CardHigh, RoundedCornerShape(8.dp))
                                .border(1.dp, if (on) JColors.Cyan else JColors.Line, RoundedCornerShape(8.dp))
                                .clickable(role = Role.RadioButton) { onPick(o) }.padding(horizontal = 8.dp, vertical = 14.dp),
                        )
                    }
                }
            }
        }
    }
}
