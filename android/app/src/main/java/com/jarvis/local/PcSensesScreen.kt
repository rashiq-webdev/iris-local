package com.jarvis.local

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/**
 * PC live senses: one PC call (camera, microphone and Talk through PC together, like a video call). The four streams also have their
 * own screens from PC tools. Everything stops when the app leaves the foreground (see AppShellActivity.onStop).
 */
@Composable
internal fun PcSensesScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val senses = rememberPcSenses()
    val talk = rememberTalkStarter(senses)
    BackHandler { onBack() }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column {
                Text("PC live senses", style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text("A video-call style session with your PC. Each part needs its own switch on at the PC, and the call ends when you leave the app.",
                    style = JType.BodyMd, color = JColors.TextMuted)
            }
            PcCallCard(senses, onStart = {
                senses.start(PcSenseKind.CAMERA); senses.start(PcSenseKind.MIC); talk.begin()
            })
        }
    }
}

/** One button for a video-call style session with the PC: its camera on screen, its microphone in your ear, your voice out of its speakers. */
@Composable
private fun PcCallCard(senses: PcSenseHolder, onStart: () -> Unit) {
    val camera = senses.sense(PcSenseKind.CAMERA) as? PcCamStream
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Cyan)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("PC call", style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
            Text("Starts the PC camera, the PC microphone and Talk through PC together, like a video call. The PC shows a notice, and its speakers play what this phone's microphone hears.",
                style = JType.BodyMd, color = JColors.TextMuted)
            if (senses.callRunning()) SecondaryButton("End PC call", { senses.stopCall() }, Modifier.fillMaxWidth(), danger = true)
            else PrimaryButton("Start PC call", onStart, Modifier.fillMaxWidth())
            camera?.bitmap?.let { b ->
                androidx.compose.foundation.Image(b.asImageBitmap(), contentDescription = null, contentScale = androidx.compose.ui.layout.ContentScale.Fit,
                    modifier = Modifier.fillMaxWidth().aspectRatio(b.width.toFloat() / b.height.toFloat())
                        .semantics { contentDescription = "Live picture from the PC camera" })
            }
            for (kind in PcSenseHolder.CALL) {
                val s = senses.sense(kind)
                Text("${kind.title}: ${s.status}", style = JType.BodySm, color = if (s.running) JColors.Green else JColors.TextMuted)
                s.ended?.takeIf { !s.running }?.let { Text(it, style = JType.BodySm, color = JColors.Amber) }
            }
            if (senses.running(PcSenseKind.MIC) && senses.running(PcSenseKind.TALK))
                Text("If the PC's speakers are loud, its microphone will pick your voice up and send it back to you. Lower the PC volume or use headphones on the PC.",
                    style = JType.BodySm, color = JColors.Amber)
        }
    }
}
