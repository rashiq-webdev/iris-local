package com.jarvis.local

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.RecordVoiceOver
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp

/** [PcLiveCard] on its own page: where Help and the app's shortcuts for the PC's camera, microphone, sound and Talk lead. */
@Composable
internal fun PcSensesScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    BackHandler { onBack() }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(16.dp)) { PcLiveCard() }
    }
}

/**
 * The one place for what the PC sees, hears and says (owner's request 2026-12-28; it was five screens): four on/off tiles, any
 * number at once. The camera's picture and the PC's own words when it says no appear under them. The streams belong to the app,
 * not to this card: they go on in other tabs and end when the app leaves the foreground (AppShellActivity.onStop).
 */
@Composable
internal fun PcLiveCard(modifier: Modifier = Modifier) {
    val senses = rememberPcSenses()
    val talk = rememberTalkStarter(senses)
    fun set(kind: PcSenseKind, on: Boolean) = when {
        !on -> senses.stop(kind)
        kind == PcSenseKind.TALK -> talk.begin()   // asks for this phone's microphone first
        else -> senses.start(kind)
    }
    JCard(modifier.fillMaxWidth(), padding = PaddingValues(14.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("PC live", style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.weight(1f).semantics { heading() })
            if (senses.anyRunning()) SecondaryButton("All off", { senses.stopAll() }, danger = true)
            else SecondaryButton("PC call", { PcSenseHolder.CALL.forEach { set(it, true) } })
        }
        for (pair in PcSenseKind.entries.chunked(2)) Row(
            Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for (kind in pair) SenseTile(kind, senses.sense(kind), { set(kind, it) }, Modifier.weight(1f).fillMaxHeight())
        }
        val notes = senses.problems() + listOfNotNull(
            "Allow the microphone for ${Branding.ASSISTANT} in Android settings to talk through the PC.".takeIf { talk.denied },
            "The PC's speakers play what this phone's microphone hears.".takeIf { (senses.sense(PcSenseKind.TALK) as? PcTalkStream)?.talking == true },
            senses.echoWarning(),
            "If the PC's speakers are loud, its microphone sends your voice back to you. Lower the PC's volume.".takeIf {
                senses.running(PcSenseKind.MIC) && senses.running(PcSenseKind.TALK) },
        )
        for (note in notes) Text(note, style = JType.BodySm, color = JColors.Amber,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        (senses.sense(PcSenseKind.CAMERA) as? PcCamStream)?.bitmap?.let { b ->
            Image(b.asImageBitmap(), contentDescription = "Live picture from the PC camera", contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxWidth().aspectRatio(b.width.toFloat() / b.height.toFloat()).clip(RoundedCornerShape(8.dp)))
        }
        Text(if (senses.anyRunning()) "The PC shows a notice. Everything stops when you leave the app."
            else "Tap what you need. PC call is camera, microphone and talk together.",
            style = JType.BodySm, color = JColors.TextFaint)
    }
}

private val PcSenseKind.icon: ImageVector
    get() = when (this) {
        PcSenseKind.CAMERA -> Icons.Outlined.Videocam
        PcSenseKind.MIC -> Icons.Outlined.Mic
        PcSenseKind.SOUND -> Icons.Outlined.VolumeUp
        PcSenseKind.TALK -> Icons.Outlined.RecordVoiceOver
    }

@Composable
private fun SenseTile(kind: PcSenseKind, sense: PcSense, onChange: (Boolean) -> Unit, modifier: Modifier) {
    val on = sense.running
    val shape = RoundedCornerShape(10.dp)
    Row(
        modifier.clip(shape).background(if (on) JColors.CyanTint.copy(alpha = 0.16f) else JColors.CardHigh)
            .border(1.dp, if (on) JColors.Cyan else JColors.Line, shape)
            .toggleable(value = on, role = Role.Switch, onValueChange = onChange)
            .semantics(mergeDescendants = true) { contentDescription = kind.title; stateDescription = sense.short() }
            .heightIn(min = 56.dp).padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Icon(kind.icon, contentDescription = null, tint = if (on) JColors.Cyan else JColors.TextMuted, modifier = Modifier.size(22.dp))
        Column(Modifier.weight(1f)) {
            Text(kind.short, style = JType.Label, color = JColors.Text)
            Text(sense.short(), style = JType.BodySm, color = if (on) JColors.Green else JColors.TextMuted)
        }
    }
}
