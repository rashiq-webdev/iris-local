package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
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
    onHistory: (() -> Unit)? = null,
) {
    var draft by rememberSaveable { mutableStateOf("") }
    var notSent by remember { mutableStateOf(false) }
    val listState = rememberLazyListState()

    LaunchedEffect(state.messages) {
        if (state.messages.isNotEmpty()) listState.scrollToItem(state.messages.lastIndex)
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(JColors.Ground)
            .imePadding(),
    ) {
        AiHeader()

        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Ask ${Branding.ASSISTANT}", style = JType.HeadlineLg.copy(fontSize = 20.sp, lineHeight = 28.sp),
                color = JColors.Text, maxLines = 1, modifier = Modifier.weight(1f))
            onOpenHub?.let { open ->
                // The PC's local models (AI Hub, 2026-12-02).
                Row(
                    Modifier
                        .clip(CircleShape)
                        .background(JColors.Card)
                        .border(1.dp, JColors.Line, CircleShape)
                        .clickable(role = Role.Button, onClick = open)
                        .heightIn(min = 48.dp)
                        .padding(horizontal = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(Icons.Outlined.Memory, contentDescription = null, tint = JColors.CyanSoft,
                        modifier = Modifier.size(18.dp))
                    Text("AI Hub", style = JType.Label, color = JColors.Text, maxLines = 1)
                }
            }
        }

        if (!pcOffline && notSent) notSent = false
        if (pcOffline) {
            Text(
                if (notSent) "Not sent. ${Branding.ASSISTANT} can't reach your PC. Your message is still in the box: tap Send again once the PC is connected."
                else "Can't reach your PC, so ${Branding.ASSISTANT} can't answer yet. You can write now; Send needs the PC.",
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)
                    .semantics { liveRegion = LiveRegionMode.Polite },
                style = JType.BodySm,
                color = JColors.Red,
            )
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            state = listState,
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 4.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.Bottom),
        ) {
            if (state.messages.isEmpty()) {
                item {
                    Box(Modifier.fillParentMaxHeight(), contentAlignment = Alignment.Center) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("No messages yet. Try one of these:", style = JType.BodyMd, color = JColors.TextMuted)
                            for (example in listOf("What can you do?", "Remind me in 30 minutes to stand up", "What is on my PC screen right now?")) {
                                SecondaryButton(example, { draft = example })
                            }
                            if (onHistory != null) SecondaryButton("Chat history", onHistory)
                        }
                    }
                }
            }
            items(state.messages) { message -> AiBubble(message) }
        }

        if (state.sending) {
            LinearProgressIndicator(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                color = JColors.Cyan,
                trackColor = JColors.CardHigh,
            )
        }

        state.error?.let { error ->
            JCard(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                padding = PaddingValues(12.dp)) {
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

        HorizontalDivider(color = JColors.Line)
        AiComposer(
            draft = draft,
            onDraftChange = { draft = it },
            sending = state.sending,
            canSend = !state.sending && draft.isNotBlank(),
            onTalk = onTalk,
            onSend = {
                if (pcOffline) {
                    notSent = true  // keep the draft; say why nothing was sent
                } else {
                    val text = draft.trim()
                    draft = ""
                    onSend(text)
                }
            },
        )
    }
}

/** Same header as Home: the Iris eye, "IRIS Local", the full tagline, this phone's name, and a hairline. */
@Composable
private fun AiHeader() {
    IrisHeader()
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AiBubble(message: AiMessage) {
    when (message) {
        is AiMessage.User -> {
            JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(16.dp)) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("You \u00b7 ${android.os.Build.MODEL}", style = JType.Section, color = JColors.CyanSoft,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(message.text, style = JType.BodyLg, color = JColors.Text)
                }
            }
        }

        is AiMessage.Jarvis -> {
            JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(16.dp)) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    val header = listOfNotNull("IRIS Local", message.brainLabel).joinToString(" \u00b7 ")
                    Text(header, style = JType.Section, color = JColors.Indigo, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                    Text(message.text, style = JType.BodyLg, color = JColors.TextMuted)
                }

                val elapsed = message.seconds?.let { String.format(Locale.getDefault(), "%.2f s", it) }
                if (elapsed != null) {
                    Text(elapsed, style = JType.Section, color = JColors.TextFaint)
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
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 8.dp)
            .clip(RoundedCornerShape(12.dp))
            .background(JColors.Card)
            .border(1.dp, JColors.Line, RoundedCornerShape(12.dp))
            .padding(4.dp),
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
                        Text("Ask ${Branding.ASSISTANT}\u2026", style = JType.BodyMd, color = JColors.TextFaint)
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
                contentDescription = if (sending) "Sending\u2026" else "Send",
                tint = if (canSend) JColors.OnCyan else JColors.TextFaint,
            )
        }
    }
}
