package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Keyboard
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.PauseCircle
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.Podcasts
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Security
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp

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
    route: RoutePlan.Status? = null,
    onRetryRoute: () -> Unit = {},
) {
    val ready = state as? HomeState.Ready
    Column(
        modifier = modifier.fillMaxSize().background(JColors.Ground)
            .verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ScreenHeader("Home") {
            when (state) {
                HomeState.Loading -> StatusChip("Checking PC", Tone.Neutral)
                is HomeState.Ready -> StatusChip("PC online", Tone.Ok)
                is HomeState.Failed -> StatusChip(
                    if (state == HomeState.Failed.UNREACHABLE) "PC unreachable" else "Status unavailable",
                    Tone.Danger,
                )
            }
        }

        HomeStatusCard(state, onTalk, onAsk)
        route?.let { RouteLine(it, onRetryRoute) }

        val actions = listOf(
            HomeAction("PC screen", Icons.Outlined.DesktopWindows, onPcScreen),
            HomeAction(Branding.LIVE, Icons.Outlined.Podcasts, onLive, detail = "Preview"),
            HomeAction(
                if (state is HomeState.Failed) "Retry" else "Refresh",
                Icons.Outlined.Refresh,
                onRefresh,
                enabled = state != HomeState.Loading,
            ),
            HomeAction(
                if (ready?.paused == true) "Resume" else "Pause",
                if (ready?.paused == true) Icons.Outlined.PlayCircle else Icons.Outlined.PauseCircle,
                onClick = { ready?.let { onSetPaused(!it.paused) } },
                enabled = ready != null,
            ),
        )
        HomeQuickActions(actions)

        ready?.pending?.let { pending ->
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                SectionLabel("Needs your OK")
                JCard(Modifier.fillMaxWidth()) {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Outlined.Security, null, Modifier.size(20.dp), tint = JColors.Cyan)
                        Text(
                            pending.summary ?: "${Branding.ASSISTANT} needs your permission to continue.",
                            style = JType.BodyLg,
                            color = JColors.Text,
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        PrimaryButton("Allow", onClick = { onApprove(pending.id, true) })
                        SecondaryButton("Deny", onClick = { onApprove(pending.id, false) }, danger = true)
                    }
                }
            }
        }

        if (ready != null && (ready.lastReply != null || ready.pending == null)) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                SectionLabel("Recent")
                JCard(Modifier.fillMaxWidth()) {
                    if (ready.lastReply == null) {
                        Text(
                            "No pending approvals or recent replies",
                            style = JType.BodySm,
                            color = JColors.TextMuted,
                        )
                    } else {
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            HomeIconWell(Icons.Outlined.History)
                            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(ready.lastReply, style = JType.BodyMd, color = JColors.Text)
                                Text("Last reply", style = JType.Section, color = JColors.TextFaint)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HomeStatusCard(state: HomeState, onTalk: () -> Unit, onAsk: () -> Unit) {
    JCard(Modifier.fillMaxWidth(), padding = PaddingValues(20.dp)) {
        when (state) {
            HomeState.Loading -> {
                Text("Checking PC status…", style = JType.HeadlineMd, color = JColors.Text)
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth(),
                    color = JColors.Cyan,
                    trackColor = JColors.CardHigh,
                )
            }
            is HomeState.Failed -> Text(state.label, style = JType.HeadlineMd, color = JColors.Red)
            is HomeState.Ready -> {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.Top,
                ) {
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        val headline = when {
                            state.busy -> "${Branding.ASSISTANT} is busy"
                            state.paused -> "${Branding.ASSISTANT} is idle"
                            else -> "${Branding.ASSISTANT} is ready"
                        }
                        Text(headline, style = JType.HeadlineLg, color = JColors.Text)
                        StatusChip(
                            if (state.paused) "Paused" else "Running",
                            if (state.paused) Tone.Warn else Tone.Neutral,
                        )
                    }
                    JarvisCore(size = 40.dp, active = !state.paused)
                }
                if (state.busy) {
                    state.request?.let { Text(it, style = JType.BodyMd, color = JColors.Text) }
                }
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        if (state.cloudOn) "Cloud brain: ${state.cloudLabel ?: "On"}" else "Cloud brain off",
                        style = JType.BodySm,
                        color = JColors.TextMuted,
                    )
                    Text(
                        "Permission mode: ${state.permissionMode ?: "Unknown"}",
                        style = JType.BodySm,
                        color = JColors.TextMuted,
                    )
                }
            }
        }

        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PrimaryButton("Talk", onTalk, Modifier.weight(1f)) {
                Icon(Icons.Outlined.Mic, null, Modifier.size(20.dp))
            }
            SecondaryButton(
                "Type",
                onAsk,
                Modifier.weight(1f).semantics { contentDescription = "Ask" },
            ) {
                Icon(Icons.Outlined.Keyboard, null, Modifier.size(18.dp))
            }
        }
    }
}

private data class HomeAction(
    val label: String,
    val icon: ImageVector,
    val onClick: () -> Unit,
    val enabled: Boolean = true,
    val detail: String? = null,
)

@Composable
private fun HomeQuickActions(actions: List<HomeAction>) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        SectionLabel("Quick actions")
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val columns = if (maxWidth / LocalDensity.current.fontScale >= 296.dp) 4 else 2
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                for (group in actions.chunked(columns)) {
                    Row(
                        modifier = Modifier.fillMaxWidth().height(IntrinsicSize.Min),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        for (action in group) {
                            val shape = RoundedCornerShape(12.dp)
                            val description = action.detail?.let { "${action.label} (${it.lowercase()})" }
                            JCard(
                                modifier = Modifier.weight(1f).fillMaxHeight().clip(shape)
                                    .clickable(enabled = action.enabled, role = Role.Button, onClick = action.onClick)
                                    .semantics {
                                        if (description != null) contentDescription = description
                                    },
                                padding = PaddingValues(horizontal = 4.dp, vertical = 12.dp),
                            ) {
                                Column(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalAlignment = Alignment.CenterHorizontally,
                                    verticalArrangement = Arrangement.spacedBy(6.dp),
                                ) {
                                    HomeIconWell(action.icon, action.enabled)
                                    Text(
                                        action.label,
                                        style = JType.Label,
                                        color = if (action.enabled) JColors.Text else JColors.TextFaint,
                                        textAlign = TextAlign.Center,
                                    )
                                    action.detail?.let {
                                        Text(it, style = JType.Section, color = JColors.TextFaint)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HomeIconWell(icon: ImageVector, enabled: Boolean = true) {
    Box(
        modifier = Modifier.size(36.dp).background(JColors.CardHigh, RoundedCornerShape(8.dp)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            icon,
            contentDescription = null,
            modifier = Modifier.size(20.dp),
            tint = if (enabled) JColors.TextMuted else JColors.TextFaint,
        )
    }
}

/** Which way the phone reaches the PC, so a failure can be told apart (Home Wi-Fi, Tunnel, Tailscale, Offline), with a retry. */
@Composable
private fun RouteLine(route: RoutePlan.Status, onRetry: () -> Unit) {
    JCard(Modifier.fillMaxWidth().semantics { contentDescription = "Connection to the PC: ${route.label}. ${route.detail}" }) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text("Connection: ${route.label}", style = JType.BodyLg, color = if (route.ok) JColors.Text else JColors.Red)
                Text(route.detail, style = JType.BodySm, color = JColors.TextMuted)
            }
            if (route.label != "Not paired") SecondaryButton("Retry now", onClick = onRetry)
        }
    }
}
