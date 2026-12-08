package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.jarvis.local.WakeTestSession.Phase

@Composable
internal fun WakeTestScreen(
    ui: WakeTestUi,
    onBack: () -> Unit,
    onAllowMic: () -> Unit,
    onStartRound: (WakeTestRound) -> Unit,
    onStartListen: () -> Unit,
    onStop: () -> Unit,
    onCopy: () -> Unit,
    onClear: () -> Unit,
) {
    JarvisTheme {
        Column(
            Modifier.fillMaxSize().background(JColors.Ground).verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            ScreenHeader("Wake word check", subtitle = "Hey Iris, checked with your own voice") {
                SecondaryButton("Back", onClick = onBack)
            }
            JCard(border = JColors.Amber) {
                StatusChip("Self-check, small sample", Tone.Warn)
                Text(
                    "A quick way to see how this phone hears \"${Branding.WAKE_PHRASE}\" from you. It listens only while this screen is " +
                        "open and in front, keeps no recording and sends no audio anywhere. The counts are a small sample, " +
                        "not a guarantee. The normal ${Branding.WAKE_PHRASE} listener is not paused: it keeps running as usual.\n" +
                        "Model: ${ui.modelSha?.let { "sha256 ${it.take(16)}..." } ?: "unknown"}",
                    style = JType.BodySm, color = JColors.TextMuted,
                )
            }

            when {
                !ui.modelOk -> Notice(HeyIrisModel.NEEDS_MODEL + " The check cannot run in this build.", Tone.Danger)
                !ui.micAllowed -> JCard {
                    Text("The test needs the microphone, only while this screen is open.", style = JType.BodyMd, color = JColors.Text)
                    PrimaryButton("Allow microphone", onAllowMic)
                }
                ui.problem != null -> Notice(ui.problem, Tone.Danger)
            }
            ui.notice?.let { Notice(it, Tone.Info) }

            Meters(ui)
            Controls(ui, onStartRound, onStartListen, onStop)
            ResultsCard(ui, onCopy, onClear)
            Licences(ui.licence)
        }
    }
}

@Composable
private fun Notice(text: String, tone: Tone) {
    JCard { StatusChip(text, tone, dot = false) }
}

@Composable
private fun Meters(ui: WakeTestUi) {
    JCard {
        SectionLabel("Live meters")
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("Hey Iris score  ${"%.2f".format(ui.score)}  (peak 2 s: ${"%.2f".format(ui.peakScore)})", style = JType.BodySm, color = JColors.Text)
            if (ui.triggerFlash) StatusChip("Triggered", Tone.Ok)
        }
        LinearProgressIndicator(
            progress = { ui.score.coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth(),
            color = if (ui.score >= HeyIrisModel.THRESHOLD) JColors.Green else JColors.Cyan, trackColor = JColors.CardHigh,
        )
        Text("Triggers at ${HeyIrisModel.THRESHOLD} or more, then waits ${HeyIrisModel.COOLDOWN_MS / 1000} s.", style = JType.BodySm, color = JColors.TextFaint)
        Text("Microphone level", style = JType.BodySm, color = JColors.Text)
        LinearProgressIndicator(
            progress = { ui.level }, modifier = Modifier.fillMaxWidth(), color = JColors.CyanSoft, trackColor = JColors.CardHigh,
        )
        Text(
            if (ui.listening && ui.level < 0.02f) "No signal. If this stays flat, pause the normal listener in the app and try again."
            else if (ui.listening) "Listening" else "Not listening",
            style = JType.BodySm, color = JColors.TextFaint,
        )
    }
}

@Composable
private fun Controls(ui: WakeTestUi, onStartRound: (WakeTestRound) -> Unit, onStartListen: () -> Unit, onStop: () -> Unit) {
    val running = ui.phase == Phase.GET_READY || ui.phase == Phase.WINDOW || ui.phase == Phase.LISTENING
    val ready = ui.listening && ui.modelOk && ui.micAllowed && ui.problem == null
    JCard {
        SectionLabel("Guided session (${WakeTestRules.ATTEMPTS_PER_ROUND} prompts per round)")
        when (ui.phase) {
            Phase.GET_READY -> {
                Text("Attempt ${ui.attempt} of ${WakeTestRules.ATTEMPTS_PER_ROUND}  (${ui.round?.label})", style = JType.Label, color = JColors.TextMuted)
                Text("Get ready", style = JType.HeadlineLg, color = JColors.TextMuted)
            }
            Phase.WINDOW -> {
                Text("Attempt ${ui.attempt} of ${WakeTestRules.ATTEMPTS_PER_ROUND}  (${ui.round?.label})", style = JType.Label, color = JColors.TextMuted)
                Text("Say Hey Iris now", style = JType.HeadlineLg, color = JColors.Cyan)
                Text("${"%.1f".format(ui.remainingMs / 1000.0)} s left", style = JType.BodySm, color = JColors.TextFaint)
            }
            Phase.LISTENING -> {
                Text("Listening only: say nothing about Hey Iris, carry on as usual", style = JType.BodyMd, color = JColors.Text)
                Text("${WakeTestResults.duration(ui.remainingMs)} left, false triggers so far: ${ui.falseTriggers}", style = JType.BodySm, color = JColors.TextFaint)
            }
            else -> Text(
                "Each round: ${WakeTestRules.ATTEMPTS_PER_ROUND} prompts, a short rest, then a ${WakeTestRules.WINDOW_MS / 1000} s window " +
                    "to say \"Hey Iris\". Round 1 in a normal room, round 2 with TV or music on. You can leave the screen between rounds.",
                style = JType.BodySm, color = JColors.TextMuted,
            )
        }
        if (running && ui.phase != Phase.LISTENING) {
            Text("So far: caught ${ui.caught}, missed ${ui.missed}, no signal ${ui.noAudio}", style = JType.BodySm, color = JColors.Text)
        }
        if (running) {
            SecondaryButton("Stop", onStop, Modifier.fillMaxWidth(), danger = true)
        } else {
            for (round in WakeTestRound.values()) {
                PrimaryButton("Start round: ${round.label}", { onStartRound(round) }, Modifier.fillMaxWidth(), enabled = ready)
            }
        }
        SectionLabel("Listen only (5 minutes, no prompts)")
        Text("Counts false triggers while you do normal things in the room. Keep the screen open.", style = JType.BodySm, color = JColors.TextMuted)
        if (!running) SecondaryButton("Start listen-only pass", onStartListen, Modifier.fillMaxWidth(), enabled = ready)
    }
}

@Composable
private fun ResultsCard(ui: WakeTestUi, onCopy: () -> Unit, onClear: () -> Unit) {
    val results = ui.results
    JCard {
        SectionLabel("Results")
        if (results.isEmpty) {
            Text("Nothing measured yet.", style = JType.BodySm, color = JColors.TextMuted)
            return@JCard
        }
        for (round in WakeTestRound.values()) {
            val r = results.rounds[round]
            if (r == null) {
                Text("${round.label}: not done", style = JType.BodyMd, color = JColors.TextFaint)
                continue
            }
            Text("${round.label}: caught ${r.caught} of ${r.attempts.size}", style = JType.BodyLg, color = JColors.Text)
            Text(
                "Missed ${r.missed}, no signal ${r.noAudio}, stray triggers ${r.stray}. Latency from window start: median " +
                    "${WakeTestResults.ms(r.medianFromWindowMs)}, worst ${WakeTestResults.ms(r.worstFromWindowMs)} (includes your reaction " +
                    "and saying the phrase). After phrase end (estimate): median ${WakeTestResults.ms(r.medianAfterPhraseMs)}, " +
                    "worst ${WakeTestResults.ms(r.worstAfterPhraseMs)}.",
                style = JType.BodySm, color = JColors.TextMuted,
            )
        }
        results.listen?.let {
            Text("Listen only: ${it.falseTriggers} false triggers in ${WakeTestResults.duration(it.elapsedMs)}" +
                (if (it.completed) "" else " (stopped early)"), style = JType.BodyLg, color = JColors.Text)
        }
        SectionLabel("Against your thresholds (indicative, small sample)")
        for (v in results.verdicts()) {
            val tone = when (v.status) { VerdictStatus.PASS -> Tone.Ok; VerdictStatus.FAIL -> Tone.Danger; VerdictStatus.NOT_RUN -> Tone.Neutral }
            StatusChip("${v.status.name.replace('_', ' ')}: ${v.name}", tone)
            Text(v.detail, style = JType.BodySm, color = JColors.TextMuted)
        }
        Text("Timing resolution is about 180 ms. This is a small sample: it is not proof that Hey Iris works.", style = JType.BodySm, color = JColors.TextFaint)
        PrimaryButton("Copy results", onCopy, Modifier.fillMaxWidth())
        SecondaryButton("Clear results", onClear, Modifier.fillMaxWidth(), danger = true)
    }
}

@Composable
private fun Licences(text: String) {
    if (text.isBlank()) return
    JCard {
        SectionLabel("Licences")
        Text(text, style = JType.BodySm, color = JColors.TextFaint)
    }
}
