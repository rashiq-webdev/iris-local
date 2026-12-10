package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ContentPaste
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.LockOpen
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.SkipNext
import androidx.compose.material.icons.outlined.SkipPrevious
import androidx.compose.material.icons.outlined.StopCircle
import androidx.compose.material.icons.outlined.VolumeDown
import androidx.compose.material.icons.outlined.VolumeOff
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material.icons.outlined.Bedtime
import androidx.compose.material.icons.outlined.WbSunny
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/**
 * PC tools as a native screen (it used to be the PC's web HUD inside a WebView): media keys, volume, keep awake, lock,
 * stopping the current request, and the clipboard. Every control is a POST to the PC's /api/v1/control (the PC
 * checks it again), the clipboard goes through [PhoneClipboard]; nothing here changes a setting.
 */
@Composable
internal fun PcToolsScreen(
    onBack: () -> Unit,
    onControl: (String) -> Unit,
    onSendClipboard: () -> Unit,
    onGetClipboard: () -> Unit,
    modifier: Modifier = Modifier,
    locked: Boolean = false,
    unlockReady: Boolean = false,
    onUnlock: () -> Unit = {},
    onFiles: (() -> Unit)? = null,
    onPcMic: (() -> Unit)? = null,
    onPcSound: (() -> Unit)? = null,
    onPcCamera: (() -> Unit)? = null,
    onPcTalk: (() -> Unit)? = null,
    onPcSenses: (() -> Unit)? = null,
    accounts: List<String> = emptyList(),
    onScreenAccount: String = "",
    onSwitch: (String) -> Unit = {},
) {
    var confirmSwitch by rememberSaveable { mutableStateOf<String?>(null) }
    var confirmLock by rememberSaveable { mutableStateOf(false) }
    var confirmUnlock by rememberSaveable { mutableStateOf(false) }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column {
                Text("PC tools", style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text("Controls for your PC over the private link.", style = JType.BodyMd, color = JColors.TextMuted)
            }

            if (locked) ToolsCard("The PC is locked") {
                Text(
                    if (unlockReady) "Unlock signs in with the PIN saved on the PC. Nothing is typed from this phone."
                    else "Unlock isn't set up on this PC yet. On the PC open ${Branding.DESKTOP_APP} > Settings > Lock screen and press Set up unlock (once). Until then, sign in at the PC.",
                    style = JType.BodySm, color = JColors.TextMuted,
                )
                ToolButton("Unlock PC", Icons.Outlined.LockOpen, Modifier.fillMaxWidth()) { if (unlockReady) confirmUnlock = true else onUnlock() }
            }

            if (onFiles != null) ToolsCard("Files") {
                Text("Browse, preview and download the folders you shared at the PC.", style = JType.BodySm, color = JColors.TextMuted)
                ToolButton("Files on the PC", Icons.Outlined.Folder, Modifier.fillMaxWidth()) { onFiles() }
            }

            if (onPcMic != null || onPcSound != null) ToolsCard("Listen to the PC") {
                Text("Hear the PC's microphone or what it is playing, live on this phone. Each needs its switch on at the PC.", style = JType.BodySm, color = JColors.TextMuted)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (onPcMic != null) ToolButton("PC microphone", Icons.Outlined.Mic, Modifier.weight(1f)) { onPcMic() }
                    if (onPcSound != null) ToolButton("PC sound", Icons.Outlined.VolumeUp, Modifier.weight(1f)) { onPcSound() }
                }
            }

            if (onPcCamera != null || onPcTalk != null || onPcSenses != null) ToolsCard("See and talk through the PC") {
                Text("Watch the PC's camera, or speak through its speakers. Each needs its switch on at the PC; all of them can run at once.", style = JType.BodySm, color = JColors.TextMuted)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (onPcCamera != null) ToolButton("PC camera", Icons.Outlined.PlayArrow, Modifier.weight(1f)) { onPcCamera() }
                    if (onPcTalk != null) ToolButton("Talk through PC", Icons.Outlined.Mic, Modifier.weight(1f)) { onPcTalk() }
                }
                if (onPcSenses != null) ToolButton("PC live senses (all four at once)", Icons.Outlined.VolumeUp, Modifier.fillMaxWidth()) { onPcSenses() }
            }

            ToolsCard("Media") {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ToolButton("Previous", Icons.Outlined.SkipPrevious, Modifier.weight(1f)) { onControl("previous_track") }
                    ToolButton("Play/Pause", Icons.Outlined.PlayArrow, Modifier.weight(1f)) { onControl("play_pause") }
                    ToolButton("Next", Icons.Outlined.SkipNext, Modifier.weight(1f)) { onControl("next_track") }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ToolButton("Vol \u2212", Icons.Outlined.VolumeDown, Modifier.weight(1f)) { onControl("volume_down") }
                    ToolButton("Mute", Icons.Outlined.VolumeOff, Modifier.weight(1f)) { onControl("mute") }
                    ToolButton("Vol +", Icons.Outlined.VolumeUp, Modifier.weight(1f)) { onControl("volume_up") }
                }
            }

            ToolsCard("Power and safety") {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ToolButton("Keep awake", Icons.Outlined.WbSunny, Modifier.weight(1f)) { onControl("keep_awake_on") }
                    ToolButton("Allow sleep", Icons.Outlined.Bedtime, Modifier.weight(1f)) { onControl("keep_awake_off") }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (locked) ToolButton("Unlock PC", Icons.Outlined.LockOpen, Modifier.weight(1f)) { if (unlockReady) confirmUnlock = true else onUnlock() }
                    else ToolButton("Lock PC", Icons.Outlined.Lock, Modifier.weight(1f)) { confirmLock = true }
                    ToolButton("Stop request", Icons.Outlined.StopCircle, Modifier.weight(1f), danger = true) { onControl("cancel") }
                }
                Text("Keep awake holds the PC awake for a few hours. Stop request ends what this phone asked Iris to do.",
                    style = JType.BodySm, color = JColors.TextFaint)
            }

            val others = accounts.filter { !it.equals(onScreenAccount, ignoreCase = true) }
            if (others.isNotEmpty()) ToolsCard("Switch user") {
                Text("Shows the PC's sign-in screen and signs in the account you pick with its saved PIN. The current account keeps running in the background.",
                    style = JType.BodySm, color = JColors.TextFaint)
                others.forEach { name -> ToolButton("Switch to $name", Icons.Outlined.Person, Modifier.fillMaxWidth()) { confirmSwitch = name } }
            }

            ToolsCard("Clipboard") {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ToolButton("Send to PC", Icons.Outlined.ContentPaste, Modifier.weight(1f), onClick = onSendClipboard)
                    ToolButton("Get from PC", Icons.Outlined.ContentPaste, Modifier.weight(1f), onClick = onGetClipboard)
                }
                Text("Sends or fetches text only, when you tap. Iris never reads the clipboard by itself.",
                    style = JType.BodySm, color = JColors.TextFaint)
            }
            Spacer(Modifier.height(8.dp))
        }
    }
    confirmSwitch?.let { name ->
        AlertDialog(
            onDismissRequest = { confirmSwitch = null },
            title = { Text("Switch to $name?") },
            text = { Text("The PC goes to its sign-in screen and signs in $name. Anything open in the current account stays open.") },
            confirmButton = { TextButton({ confirmSwitch = null; onSwitch(name) }) { Text("Switch") } },
            dismissButton = { TextButton({ confirmSwitch = null }) { Text("Cancel") } },
        )
    }
    if (confirmUnlock) AlertDialog(
        onDismissRequest = { confirmUnlock = false },
        title = { Text("Unlock the PC?") },
        text = { Text("Iris signs in with the PIN saved on the PC.") },
        confirmButton = { TextButton({ confirmUnlock = false; onUnlock() }) { Text("Unlock") } },
        dismissButton = { TextButton({ confirmUnlock = false }) { Text("Cancel") } },
        containerColor = JColors.Card, titleContentColor = JColors.Text, textContentColor = JColors.TextMuted,
    )
    if (confirmLock) AlertDialog(
        onDismissRequest = { confirmLock = false },
        title = { Text("Lock the PC?") },
        text = { Text("The PC's screen locks now. You can unlock it from the lock screen control.") },
        confirmButton = { TextButton({ confirmLock = false; onControl("lock") }) { Text("Lock") } },
        dismissButton = { TextButton({ confirmLock = false }) { Text("Cancel") } },
        containerColor = JColors.Card, titleContentColor = JColors.Text, textContentColor = JColors.TextMuted,
    )
}

@Composable
private fun ToolsCard(title: String, content: @Composable () -> Unit) {
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(title, style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
            content()
        }
    }
}

@Composable
private fun ToolButton(label: String, icon: ImageVector, modifier: Modifier = Modifier, danger: Boolean = false, onClick: () -> Unit) {
    val tint = if (danger) JColors.Red else JColors.Cyan
    Column(
        modifier.clip(RoundedCornerShape(12.dp)).background(if (danger) JColors.RedTint else JColors.CardHigh)
            .clickable(onClick = onClick).padding(vertical = 14.dp, horizontal = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(22.dp))
        Text(label, style = JType.Label, color = if (danger) JColors.Red else JColors.Text, maxLines = 1)
    }
}
