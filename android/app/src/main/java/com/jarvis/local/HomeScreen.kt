package com.jarvis.local

import androidx.compose.material3.TextButton
import androidx.compose.material3.AlertDialog
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.StopCircle
import androidx.compose.material.icons.outlined.ChatBubbleOutline
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.PauseCircle
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Security
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import kotlinx.coroutines.delay
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/**
 * Home, laid out as in the approved IRIS Aurora design: the Iris header with this phone's name, a greeting, the PC
 * status card, three quick actions (Ask Iris, Voice, Connect PC), the approval card when the PC is waiting for a
 * decision, and the last conversation. Pause/Resume and Refresh stay as quiet actions at the bottom.
 */
@Composable
internal fun HomeScreen(
    state: HomeState,
    onTalk: () -> Unit,
    onAsk: () -> Unit,
    onLive: () -> Unit,
    onPcScreen: () -> Unit,
    onSetPaused: (Boolean) -> Unit,
    onApprove: (id: String, allow: Boolean) -> Unit,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
    onStopAll: () -> Unit = {},
    route: RoutePlan.Status? = null,
    onRetryRoute: () -> Unit = {},
    onConnect: () -> Unit = {},
    task: TaskView? = null,  // the multi-step task being done on the PC, or one that ended while Home was open
    taskActions: TaskActions = TaskActions(),
    prompts: List<AgentPrompt> = emptyList(),
    onAnswer: (org.json.JSONObject, (SendOutcome) -> Unit) -> Unit = { _, _ -> },
) {
    var confirmPause by remember { mutableStateOf(false) }
    val ready = state as? HomeState.Ready
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        HomeHeader()
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Welcome back", style = JType.HeadlineXl, color = JColors.Text)
                Text(greetingLine(state, route), style = JType.BodyLg, color = JColors.TextMuted)
            }

            // Claude Code or Codex waits for an answer: its choices come first, whichever way the app was opened.
            for (prompt in prompts) key(prompt.id) { PromptCard(prompt, onAnswer) }
            task?.let { key(it.id) { TaskCard(it.id, it, taskActions) } }

            // Not paired yet: pairing is the one thing to do first, so it is the filled action instead of Ask.
            val notPaired = route?.label == "Not paired"
            PcCard(state, route, onRetryRoute, onConnect)

            // One height for the three tiles, however far a label wraps at a large font size.
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                QuickAction("Ask Iris", Icons.Outlined.ChatBubbleOutline, onAsk, Modifier.weight(1f).fillMaxHeight(), primary = !notPaired)
                QuickAction("Voice", Icons.Outlined.Mic, onTalk, Modifier.weight(1f).fillMaxHeight(), iconTint = JColors.Violet)
                QuickAction(if (notPaired) "Pair with PC" else "Connect PC", Icons.Outlined.DesktopWindows, onConnect,
                    Modifier.weight(1f).fillMaxHeight(), primary = notPaired)
            }

            // The live voice call with Iris on the PC (it was reachable from Home before the redesign).
            QuickAction(Branding.LIVE, Icons.Outlined.Call, onLive, Modifier.fillMaxWidth(), iconTint = JColors.Indigo)

            ready?.pending?.let { pending -> ApprovalCard(pending, onApprove) }

            RecentCard(ready)

            // Stop Iris moved to Settings (owner, 2026-12-11).

            if (ready != null) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    // Pausing stops everything on the PC, and this sits in a row of small buttons: a touch meant for "PC screen"
                    // paused Iris more than once. So it asks first, and the two are no longer neighbours. Resuming is one tap.
                    QuietAction(if (ready.paused) "Resume Iris" else "Pause Iris",
                        if (ready.paused) Icons.Outlined.PlayCircle else Icons.Outlined.PauseCircle,
                        { if (ready.paused) onSetPaused(false) else confirmPause = true }, Modifier.weight(1f))
                    QuietAction("Refresh", Icons.Outlined.Refresh, onRefresh, Modifier.weight(1f))
                    QuietAction("PC screen", Icons.Outlined.DesktopWindows, onPcScreen, Modifier.weight(1f))
                }
                if (confirmPause) AlertDialog(
                    onDismissRequest = { confirmPause = false },
                    title = { Text("Pause Iris?") },
                    text = { Text("Iris stops what it is doing on your PC and does nothing until you tap Resume Iris.") },
                    confirmButton = { TextButton({ confirmPause = false; onSetPaused(true) }) { Text("Pause") } },
                    dismissButton = { TextButton({ confirmPause = false }) { Text("Not now") } },
                )
            }
        }
    }
}

/** The Iris eye, "IRIS Local", the full tagline, and this phone's name on the right. */
@Composable
private fun HomeHeader() {
    IrisHeader()
}

private fun greetingLine(state: HomeState, route: RoutePlan.Status? = null): String = when (state) {
    HomeState.Loading -> "Checking your PC…"
    is HomeState.Failed -> when {
        route?.label == "Not paired" -> "This phone isn't paired with a PC yet."
        else -> state.title
    }
    is HomeState.Ready -> when {
        state.busy -> "Iris is working on a request."
        state.paused -> "Iris is paused."
        else -> "Ready on your phone and paired PC."
    }
}

/** "Connected over private link" for Tailscale / tunnel; home Wi-Fi is only ever named as the optional route. */
private fun routeLine(route: RoutePlan.Status?): String? = when {
    route == null -> null
    !route.ok -> route.detail  // the reason, not a second status word
    route.label == "Home Wi-Fi" -> "Connected over home Wi-Fi (optional)"
    else -> "Connected over private link (${route.label})"
}

@Composable
private fun PcCard(state: HomeState, route: RoutePlan.Status?, onRetryRoute: () -> Unit, onConnect: () -> Unit) {
    val failed = state as? HomeState.Failed
    // What to do, not a second status word: the route's own reason when it has one, else the failure's next step.
    // A remembered route must not say "Connected" while the PC is not answering.
    val line = when {
        route != null && !route.ok -> route.detail
        failed != null -> failed.label
        else -> routeLine(route)
    }
    val next = homeNext(state, paired = route?.label != "Not paired")
    val (chip, tone) = when (state) {
        HomeState.Loading -> "Checking" to Tone.Neutral
        is HomeState.Ready -> "Online" to Tone.Ok
        is HomeState.Failed -> (if (state == HomeState.Failed.UNREACHABLE) "Not connected" else "Unavailable") to Tone.Danger
    }
    JCard(
        Modifier.fillMaxWidth().semantics {
            contentDescription = "PC: $chip. ${line ?: ""}"
        },
        padding = PaddingValues(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Icon(Icons.Outlined.DesktopWindows, null, Modifier.size(24.dp), tint = JColors.Cyan)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text("Your PC", style = JType.HeadlineMd, color = JColors.Text)
                line?.let {
                    Text(it, style = JType.BodySm, color = if (route?.ok == false || failed != null) JColors.Red else JColors.TextMuted)
                }
            }
            StatusChip(chip, tone)
        }
        if (state == HomeState.Loading) {
            LinearProgressIndicator(Modifier.fillMaxWidth(), color = JColors.Cyan, trackColor = JColors.CardHigh)
        }
        when (next) {
            HomeNext.NONE -> {}
            HomeNext.PAIR -> PrimaryButton(next.button!!, onConnect, Modifier.fillMaxWidth())
            HomeNext.PAIR_AGAIN -> SecondaryButton(next.button!!, onConnect, Modifier.fillMaxWidth())
            HomeNext.RETRY -> SecondaryButton(next.button!!, onRetryRoute, Modifier.fillMaxWidth())
        }
    }
}

@Composable
private fun QuickAction(
    label: String,
    icon: ImageVector,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    primary: Boolean = false,
    iconTint: Color = JColors.Cyan,
) {
    val shape = RoundedCornerShape(12.dp)
    Surface(
        onClick = onClick, modifier = modifier.heightIn(min = 76.dp), shape = shape,
        color = if (primary) JColors.Cyan else JColors.Card,
        border = BorderStroke(1.dp, if (primary) JColors.Cyan else JColors.Line),
    ) {
        Column(Modifier.fillMaxWidth().heightIn(min = 76.dp).padding(horizontal = 6.dp, vertical = 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            Icon(icon, null, Modifier.size(24.dp), tint = if (primary) JColors.OnCyan else iconTint)
            Spacer(Modifier.height(6.dp))
            Text(label, style = JType.Label, color = if (primary) JColors.OnCyan else JColors.Text,
                textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}

/**
 * The waiting request with Approve and Deny, on Home and inside the chat that waits for it. After a tap both buttons rest and a line says the answer is on its way; the
 * card leaves when the PC's next status no longer has the request. If it is still here after [APPROVAL_WAIT_MS] the
 * buttons come back with a line saying to tap again. The request sent is unchanged: one tap, one answer.
 */
@Composable
internal fun ApprovalCard(pending: HomeApproval, onApprove: (id: String, allow: Boolean) -> Unit) {
    var sent by remember(pending.id) { mutableStateOf<Boolean?>(null) }
    var timedOut by remember(pending.id) { mutableStateOf(false) }
    LaunchedEffect(pending.id, sent) {
        if (sent != null) { delay(APPROVAL_WAIT_MS); sent = null; timedOut = true }
    }
    val answer: (Boolean) -> Unit = { allow -> timedOut = false; sent = allow; onApprove(pending.id, allow) }
    JCard(Modifier.fillMaxWidth(), border = JColors.Cyan, padding = PaddingValues(16.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.Top) {
            Icon(Icons.Outlined.Security, null, Modifier.size(20.dp), tint = JColors.Violet)
            Text(
                pending.title,
                style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.weight(1f),
            )
            Box(Modifier.clip(CircleShape).background(JColors.VioletTint).padding(horizontal = 10.dp, vertical = 4.dp)) {
                Text("Approval", style = JType.Label, color = JColors.Violet, maxLines = 1)
            }
        }
        pending.details?.let { Text(it, style = JType.BodyMd, color = JColors.TextMuted) }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PrimaryButton("Approve", { answer(true) }, Modifier.weight(1f), enabled = sent == null)
            SecondaryButton("Deny", { answer(false) }, Modifier.weight(1f), enabled = sent == null)
        }
        approvalNote(sent, timedOut)?.let {
            Text(it, style = JType.BodySm, color = if (timedOut) JColors.Amber else JColors.TextMuted,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }
    }
}

private const val APPROVAL_WAIT_MS = 10_000L

@Composable
private fun RecentCard(ready: HomeState.Ready?) {
    JCard(Modifier.fillMaxWidth(), padding = PaddingValues(16.dp)) {
        Text("Recent conversation", style = JType.Label, color = JColors.CyanSoft)
        val reply = ready?.lastReply
        if (reply == null) {
            Text("Nothing yet. Ask Iris something to start.", style = JType.BodyMd, color = JColors.TextMuted)
        } else {
            Text(reply, style = JType.BodyLg, color = JColors.Text)
            if (ready.pending != null) {
                Text("Waiting for your approval above.", style = JType.BodySm, color = JColors.TextMuted)
            }
        }
    }
}

/** The emergency stop: a clearly visible red outlined button (usability finding: it was a faint grey link). */
@Composable
private fun StopIrisButton(stopped: Boolean, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Surface(
            onClick = onClick, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp), shape = RoundedCornerShape(12.dp),
            color = JColors.RedTint, border = BorderStroke(1.dp, JColors.Red),
        ) {
            Row(Modifier.fillMaxSize(), horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.StopCircle, null, Modifier.size(22.dp), tint = JColors.Red)
                Spacer(Modifier.width(8.dp))
                Text("Stop Iris", style = JType.Label, color = JColors.Red, maxLines = 1)
            }
        }
        if (stopped) Text("Stopped. Iris is not listening or watching until you start it again.", style = JType.BodySm,
            color = JColors.TextMuted, modifier = Modifier.padding(horizontal = 4.dp))
    }
}

@Composable
private fun QuietAction(label: String, icon: ImageVector, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier.clip(RoundedCornerShape(10.dp)).clickable(role = Role.Button, onClick = onClick).heightIn(min = 48.dp).padding(vertical = 10.dp),
        horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, Modifier.size(18.dp), tint = JColors.TextFaint)
        Spacer(Modifier.width(6.dp))
        Text(label, style = JType.BodySm, color = JColors.TextMuted, maxLines = 2, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f, fill = false))
    }
}
