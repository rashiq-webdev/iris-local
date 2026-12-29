package com.jarvis.local

import androidx.annotation.StringRes
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Surface
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.jarvis.local.SetupGuide.Goal
import com.jarvis.local.SetupGuide.Health
import com.jarvis.local.SetupGuide.Level
import com.jarvis.local.SetupGuide.Step
import com.jarvis.local.companion.FeatureRegistry

/** Every setup string takes the same three names from Branding: assistant, wake phrase, desktop app. */
@Composable
private fun t(@StringRes id: Int): String =
    stringResource(id, Branding.ASSISTANT, Branding.WAKE_PHRASE, Branding.DESKTOP_APP)

@Composable
internal fun SetupRoot(host: SetupHost, addressVersion: Int) {
    Column(Modifier.fillMaxSize().background(JColors.Ground).systemBarsPadding().imePadding()) {  // the keyboard never covers Pair
        if (host.mode == SetupMode.STATUS) {
            StatusScreen(host)
        } else {
            val steps = SetupGuide.steps(host.sdk, host.state.goals, host.pcState, host.state.level)
            val step = host.focus ?: SetupGuide.resumeAt(host.state, steps)
            when (step) {
                Step.WELCOME -> WelcomeStep(host)
                Step.LANGUAGE -> LanguageStep(host)
                Step.GOALS -> GoalsStep(host)
                Step.CONNECT -> ConnectStep(host, addressVersion)
                Step.CONNECTION -> ConnectionStep(host)
                Step.MICROPHONE -> PermissionStep(host, step, R.string.setup_perm_microphone_title,
                    R.string.setup_perm_microphone_why, R.string.setup_perm_microphone_refused, runtime = true)
                Step.PHONE_CONTROL -> PermissionStep(host, step, R.string.setup_perm_phone_control_title,
                    R.string.setup_perm_phone_control_why, R.string.setup_perm_phone_control_refused, runtime = false)
                Step.PC_NOTIFICATIONS -> PermissionStep(host, step, R.string.setup_perm_pc_notifications_title,
                    R.string.setup_perm_pc_notifications_why, R.string.setup_perm_pc_notifications_refused, runtime = false)
                Step.BACKGROUND -> PermissionStep(host, step, R.string.setup_perm_background_title,
                    R.string.setup_perm_background_why, R.string.setup_perm_background_refused, runtime = false)
                Step.COMPANION -> CompanionStep(host)
                Step.NOTIFICATIONS -> PermissionStep(host, step, R.string.setup_notifications_title,
                    R.string.setup_notifications_why, R.string.setup_notifications_refused, runtime = true)
                Step.FIRST_ACTION -> FirstActionStep(host)
                Step.TOUR -> TourStep(host)
                Step.READY -> ReadyStep(host)
            }
        }
    }
}

// --- the frame every step shares ----------------------------------------------------------------------------

@Composable
private fun StepScaffold(
    host: SetupHost,
    step: Step,
    title: String,
    actions: @Composable ColumnScope.() -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    val focused = host.mode == SetupMode.FOCUS
    Column(Modifier.fillMaxSize()) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        IrisCore(28.dp)
        Spacer(Modifier.width(10.dp))
        Text(t(R.string.setup_title), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.weight(1f))
        TextButton(onClick = host::close, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(t(R.string.setup_close), color = JColors.TextMuted, style = JType.Label)
        }
    }
    if (!focused) {
        val number = SetupGuide.stageNumber(step)
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                stringResource(R.string.setup_step_of, number, SetupGuide.STAGE_COUNT),
                style = JType.BodySm, color = JColors.TextMuted,
            )
            LinearProgressIndicator(
                progress = { number / SetupGuide.STAGE_COUNT.toFloat() },
                modifier = Modifier.fillMaxWidth(),
                color = JColors.Cyan, trackColor = JColors.CardHigh,
            )
        }
    }
    Column(
        Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text(title, style = JType.HeadlineLg, color = JColors.Text, modifier = Modifier.semantics { heading() })
        content()
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        actions()
        if (focused || step != Step.WELCOME) {
            TextButton(onClick = { host.back(step) }, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text(t(R.string.setup_back), color = JColors.TextMuted)
            }
        }
    }
    }
}

@Composable
private fun Body(text: String) = Text(text, style = JType.BodyLg, color = JColors.TextMuted)

@Composable
private fun Wide(text: String, enabled: Boolean = true, onClick: () -> Unit) =
    PrimaryButton(text, onClick, Modifier.fillMaxWidth(), enabled)

@Composable
private fun WideSecondary(text: String, enabled: Boolean = true, onClick: () -> Unit) =
    SecondaryButton(text, onClick, Modifier.fillMaxWidth(), enabled)

/** One choice in a list: a radio or a checkbox with a title and a hint; the whole row is the tap target. */
@Composable
private fun ChoiceRow(selected: Boolean, multi: Boolean, title: String, hint: String?, tag: String? = null, onToggle: () -> Unit) {
    JCard(
        Modifier.fillMaxWidth().then(
            if (multi) Modifier.toggleable(selected, role = Role.Checkbox, onValueChange = { onToggle() })
            else Modifier.selectable(selected, role = Role.RadioButton, onClick = onToggle),
        ),
        border = if (selected) JColors.Cyan else JColors.Line,
    ) {
        Row(Modifier.heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
            if (multi) Checkbox(selected, onCheckedChange = null) else RadioButton(selected, onClick = null)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(title, style = JType.HeadlineMd, color = JColors.Text)
                if (hint != null) Text(hint, style = JType.BodySm, color = JColors.TextMuted)
                if (tag != null) StatusChip(tag, Tone.Warn)
            }
        }
    }
}

// --- 1 welcome, 2 language, 3 goals ---------------------------------------------------------------------------

@Composable
private fun WelcomeStep(host: SetupHost) {
    val level = host.state.level
    StepScaffold(
        host, Step.WELCOME, t(R.string.setup_welcome_title),
        actions = {
            Wide(t(R.string.setup_get_started)) { host.advance(Step.WELCOME, skipped = false) }
            TextButton(onClick = host::skipAll, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text(t(R.string.setup_skip_all), color = JColors.TextMuted)
            }
        },
    ) {
        Body(t(R.string.setup_welcome_body))
        Text(t(R.string.setup_level_title), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
        val options = listOf(
            Triple(Level.EASY, R.string.setup_level_easy, R.string.setup_level_easy_hint),
            Triple(Level.STANDARD, R.string.setup_level_standard, R.string.setup_level_standard_hint),
            Triple(Level.ADVANCED, R.string.setup_level_advanced, R.string.setup_level_advanced_hint),
        )
        for ((value, title, hint) in options) {
            ChoiceRow(level == value, multi = false, title = t(title), hint = t(hint)) {
                host.update { SetupGuide.withLevel(it, value) }
            }
        }
    }
}

@Composable
private fun LanguageStep(host: SetupHost) {
    val current = host.state.language
    StepScaffold(
        host, Step.LANGUAGE, t(R.string.setup_language_title),
        actions = { Wide(t(R.string.setup_continue)) { host.advance(Step.LANGUAGE, skipped = false) } },
    ) {
        Body(t(R.string.setup_language_body))
        val options = listOf(
            SetupGuide.LANG_SYSTEM to R.string.setup_language_system,
            "en" to R.string.setup_language_en,
            "ta" to R.string.setup_language_ta,
        )
        for ((tag, label) in options) {
            ChoiceRow(current == tag, multi = false, title = t(label), hint = null) { host.setLanguage(tag) }
        }
        Text(t(R.string.setup_language_note), style = JType.BodySm, color = JColors.TextFaint)
    }
}

private fun goalText(goal: Goal): Pair<Int, Int> = when (goal) {
    Goal.ASK -> R.string.setup_goal_ask to R.string.setup_goal_ask_hint
    Goal.TALK -> R.string.setup_goal_talk to R.string.setup_goal_talk_hint
    Goal.PC_REMOTE -> R.string.setup_goal_pc_remote to R.string.setup_goal_pc_remote_hint
    Goal.PHONE_ALERTS -> R.string.setup_goal_phone_alerts to R.string.setup_goal_phone_alerts_hint
    Goal.PHONE_CONTROL -> R.string.setup_goal_phone_control to R.string.setup_goal_phone_control_hint
    Goal.COMPANION -> R.string.setup_goal_companion to R.string.setup_goal_companion_hint
}

@Composable
private fun GoalsStep(host: SetupHost) {
    val goals = host.state.goals
    StepScaffold(
        host, Step.GOALS, t(R.string.setup_goals_title),
        actions = { Wide(t(R.string.setup_continue)) { host.advance(Step.GOALS, skipped = false) } },
    ) {
        Body(t(R.string.setup_goals_body))
        for (goal in Goal.entries) {
            val (title, hint) = goalText(goal)
            ChoiceRow(
                selected = goal in goals, multi = true, title = t(title), hint = t(hint),
                tag = if (goal.needsPc) t(R.string.setup_goal_needs_pc) else null,
            ) { host.update { SetupGuide.withGoals(it, if (goal in goals) goals - goal else goals + goal) } }
        }
        if (SetupGuide.goalsNeedingPc(goals).isNotEmpty()) {
            Text(t(R.string.setup_goals_pc_note), style = JType.BodySm, color = JColors.TextMuted)
        }
    }
}

// --- 4 connect, 5 connection ------------------------------------------------------------------------------------

@Composable
private fun ConnectStep(host: SetupHost, addressVersion: Int) {
    val paired = host.facts.paired
    val hasAddress = host.hasAddress
    var editing by rememberSaveable(addressVersion) { mutableStateOf(!hasAddress || (host.adding && paired)) }
    var draft by rememberSaveable { mutableStateOf(if (host.adding && paired) "" else host.address) }
    var invalid by rememberSaveable { mutableStateOf(false) }
    var code by rememberSaveable { mutableStateOf("") }
    var working by rememberSaveable { mutableStateOf(false) }
    var message by rememberSaveable { mutableIntStateOf(0) }
    var detail by rememberSaveable { mutableStateOf("") }  // the PC's own sentence, when it says more than ours
    var again by rememberSaveable { mutableStateOf(false) }  // paired, but the owner wants to pair again (the PC removed this phone)
    val saveAddress = {
        if (host.saveAddress(draft)) { invalid = false; editing = false; message = 0 } else invalid = true
    }
    // The certificate here isn't from an authority: the owner compares this check code with the PC's screen first.
    var compare by remember { mutableStateOf<SetupPairing.Outcome?>(null) }
    val pairNow: (String?) -> Unit = { confirmed ->
        working = true
        message = R.string.setup_pair_working
        detail = ""
        host.pair(code, confirmed) { outcome ->
            working = false
            message = SetupPairing.text(outcome)
            detail = outcome.message
            if (outcome.result == SetupPairing.Result.CONFIRM_CERT) compare = outcome
            if (outcome.result == SetupPairing.Result.PAIRED) { code = ""; again = false }
        }
    }
    compare?.let { pending ->
        PairConfirmScreen(
            pc = host.address, checkCode = pending.checkCode,
            onCancel = { compare = null; message = 0 },
            onConfirm = { compare = null; pairNow(pending.fingerprint) },
        )
        return
    }
    StepScaffold(
        host, Step.CONNECT, t(if (host.adding) R.string.setup_add_pc_title else R.string.setup_connect_title),
        actions = {
            when {
                paired && !again && !host.adding -> {
                    Wide(t(R.string.setup_continue)) { host.advance(Step.CONNECT, skipped = false) }
                    WideSecondary(t(R.string.setup_pair_again)) { again = true; message = 0 }
                }
                !editing && hasAddress -> {
                    Wide(t(R.string.setup_connect_pair), enabled = SetupPairing.looksLikeCode(code) && !working) { pairNow(null) }
                    NoPcButton(host)
                }
                else -> {
                    Wide(t(R.string.setup_connect_address_save), enabled = draft.isNotBlank()) { saveAddress() }
                    NoPcButton(host)
                }
            }
        },
    ) {
        Body(t(if (host.adding) R.string.setup_add_pc_body else R.string.setup_connect_body))
        val connecting = !paired || again || host.adding
        if (connecting) {
            TailscaleCard(host)
            JCard(Modifier.fillMaxWidth()) {
                Text(t(R.string.setup_connect_qr_title), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
                ScanFrame(Modifier.align(Alignment.CenterHorizontally))
                Text(t(R.string.setup_connect_qr_body), style = JType.BodyMd, color = JColors.TextMuted)
            }
        }
        if (!connecting) {
            StatusChip(t(R.string.setup_pair_paired), Tone.Ok)
        } else if (editing || !hasAddress) {
            OutlinedTextField(
                value = draft, onValueChange = { draft = it; invalid = false },
                modifier = Modifier.fillMaxWidth(),
                label = { Text(t(R.string.setup_connect_address_label)) },
                supportingText = { Text(if (invalid) t(R.string.setup_connect_address_error) else t(R.string.setup_connect_address_hint)) },
                placeholder = { Text("your-pc.your-network.ts.net") },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                singleLine = true, isError = invalid,
            )
        } else {
            JCard(Modifier.fillMaxWidth()) {
                Text(stringResource(R.string.setup_connect_address_saved, host.address), style = JType.BodyMd, color = JColors.Text)
                TextButton(onClick = { editing = true; draft = host.address }, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text(t(R.string.setup_connect_address_label))
                }
            }
            JCard(Modifier.fillMaxWidth()) {
                Text(t(R.string.setup_connect_code_title), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text(t(R.string.setup_connect_code_body), style = JType.BodyMd, color = JColors.TextMuted)
                OutlinedTextField(
                    value = code, onValueChange = { code = it.filter(Char::isDigit).take(6) },
                    modifier = Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text(t(R.string.setup_connect_code_label)) },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                )
            }
        }
        if (message != 0) {
            // Working: a moving bar (only while the one pairing call runs). A failure: a red mark and full-strength text
            // saying what to do, not the same quiet grey as the hints around it.
            val pairing = message == R.string.setup_pair_working
            val done = message == R.string.setup_pair_paired
            if (pairing) LinearProgressIndicator(Modifier.fillMaxWidth(), color = JColors.Cyan, trackColor = JColors.CardHigh)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.Top) {
                if (!pairing && !done) Icon(Icons.Outlined.ErrorOutline, null, Modifier.size(20.dp), tint = JColors.Red)
                Text(
                    if (message == R.string.setup_pair_refused && detail.isNotBlank()) detail else t(message), style = JType.BodyMd,
                    color = when { done -> JColors.Green; pairing -> JColors.TextMuted; else -> JColors.Text },
                    modifier = Modifier.weight(1f).semantics { liveRegion = LiveRegionMode.Polite },
                )
            }
        }
    }
}

/** Setup: go on without a PC. Adding another PC: go back to the one in use. */
@Composable
private fun NoPcButton(host: SetupHost) {
    if (host.adding) WideSecondary(t(R.string.setup_add_pc_keep)) { host.close() }
    else WideSecondary(t(R.string.setup_connect_none_btn)) { host.continueWithoutPc() }
}

/** Whether Tailscale is ready on this phone, with the button for what is missing. */
@Composable
private fun TailscaleCard(host: SetupHost) {
    JCard(Modifier.fillMaxWidth()) {
        Text(t(R.string.setup_tailscale_title), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
        when (host.tailscale) {
            PhoneTailscale.ON -> StatusChip(t(R.string.setup_tailscale_on), Tone.Ok)
            PhoneTailscale.OFF -> {
                Text(t(R.string.setup_tailscale_off), style = JType.BodyMd, color = JColors.TextMuted)
                WideSecondary(t(R.string.setup_tailscale_open)) { host.openTailscale() }
            }
            PhoneTailscale.MISSING -> {
                Text(t(R.string.setup_tailscale_missing), style = JType.BodyMd, color = JColors.TextMuted)
                WideSecondary(t(R.string.setup_tailscale_get)) { host.openTailscale() }
            }
        }
    }
}

/** For an access Android may refuse to an app from outside a store: how to allow it, and the way there. */
@Composable
private fun RestrictedNote(host: SetupHost, step: Step) {
    if (!SetupGuide.mayBeRestricted(step, host.sdk)) return
    Text(t(R.string.setup_restricted_note), style = JType.BodySm, color = JColors.TextMuted)
    TextButton(onClick = host::openAppInfo, modifier = Modifier.heightIn(min = 48.dp)) { Text(t(R.string.setup_open_app_info)) }
}

/** The scan frame of the pairing design: four cyan corner brackets round a QR glyph. Decorative; the camera app does the scanning. */
@Composable
private fun ScanFrame(modifier: Modifier = Modifier) {
    val cyan = JColors.Cyan
    val ink = JColors.Text
    Box(modifier.size(176.dp).clearAndSetSemantics { }, contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val w = 2.dp.toPx(); val arm = 28.dp.toPx(); val e = size.width; val h = size.height
            fun line(x1: Float, y1: Float, x2: Float, y2: Float) = drawLine(cyan, Offset(x1, y1), Offset(x2, y2), strokeWidth = w)
            val o = w / 2
            line(o, o, arm, o); line(o, o, o, arm)
            line(e - arm, o, e - o, o); line(e - o, o, e - o, arm)
            line(o, h - o, arm, h - o); line(o, h - arm, o, h - o)
            line(e - arm, h - o, e - o, h - o); line(e - o, h - arm, e - o, h - o)
        }
        Box(Modifier.size(128.dp).clip(RoundedCornerShape(4.dp)).background(JColors.Card).border(1.dp, JColors.Line, RoundedCornerShape(4.dp)),
            contentAlignment = Alignment.Center) {
            Canvas(Modifier.size(64.dp)) {
                val u = size.width / 7f
                fun finder(cx: Int, cy: Int) {
                    drawRect(ink, Offset(cx * u, cy * u), Size(3 * u, 3 * u))
                    drawRect(JColors.Card, Offset((cx + 1) * u, (cy + 1) * u), Size(u, u))
                }
                finder(0, 0); finder(4, 0); finder(0, 4)
                for ((x, y) in listOf(4 to 4, 6 to 4, 5 to 5, 4 to 6, 6 to 6)) drawRect(ink, Offset(x * u, y * u), Size(u, u))
            }
            Box(Modifier.padding(horizontal = 8.dp).fillMaxWidth().height(2.dp).background(cyan))
        }
    }
}

/**
 * The check-code comparison: the real check code from the flow, the full warning (in the setup's language), then
 * Cancel / They match. The text scrolls and the two buttons stay on screen, so a large font size or a small phone can
 * never push the decision out of reach. No picture here: the code and the warning come first.
 */
@Composable
private fun PairConfirmScreen(pc: String, checkCode: String, onCancel: () -> Unit, onConfirm: () -> Unit) {
    Column(Modifier.fillMaxSize()) {
        IrisHeader()
        Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(t(R.string.setup_pair_cert_title), style = JType.HeadlineMd.copy(fontSize = 20.sp, lineHeight = 28.sp),
                    color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text(pc, style = JType.BodyMd, color = JColors.TextMuted)
            }
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(8.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Cyan)) {
                Text(checkCode, style = JType.HeadlineXl.copy(fontSize = 32.sp, lineHeight = 40.sp, letterSpacing = 0.1.em), color = JColors.Text,
                    textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().padding(16.dp))
            }
            Text(stringResource(R.string.setup_pair_cert_body, checkCode), style = JType.BodyLg, color = JColors.Text)
        }
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            SecondaryButton(t(R.string.setup_pair_cert_cancel), onCancel, Modifier.weight(1f))
            PrimaryButton(t(R.string.setup_pair_cert_match), onConfirm, Modifier.weight(1f))
        }
    }
}

@Composable
private fun ConnectionStep(host: SetupHost) {
    val paired = host.facts.paired
    var check by rememberSaveable { mutableIntStateOf(0) }  // 0 checking, 1 answers, 2 silent
    var attempt by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(paired, attempt) {
        if (paired) host.checkPc { check = if (it) 1 else 2 }
    }
    StepScaffold(
        host, Step.CONNECTION,
        if (paired) t(R.string.setup_connection_title_paired) else t(R.string.setup_connection_title_none),
        actions = { Wide(t(R.string.setup_continue)) { host.advance(Step.CONNECTION, skipped = false) } },
    ) {
        if (paired) {
            Body(t(R.string.setup_connection_body_paired))
            when (check) {
                0 -> StatusChip(t(R.string.setup_connection_checking), Tone.Neutral)
                1 -> StatusChip(t(R.string.setup_connection_answers), Tone.Ok)
                else -> {
                    StatusChip(t(R.string.setup_connection_silent), Tone.Warn)
                    if (host.tailscale != PhoneTailscale.ON) TailscaleCard(host)
                    WideSecondary(t(R.string.setup_connection_again)) { check = 0; attempt++ }
                }
            }
        } else {
            Body(t(R.string.setup_connection_body_none))
            val works = SetupGuide.phoneOnlyFeatureIds().mapNotNull { FeatureRegistry.get(it)?.title }
            val waitGoals = SetupGuide.goalsNeedingPc(host.state.goals).ifEmpty { listOf(Goal.PC_REMOTE, Goal.PHONE_ALERTS) }
            JCard(Modifier.fillMaxWidth()) {
                Text(t(R.string.setup_connection_works), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
                works.forEach { Text("• $it", style = JType.BodyMd, color = JColors.TextMuted) }
                Text(t(R.string.setup_connection_works_note), style = JType.BodySm, color = JColors.TextFaint)
            }
            JCard(Modifier.fillMaxWidth()) {
                Text(t(R.string.setup_connection_waits), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
                waitGoals.forEach { Text("• " + t(goalText(it).first), style = JType.BodyMd, color = JColors.TextMuted) }
            }
            WideSecondary(t(R.string.setup_connection_get_app)) { host.openDownloadPage() }
        }
    }
}

// --- 6 permissions, 7 companion, 8 notifications (one per screen, the reason first) ----------------------------

@Composable
private fun PermissionStep(
    host: SetupHost, step: Step,
    @StringRes title: Int, @StringRes why: Int, @StringRes refused: Int, runtime: Boolean,
) {
    val granted = step in host.facts.granted
    StepScaffold(
        host, step, t(title),
        actions = {
            when {
                granted -> Wide(t(R.string.setup_continue)) { host.advance(step, skipped = false) }
                runtime -> Wide(t(R.string.setup_allow)) { host.requestRuntimePermission(step) }
                else -> Wide(t(R.string.setup_open_settings)) { host.openAndroidSettings(step) }
            }
            if (!granted) WideSecondary(t(R.string.setup_skip)) { host.advance(step, skipped = true) }
        },
    ) {
        Body(t(why))
        StatusChip(
            if (granted) t(R.string.setup_already_allowed) else t(R.string.setup_not_allowed_yet),
            if (granted) Tone.Ok else Tone.Neutral,
        )
        if (!granted) Text(t(refused), style = JType.BodySm, color = JColors.TextFaint)
        if (!granted) RestrictedNote(host, step)
    }
}

@Composable
private fun CompanionStep(host: SetupHost) {
    val on = Step.COMPANION in host.facts.granted
    StepScaffold(
        host, Step.COMPANION, t(R.string.setup_companion_title),
        actions = {
            if (on) Wide(t(R.string.setup_continue)) { host.advance(Step.COMPANION, skipped = false) }
            else {
                Wide(t(R.string.setup_companion_open)) { host.openCompanion() }
                WideSecondary(t(R.string.setup_skip)) { host.advance(Step.COMPANION, skipped = true) }
            }
        },
    ) {
        Body(t(R.string.setup_companion_why))
        StatusChip(if (on) t(R.string.setup_companion_on) else t(R.string.setup_companion_off), if (on) Tone.Ok else Tone.Neutral)
        if (!on) RestrictedNote(host, Step.COMPANION)
    }
}

// --- 9 first action, 10 tour, 11 ready ------------------------------------------------------------------------

@Composable
private fun FirstActionStep(host: SetupHost) {
    var result by rememberSaveable { mutableStateOf<String?>(null) }
    var failed by rememberSaveable { mutableStateOf(false) }
    val paired = host.facts.paired
    StepScaffold(
        host, Step.FIRST_ACTION, t(R.string.setup_action_title),
        actions = {
            if (result != null || paired) Wide(t(R.string.setup_continue)) { host.advance(Step.FIRST_ACTION, skipped = false) }
            if (result == null) WideSecondary(t(R.string.setup_skip)) { host.advance(Step.FIRST_ACTION, skipped = true) }
        },
    ) {
        if (paired) {
            Body(t(R.string.setup_action_body_pc))
            WideSecondary(t(R.string.setup_action_ask)) { host.openAsk() }
        } else {
            Body(t(R.string.setup_action_body_phone))
            for ((action, label) in listOf("tell_time" to R.string.setup_action_time, "battery" to R.string.setup_action_battery)) {
                WideSecondary(t(label)) {
                    val reply = host.runPhoneAction(action)
                    result = reply
                    failed = reply == null
                }
            }
            result?.let { Text(stringResource(R.string.setup_action_result, Branding.ASSISTANT, it), style = JType.HeadlineMd, color = JColors.Green) }
            if (failed) Text(t(R.string.setup_action_failed), style = JType.BodyMd, color = JColors.TextMuted)
        }
    }
}

private fun tourText(stop: SetupGuide.TourStop): Pair<Int, Int> = when (stop) {
    SetupGuide.TourStop.HOME -> R.string.setup_tour_home_title to R.string.setup_tour_home_body
    SetupGuide.TourStop.ASK -> R.string.setup_tour_ask_title to R.string.setup_tour_ask_body
    SetupGuide.TourStop.DEVICES -> R.string.setup_tour_devices_title to R.string.setup_tour_devices_body
    SetupGuide.TourStop.ACTIVITY -> R.string.setup_tour_activity_title to R.string.setup_tour_activity_body
    SetupGuide.TourStop.SETTINGS -> R.string.setup_tour_settings_title to R.string.setup_tour_settings_body
}

@Composable
private fun TourStep(host: SetupHost) {
    val stops = SetupGuide.tourStops(host.state.level)
    var index by rememberSaveable { mutableIntStateOf(0) }
    val last = index >= stops.lastIndex
    val (title, body) = tourText(stops[index.coerceIn(0, stops.lastIndex)])
    StepScaffold(
        host, Step.TOUR, t(R.string.setup_tour_title),
        actions = {
            if (last) Wide(t(R.string.setup_continue)) { host.advance(Step.TOUR, skipped = false) }
            else {
                Wide(t(R.string.setup_tour_next)) { index++ }
                WideSecondary(t(R.string.setup_skip)) { host.advance(Step.TOUR, skipped = true) }
            }
        },
    ) {
        Text(stringResource(R.string.setup_tour_of, index + 1, stops.size), style = JType.BodySm, color = JColors.TextMuted)
        JCard(Modifier.fillMaxWidth()) {
            Text(t(title), style = JType.HeadlineLg, color = JColors.Cyan, modifier = Modifier.semantics { heading() })
            Text(t(body), style = JType.BodyLg, color = JColors.Text)
        }
    }
}

@Composable
private fun ReadyStep(host: SetupHost) {
    StepScaffold(
        host, Step.READY, t(R.string.setup_ready_title),
        actions = { Wide(t(R.string.setup_ready_open)) { host.advance(Step.READY, skipped = false) } },
    ) { Body(t(R.string.setup_ready_body)) }
}

// --- setup status and recovery (Settings) -----------------------------------------------------------------------

@StringRes
private fun rowTitle(step: Step): Int = when (step) {
    Step.CONNECT -> R.string.setup_status_connect
    Step.MICROPHONE -> R.string.setup_perm_microphone_title
    Step.PHONE_CONTROL -> R.string.setup_perm_phone_control_title
    Step.PC_NOTIFICATIONS -> R.string.setup_perm_pc_notifications_title
    Step.BACKGROUND -> R.string.setup_perm_background_title
    Step.COMPANION -> R.string.setup_companion_title
    Step.NOTIFICATIONS -> R.string.setup_notifications_title
    else -> R.string.setup_title
}

@Composable
private fun StatusScreen(host: SetupHost) {
    val items = SetupGuide.status(host.state, host.facts, host.sdk)
    val attention = SetupGuide.needsAttention(items)
    Column(Modifier.fillMaxSize()) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        IrisCore(28.dp)
        Spacer(Modifier.width(10.dp))
        Text(stringResource(R.string.setup_status_title, Branding.ASSISTANT), style = JType.HeadlineMd, color = JColors.Text,
            modifier = Modifier.weight(1f).semantics { heading() })
        TextButton(onClick = host::close, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(t(R.string.setup_close), color = JColors.TextMuted, style = JType.Label)
        }
    }
    Column(
        Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Body(t(R.string.setup_status_intro))
        StatusChip(
            if (attention) t(R.string.setup_status_attention) else t(R.string.setup_status_ok),
            if (attention) Tone.Warn else Tone.Ok,
        )
        // Language is a choice, not a permission: always one tap away.
        JCard(Modifier.fillMaxWidth().clickable(onClickLabel = t(R.string.setup_status_fix)) { host.fix(Step.LANGUAGE) }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(t(R.string.setup_status_language), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.weight(1f))
                Text(languageName(host.state.language), style = JType.BodyMd, color = JColors.TextMuted)
            }
        }
        for (item in items) StatusRow(host, item)
        if (!host.state.done) Wide(t(R.string.setup_status_resume)) { host.resume() }
        WideSecondary(t(R.string.setup_status_replay_tour)) { host.replayTour() }
        WideSecondary(t(R.string.setup_status_run_again)) { host.runAgain() }
    }
    }
}

@Composable
private fun languageName(tag: String): String = when (tag) {
    "en" -> t(R.string.setup_language_en)
    "ta" -> t(R.string.setup_language_ta)
    else -> t(R.string.setup_language_system)
}

@Composable
private fun StatusRow(host: SetupHost, item: SetupGuide.Item) {
    val (label, tone) = when (item.health) {
        Health.DONE -> t(R.string.setup_health_done) to Tone.Ok
        Health.TODO -> t(R.string.setup_health_todo) to Tone.Warn
        Health.SKIPPED -> t(R.string.setup_health_skipped) to Tone.Neutral
        Health.NEEDS_PC -> t(R.string.setup_health_needs_pc) to Tone.Neutral
        Health.OFF -> t(R.string.setup_health_off) to Tone.Neutral
    }
    val detail = if (item.step == Step.CONNECT) when {
        item.health == Health.DONE -> t(R.string.setup_status_connect_paired)
        item.health == Health.SKIPPED -> t(R.string.setup_status_connect_none)
        else -> t(R.string.setup_status_connect_todo)
    } else null
    JCard(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(t(rowTitle(item.step)), style = JType.HeadlineMd, color = JColors.Text)
                if (detail != null) Text(detail, style = JType.BodySm, color = JColors.TextMuted)
            }
            StatusChip(label, tone)
        }
        // Recovery: whatever is not on can be set up again, one step, without running everything.
        if (item.health != Health.DONE) {
            val target = if (item.health == Health.NEEDS_PC) Step.CONNECT else item.step
            SecondaryButton(t(R.string.setup_status_fix), { host.fix(target) }, Modifier.fillMaxWidth())
        } else if (item.step != Step.CONNECT) {
            TextButton(onClick = { host.openAndroidSettings(item.step) }, modifier = Modifier.heightIn(min = 48.dp)) {
                Text(t(R.string.setup_status_open_android))
            }
        }
    }
}

/** The PC address field Settings and This phone share (it lived in the old setup screen). */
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
        supportingText = if (invalid) ({ Text("That isn't an https address ${Branding.ASSISTANT} can use.") }) else null,
    )
}
