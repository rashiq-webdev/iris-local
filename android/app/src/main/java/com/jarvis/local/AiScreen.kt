package com.jarvis.local

import android.graphics.BitmapFactory
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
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
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.AddPhotoAlternate
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.PlayArrow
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
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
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
    onNewChat: (() -> Unit)? = null,
    pending: HomeApproval? = null,  // what Iris is waiting for the owner's OK on, shown in the conversation itself
    onApprove: (id: String, allow: Boolean) -> Unit = { _, _ -> },
    attached: List<ChatAttachment> = emptyList(),  // photos or a video for the next message
    preparing: Boolean = false,  // picked, still being made small
    onAttach: (() -> Unit)? = null,
    onDetach: (ChatAttachment) -> Unit = {},
    slow: Boolean = false,  // the PC is taking long with this answer; it is still being waited for
    tasks: Map<String, TaskView> = emptyMap(),  // the multi-step tasks this chat started, live
    taskActions: TaskActions = TaskActions(),
    doing: List<TaskStep> = emptyList(),  // the tools used so far for the question being answered
) {
    var draft by rememberSaveable { mutableStateOf("") }
    var notSent by remember { mutableStateOf(false) }
    val listState = rememberLazyListState()

    val followed = state.tasks.lastOrNull()?.let(tasks::get)
    LaunchedEffect(followed?.steps?.size, followed?.done, followed?.approvalId, followed?.ended, doing.size) {
        // The task card grows as it goes: keep its end in view, unless an older part of the chat is being read.
        val total = listState.layoutInfo.totalItemsCount
        if (total > 0 && (listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0) >= total - 2) listState.scrollToItem(total - 1, Int.MAX_VALUE / 2)
    }
    LaunchedEffect(state.messages, pending?.id) {
        val last = state.messages.size + (if (pending != null) 1 else 0) - 1
        if (last >= 0) listState.scrollToItem(last)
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
            if (state.messages.isNotEmpty()) {
                onNewChat?.let {
                    IconButton(onClick = it, enabled = !state.sending, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Outlined.Add, contentDescription = "New chat", tint = if (state.sending) JColors.TextFaint else JColors.Text)
                    }
                }
                onHistory?.let {
                    IconButton(onClick = it, enabled = !state.sending, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.Outlined.History, contentDescription = "Chat history", tint = if (state.sending) JColors.TextFaint else JColors.Text)
                    }
                }
            }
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
            if (state.messages.isEmpty() && pending == null) {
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
            items(state.messages) { message ->
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    AiBubble(message)
                    if (message is AiMessage.Iris && message.task.isNotEmpty()) TaskCard(message.task, tasks[message.task], taskActions)
                }
            }
            if (state.sending && doing.isNotEmpty()) item(key = "doing") {
                JCard(Modifier.fillMaxWidth()) { doing.forEach { StepRow(it) } }
            }
            pending?.let { asked -> item(key = "approval-${asked.id}") { ApprovalCard(asked, onApprove) } }
        }

        if (state.sending) {
            if (pending != null) Text("${Branding.ASSISTANT} is waiting for your answer above.",
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp).semantics { liveRegion = LiveRegionMode.Polite },
                style = JType.BodySm, color = JColors.TextMuted)
            else if (slow) Text("Still working on it. This one takes ${Branding.ASSISTANT} a little longer; the answer will appear here.",
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp).semantics { liveRegion = LiveRegionMode.Polite },
                style = JType.BodySm, color = JColors.TextMuted)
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
        if (attached.isNotEmpty() || preparing) Row(
            Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            attached.forEach { item ->
                Box(Modifier.size(64.dp).clip(RoundedCornerShape(8.dp))
                    .clickable(enabled = !state.sending, role = Role.Button) { onDetach(item) }
                    .semantics { contentDescription = if (item.video) "Remove the video" else "Remove the photo" }) {
                    AttachmentThumb(item)
                    Icon(Icons.Outlined.Close, contentDescription = null, tint = JColors.Text,
                        modifier = Modifier.align(Alignment.TopEnd).padding(4.dp).size(20.dp).background(JColors.Ground, CircleShape).padding(3.dp))
                }
            }
            if (preparing) Text("Getting it ready\u2026", style = JType.BodySm, color = JColors.TextMuted,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }
        if (attached.any { it.video }) Text("${Branding.ASSISTANT} looks at pictures from the video. The sound isn't included.",
            modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 4.dp), style = JType.BodySm, color = JColors.TextMuted)
        AiComposer(
            draft = draft,
            onDraftChange = { draft = it },
            sending = state.sending,
            canSend = !state.sending && !preparing && (draft.isNotBlank() || attached.isNotEmpty()),
            onAttach = onAttach,
            canAttach = !state.sending && !preparing && attached.size < ChatPictures.MAX_ITEMS,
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
                    if (message.attached.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.semantics(mergeDescendants = true) { contentDescription = "With ${message.label}" }) {
                        message.attached.forEach { Box(Modifier.size(64.dp).clip(RoundedCornerShape(8.dp))) { AttachmentThumb(it) } }
                    } else if (message.label.isNotBlank()) Text("With ${message.label}", style = JType.BodySm, color = JColors.TextMuted)
                    Text(message.text, style = JType.BodyLg, color = JColors.Text)
                }
            }
        }

        is AiMessage.Note -> Text(message.text, modifier = Modifier.fillMaxWidth().padding(horizontal = 4.dp),
            style = JType.BodySm, color = JColors.TextMuted)

        is AiMessage.Iris -> {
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

/** The small picture of an attachment, with a play mark on a video. Says nothing itself: the box around it does. */
@Composable
private fun AttachmentThumb(item: ChatAttachment) {
    val picture = remember(item.thumb) { BitmapFactory.decodeByteArray(item.thumb, 0, item.thumb.size)?.asImageBitmap() }
    Box(Modifier.fillMaxSize().background(JColors.CardHigh).border(1.dp, JColors.Line, RoundedCornerShape(8.dp)), contentAlignment = Alignment.Center) {
        picture?.let { Image(it, contentDescription = null, modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        if (item.video) Icon(Icons.Outlined.PlayArrow, contentDescription = null, tint = JColors.Text,
            modifier = Modifier.size(28.dp).background(JColors.Ground, CircleShape).padding(4.dp))
    }
}

@Composable
private fun AiComposer(
    draft: String,
    onDraftChange: (String) -> Unit,
    sending: Boolean,
    canSend: Boolean,
    onAttach: (() -> Unit)?,
    canAttach: Boolean,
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

        onAttach?.let {
            IconButton(onClick = it, enabled = canAttach, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Outlined.AddPhotoAlternate, contentDescription = "Add photos or a video",
                    tint = if (canAttach) JColors.TextMuted else JColors.TextFaint)
            }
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
