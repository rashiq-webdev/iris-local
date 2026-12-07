package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import java.util.Locale

internal val HomeState.pcOffline: Boolean
    get() = this == HomeState.Failed.UNREACHABLE

@Composable
internal fun AiScreen(
    state: AiState,
    onSend: (String) -> Unit,
    onTalk: () -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
    pcOffline: Boolean = false,
    onOpenHub: (() -> Unit)? = null,
) {
    var draft by rememberSaveable { mutableStateOf("") }
    val listState = rememberLazyListState()

    LaunchedEffect(state.messages) {
        if (state.messages.isNotEmpty()) listState.scrollToItem(state.messages.lastIndex)
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(JColors.Ground)
            .imePadding()
            .padding(horizontal = 16.dp)
            .padding(bottom = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ScreenHeader(title = "AI", trailing = onOpenHub?.let { open ->
            {
                // The PC's local models (AI Hub, 2026-12-02).
                SecondaryButton("AI Hub", onClick = open, icon = {
                    Icon(Icons.Outlined.Memory, contentDescription = null,
                        modifier = Modifier.size(18.dp))
                })
            }
        })

        if (pcOffline) {
            Text(
                "PC offline. You can keep writing while ${Branding.ASSISTANT} reconnects.",
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                style = JType.BodySm,
                color = JColors.Red,
            )
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            state = listState,
            verticalArrangement = Arrangement.spacedBy(12.dp, Alignment.Bottom),
        ) {
            if (state.messages.isEmpty()) {
                item {
                    Text("No messages yet", style = JType.BodyMd, color = JColors.TextMuted)
                }
            }
            items(state.messages) { message -> AiBubble(message) }
        }

        if (state.sending) {
            LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth(),
                color = JColors.Cyan,
                trackColor = JColors.CardHigh,
            )
        }

        state.error?.let { error ->
            JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        error,
                        modifier = Modifier.weight(1f).semantics { liveRegion = LiveRegionMode.Polite },
                        style = JType.BodyMd,
                        color = JColors.Red,
                    )
                    if (state.retryText != null) {
                        SecondaryButton(text = "Retry", onClick = onRetry, enabled = !pcOffline)
                    }
                }
            }
        }

        AiComposer(
            draft = draft,
            onDraftChange = { draft = it },
            sending = state.sending,
            canSend = !pcOffline && !state.sending && draft.isNotBlank(),
            onTalk = onTalk,
            onSend = {
                val text = draft.trim()
                draft = ""
                onSend(text)
            },
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AiBubble(message: AiMessage) {
    when (message) {
        is AiMessage.User -> {
            Box(
                modifier = Modifier.fillMaxWidth().padding(start = 40.dp),
                contentAlignment = Alignment.TopEnd,
            ) {
                Column(
                    modifier = Modifier
                        .background(
                            JColors.CardHigh,
                            RoundedCornerShape(topStart = 12.dp, topEnd = 0.dp, bottomEnd = 12.dp, bottomStart = 12.dp),
                        )
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text("You", style = JType.Label, color = JColors.TextMuted)
                    Text(message.text, style = JType.BodyMd, color = JColors.Text)
                }
            }
        }

        is AiMessage.Jarvis -> {
            JCard(
                modifier = Modifier.fillMaxWidth().padding(end = 12.dp),
                padding = PaddingValues(14.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    JarvisCore(size = 24.dp)
                    Text(Branding.ASSISTANT, style = JType.Label, color = JColors.CyanSoft)
                }
                Text(message.text, style = JType.BodyMd, color = JColors.Text)

                val elapsed = message.seconds?.let { String.format(Locale.getDefault(), "%.2f s", it) }
                val metadata = listOfNotNull(message.brainLabel, elapsed).joinToString(" · ")
                if (metadata.isNotEmpty()) {
                    Text(metadata, style = JType.Section, color = JColors.TextFaint)
                }
                if (message.tools.isNotEmpty()) {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        message.tools.forEach { tool ->
                            Text(
                                tool,
                                modifier = Modifier
                                    .background(JColors.CardHigh, RoundedCornerShape(4.dp))
                                    .padding(horizontal = 8.dp, vertical = 4.dp),
                                style = JType.Section,
                                color = JColors.TextMuted,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun AiComposer(
    draft: String,
    onDraftChange: (String) -> Unit,
    sending: Boolean,
    canSend: Boolean,
    onTalk: () -> Unit,
    onSend: () -> Unit,
) {
    JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(6.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            IconButton(onClick = onTalk, enabled = !sending, modifier = Modifier.size(48.dp)) {
                Icon(
                    Icons.Outlined.Mic,
                    contentDescription = "Talk",
                    tint = if (sending) JColors.TextFaint else JColors.TextMuted,
                )
            }

            BasicTextField(
                value = draft,
                onValueChange = onDraftChange,
                modifier = Modifier.weight(1f).semantics { contentDescription = "Message" },
                textStyle = JType.BodyMd.copy(color = JColors.Text),
                cursorBrush = SolidColor(JColors.Cyan),
                maxLines = 4,
                decorationBox = { innerTextField ->
                    Box(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 14.dp),
                        contentAlignment = Alignment.CenterStart,
                    ) {
                        if (draft.isEmpty()) {
                            Text("Message ${Branding.ASSISTANT}…", style = JType.BodyMd, color = JColors.TextFaint)
                        }
                        innerTextField()
                    }
                },
            )

            IconButton(
                onClick = onSend,
                enabled = canSend,
                modifier = Modifier
                    .size(48.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(if (canSend) JColors.Cyan else JColors.CardHighest),
            ) {
                Icon(
                    Icons.Outlined.ArrowUpward,
                    contentDescription = if (sending) "Sending…" else "Send",
                    tint = if (canSend) JColors.OnCyan else JColors.TextFaint,
                )
            }
        }
    }
}
