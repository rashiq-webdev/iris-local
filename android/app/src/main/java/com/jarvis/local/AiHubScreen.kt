package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.HorizontalDivider
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Code
import androidx.compose.material.icons.outlined.Computer
import androidx.compose.material.icons.outlined.DeveloperBoard
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Eco
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.Psychology
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Storage
import androidx.compose.material.icons.outlined.UnfoldMore
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import kotlinx.coroutines.delay
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** What the AI Hub screen shows. [hub] is null until the first load succeeds. */
internal data class AiHubUiState(
    val loading: Boolean = true,
    val hub: AiHubState? = null,
    /** The last error, shown as a red line under the top bar (or as the failed state before the first load). */
    val error: String? = null,
    val choices: AiHubChoices? = null,
    /** GET /api/v1/ai-hub/community; null until it loaded (or when it failed). */
    val community: CommunityState? = null,
    /** Why the community list couldn't load; shown inline in the Community tab only. */
    val communityError: String? = null,
    /** A request that changes something is in flight: its buttons are disabled. */
    val busy: Boolean = false,
    val confirm: AiHubConfirm? = null,
)

/** A confirmation dialog waiting for the owner. */
internal sealed interface AiHubConfirm {
    data class Download(val entry: AiHubEntry) : AiHubConfirm
    data class Delete(val tag: String, val name: String, val sizeGb: Double?) : AiHubConfirm
    data class UseCommunity(val item: CommunityItem) : AiHubConfirm
}

private val TabsWell get() = JColors.Well

/** The tabs of the AI Hub, as in the design: Overview (the models), Installed, Downloads, Community. */
internal enum class AiHubTab(val label: String) {
    OVERVIEW("Overview"), INSTALLED("Installed"), DOWNLOADS("Downloads"), COMMUNITY("Community"),
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun AiHubScreen(
    state: AiHubUiState,
    onBack: (() -> Unit)?,
    onRefresh: () -> Unit,
    onGet: (AiHubEntry) -> Unit,
    onCancelDownload: () -> Unit,
    onRetryDownload: () -> Unit,
    onDelete: (tag: String, name: String, sizeGb: Double?) -> Unit,
    onChoose: (tag: String) -> Unit,
    onUseCommunity: (CommunityItem) -> Unit,
    onConfirm: (AiHubConfirm) -> Unit,
    onDismissConfirm: () -> Unit,
    onOpenLink: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    JarvisTheme {
        // As a tab the shell owns the status bar; the standalone screen (with a back arrow) pads for it itself.
        Column(
            modifier.fillMaxSize().background(JColors.Ground)
                .then(if (onBack != null) Modifier.statusBarsPadding() else Modifier),
        ) {
            AiHubHeader(onBack)
            val hub = state.hub
            if (state.loading) {
                LinearProgressIndicator(
                    Modifier.fillMaxWidth().height(2.dp).semantics { contentDescription = "Loading" },
                    color = JColors.Cyan, trackColor = JColors.Ground,
                )
            }
            if (hub != null && state.error != null) ErrorLine(state.error)
            when {
                hub != null -> HubContent(hub, state, onRefresh, onGet, onCancelDownload, onRetryDownload, onDelete,
                    onChoose, onUseCommunity, onOpenLink)
                state.loading -> LoadingState(onRefresh)
                else -> FailedState(state.error ?: "Couldn't reach your PC", onRefresh)
            }
        }
        when (val confirm = state.confirm) {
            is AiHubConfirm.Download -> ConfirmDialog(
                title = "Download ${confirm.entry.name}?",
                text = AiHubModel.downloadConfirmText(confirm.entry),
                confirmLabel = "Download", danger = false,
                onConfirm = { onConfirm(confirm) }, onDismiss = onDismissConfirm,
            )
            is AiHubConfirm.Delete -> ConfirmDialog(
                title = "Delete ${confirm.name} from your PC?",
                text = listOfNotNull(AiHubModel.gb(confirm.sizeGb)?.let { "$it GB." },
                    "You can download it again later.").joinToString(" "),
                confirmLabel = "Delete", danger = true,
                onConfirm = { onConfirm(confirm) }, onDismiss = onDismissConfirm,
            )
            is AiHubConfirm.UseCommunity -> ConfirmDialog(
                title = "Use ${confirm.item.name}?",
                text = CommunityModel.selectConfirmText(confirm.item),
                confirmLabel = "Use", danger = false,
                onConfirm = { onConfirm(confirm) }, onDismiss = onDismissConfirm,
            )
            null -> Unit
        }
    }
}

/** The Iris eye, "IRIS Local", the full tagline and this phone's name, like Home; a back arrow when standalone. */
@Composable
private fun AiHubHeader(onBack: (() -> Unit)?) {
    IrisHeader(onBack)
}

@Composable
private fun ErrorLine(error: String) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)
            .semantics(mergeDescendants = true) { liveRegion = LiveRegionMode.Polite },
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(Icons.Outlined.ErrorOutline, contentDescription = null, tint = JColors.Red, modifier = Modifier.size(18.dp))
        Text(error, style = JType.BodySm, color = JColors.Red)
    }
}

/** The spinner while the first answer is on its way. After a few seconds it says so and offers Try again, so an
 *  unreachable PC never looks like an endless load. */
@Composable
private fun LoadingState(onRetry: () -> Unit) {
    var slow by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { delay(8_000); slow = true }
    Column(
        Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        CircularProgressIndicator(
            color = JColors.Cyan,
            modifier = Modifier.semantics { contentDescription = "Loading the AI Hub" },
        )
        if (slow) {
            Text("Taking longer than usual. Your PC may be off or out of reach.", style = JType.BodyLg, color = JColors.Text, textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            PrimaryButton("Try again", onRetry)
        }
    }
}

@Composable
private fun FailedState(error: String, onRetry: () -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(Icons.Outlined.ErrorOutline, contentDescription = null, tint = JColors.Red, modifier = Modifier.size(32.dp))
        Text(error, style = JType.BodyLg, color = JColors.Text,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        PrimaryButton("Retry", onRetry)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HubContent(
    hub: AiHubState,
    state: AiHubUiState,
    onRefresh: () -> Unit,
    onGet: (AiHubEntry) -> Unit,
    onCancelDownload: () -> Unit,
    onRetryDownload: () -> Unit,
    onDelete: (tag: String, name: String, sizeGb: Double?) -> Unit,
    onChoose: (tag: String) -> Unit,
    onUseCommunity: (CommunityItem) -> Unit,
    onOpenLink: (String) -> Unit,
) {
    var tab by rememberSaveable { mutableStateOf(AiHubTab.OVERVIEW) }
    var expanded by rememberSaveable { mutableStateOf<String?>(null) }
    var showSwitch by rememberSaveable { mutableStateOf(false) }
    val busy = state.busy

    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item(key = "title") {
            Row(verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("AI Hub", style = JType.HeadlineLg, color = JColors.Text, modifier = Modifier.semantics { heading() })
                    Text("Local models running on your PC.", style = JType.BodyLg, color = JColors.TextMuted)
                }
                IconButton(onClick = onRefresh, enabled = !state.loading) {
                    Icon(Icons.Outlined.Refresh, contentDescription = "Refresh", tint = JColors.TextFaint)
                }
            }
        }
        item(key = "tabs") { Tabs(tab) { tab = it } }
        when (tab) {
            AiHubTab.OVERVIEW -> {
                if (hub.models.isEmpty()) {
                    item(key = "no-models") {
                        Text("No models reported by your PC yet", style = JType.BodyMd, color = JColors.TextMuted,
                            modifier = Modifier.padding(vertical = 8.dp))
                    }
                }
                val ordered = hub.models.sortedWith(
                    compareByDescending<AiHubEntry> { it.tag != null && it.tag == hub.selected }
                        .thenByDescending { it.installed })
                items(ordered, key = { "model-${it.id}" }) { entry ->
                    ModelCard(entry, hub, expanded == entry.id, busy,
                        onToggle = { expanded = if (expanded == entry.id) null else entry.id },
                        onGet = onGet, onOpenLink = onOpenLink,
                        onSwitch = { tag ->
                            // Straight to the model when the PC offers it; otherwise the picker explains why not.
                            if (state.choices?.options?.contains(tag) == true) onChoose(tag) else showSwitch = true
                        })
                }
                item(key = "hardware") { HardwareCard(hub) }
            }
            AiHubTab.INSTALLED -> {
                if (hub.installedCount == 0) {
                    item(key = "none-installed") {
                        Text("No models installed yet", style = JType.BodyMd, color = JColors.TextMuted,
                            modifier = Modifier.padding(vertical = 8.dp))
                    }
                }
                items(hub.installedModels, key = { "installed-${it.id}" }) { entry ->
                    InstalledRow(
                        name = entry.name, detail = AiHubModel.gb(hub.installedSizeGb(entry))?.let { "$it GB" },
                        tag = entry.tag, hub = hub, busy = busy,
                        onDelete = { tag -> onDelete(tag, entry.name, hub.installedSizeGb(entry)) },
                    )
                }
                items(hub.otherInstalled, key = { "other-${it.tag}" }) { other ->
                    InstalledRow(
                        name = other.tag,
                        detail = listOfNotNull(AiHubModel.gb(other.sizeGb)?.let { "$it GB" }, "Not in ${Branding.ASSISTANT}'s catalog")
                            .joinToString(" \u00B7 "),
                        tag = other.tag, hub = hub, busy = busy,
                        onDelete = { tag -> onDelete(tag, other.tag, other.sizeGb) },
                    )
                }
            }
            AiHubTab.DOWNLOADS -> {
                if (hub.showDownloadCard) {
                    item(key = "download") { DownloadCard(hub, busy, onCancelDownload, onRetryDownload) }
                } else {
                    item(key = "no-downloads") {
                        Text("No downloads running", style = JType.BodyMd, color = JColors.TextMuted,
                            modifier = Modifier.padding(vertical = 8.dp).semantics { liveRegion = LiveRegionMode.Polite })
                    }
                }
            }
            AiHubTab.COMMUNITY -> communityItems(hub, state, busy, onUseCommunity)
        }
        item(key = "footer") { Footer(hub.canManage) }
    }

    if (showSwitch) {
        val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        ModalBottomSheet(
            onDismissRequest = { showSwitch = false },
            sheetState = sheetState,
            containerColor = JColors.Card,
        ) {
            SwitchSheet(hub, state.choices, busy) { tag ->
                showSwitch = false
                onChoose(tag)
            }
        }
    }
}

@Composable
private fun Tabs(selected: AiHubTab, onSelect: (AiHubTab) -> Unit) {
    val shape = RoundedCornerShape(12.dp)
    Row(
        Modifier.fillMaxWidth().clip(shape).background(TabsWell)
            .border(1.dp, JColors.Line, shape).padding(4.dp).selectableGroup(),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        for (tab in AiHubTab.entries) {
            val isSelected = tab == selected
            Box(
                Modifier.weight(1f).heightIn(min = 40.dp).clip(RoundedCornerShape(8.dp))
                    .background(if (isSelected) JColors.CyanTint else Color.Transparent)
                    .selectable(selected = isSelected, role = Role.Tab) { onSelect(tab) },
                contentAlignment = Alignment.Center,
            ) {
                Text(tab.label, style = JType.Label.copy(fontSize = 12.sp),
                    color = if (isSelected) JColors.CyanSoft else JColors.TextMuted,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 4.dp))
            }
        }
    }
}

/** "Fast" / "Advanced" when the PC recommends this model for the Lite / Deep purpose; no role is invented otherwise. */
private fun roleOf(hub: AiHubState, entry: AiHubEntry): String? {
    val order = listOf(AiHubPurpose.LITE, AiHubPurpose.DEEP, AiHubPurpose.EVERYDAY, AiHubPurpose.CODING, AiHubPurpose.VOICE)
    val purpose = order.firstOrNull { hub.recommended(it.key)?.id == entry.id } ?: return null
    return when (purpose) {
        AiHubPurpose.LITE -> "Fast"
        AiHubPurpose.DEEP -> "Advanced"
        else -> purpose.label
    }
}

@Composable
private fun SpecTile(label: String, value: String, modifier: Modifier = Modifier) {
    val shape = RoundedCornerShape(8.dp)
    Row(
        modifier.clip(shape).background(JColors.CardHigh).border(1.dp, JColors.Line, shape)
            .padding(horizontal = 10.dp, vertical = 8.dp).semantics(mergeDescendants = true) {},
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = JType.BodySm, color = JColors.TextFaint, modifier = Modifier.weight(1f))
        Text(value, style = JType.Label, color = JColors.Text, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun ModelCard(
    entry: AiHubEntry,
    hub: AiHubState,
    expanded: Boolean,
    busy: Boolean,
    onToggle: () -> Unit,
    onGet: (AiHubEntry) -> Unit,
    onOpenLink: (String) -> Unit,
    onSwitch: (String) -> Unit,
) {
    val active = entry.tag != null && entry.tag == hub.selected
    val role = roleOf(hub, entry)
    val size = AiHubModel.gb(entry.downloadGb ?: hub.installedSizeGb(entry))?.let { "$it GB" }
    val action = hub.action(entry)
    JCard(
        Modifier.fillMaxWidth().clickable(onClickLabel = if (expanded) "Hide details" else "Show details",
            role = Role.Button) { onToggle() },
        border = if (active) JColors.Cyan else JColors.Line,
    ) {
        Row(verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(entry.name, style = JType.HeadlineMd, color = JColors.Text, maxLines = 2,
                    overflow = TextOverflow.Ellipsis)
                if (role != null) {
                    Text(role, style = JType.Label, color = when (role) {
                        "Fast" -> JColors.Cyan
                        "Advanced" -> JColors.Indigo
                        else -> JColors.TextMuted
                    })
                }
            }
            when {
                active -> StatusChip("Active", Tone.Info, dot = false)
                entry.installed -> StatusChip("Installed", Tone.Neutral, dot = false,
                    modifier = Modifier.border(1.dp, JColors.Line, CircleShape))
                else -> {
                    val (badge, tone) = AiHubModel.fitBadge(entry.fit)
                    StatusChip(badge, tone, dot = false)
                }
            }
        }
        if (size != null || entry.quantization != null) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (size != null) SpecTile("Size", size, Modifier.weight(1f))
                entry.quantization?.let { SpecTile("Format", it, Modifier.weight(1f)) }
            }
        }
        if (entry.commercial == false) {
            Text("Non-commercial", style = JType.BodySm, color = JColors.Amber)
        }
        when {
            active -> PrimaryButton("Selected on your PC", {}, Modifier.fillMaxWidth())
            entry.installed -> if (hub.canManage && entry.tag != null) {
                SecondaryButton("Switch to ${role ?: entry.name}", { onSwitch(entry.tag) },
                    Modifier.fillMaxWidth(), enabled = !busy)
            }
            else -> ActionView(action, busy, Modifier.fillMaxWidth()) { onGet(entry) }
        }
        if (action is AiHubAction.Get) {
            AiHubModel.slowerNote(entry.fit)?.let {
                Text(it, style = JType.BodySm, color = JColors.TextMuted)
            }
        }
        if (expanded) ModelDetails(entry, onOpenLink)
    }
}

@Composable
private fun ActionView(action: AiHubAction, busy: Boolean, modifier: Modifier = Modifier, onGet: () -> Unit) {
    when (action) {
        AiHubAction.Installed -> Unit
        is AiHubAction.Downloading -> Row(
            modifier.height(48.dp).clip(RoundedCornerShape(8.dp)).background(JColors.CardHigh),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center,
        ) {
            CircularProgressIndicator(Modifier.size(14.dp), color = JColors.Cyan, strokeWidth = 2.dp,
                trackColor = JColors.CardHighest)
            Spacer(Modifier.width(8.dp))
            Text(action.percent?.let { "Downloading $it%" } ?: "Downloading", style = JType.Label, color = JColors.Cyan)
        }
        is AiHubAction.Get -> {
            val label = AiHubModel.gb(action.downloadGb)?.let { "Get \u00B7 $it GB" } ?: "Get"
            if (action.outlined) SecondaryButton(label, onGet, modifier, enabled = action.enabled && !busy)
            else PrimaryButton(label, onGet, modifier, enabled = action.enabled && !busy)
        }
        AiHubAction.None -> Unit
    }
}

@Composable
private fun HardwareCard(hub: AiHubState) {
    val hw = hub.hardware
    JCard(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Icon(Icons.Outlined.Memory, contentDescription = null, tint = JColors.Cyan, modifier = Modifier.size(20.dp))
            Text("Your PC", style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                modifier = Modifier.weight(1f).semantics { heading() })
            if (hw.ollamaRunning) StatusChip("Ollama running", Tone.Ok) else StatusChip("Ollama isn't running", Tone.Warn)
        }
        if (hw.hasDedicatedGpu) {
            val dedicated = AiHubModel.gb(hw.gpuDedicatedGb)
            val budget = AiHubModel.gb(hub.gpuBudgetGb)
            Column(
                Modifier.semantics(mergeDescendants = true) {},
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(hw.gpuName.orEmpty(), style = JType.BodyMd.copy(fontWeight = FontWeight.Medium),
                        color = JColors.Text, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f))
                    if (dedicated != null) {
                        Text(" · $dedicated GB", style = JType.BodySm, color = JColors.TextMuted)
                    }
                }
                val total = hw.gpuDedicatedGb
                val avail = hub.gpuBudgetGb
                if (budget != null) {
                    if (total != null && total > 0 && avail != null) {
                        val fraction = (avail / total).coerceIn(0.0, 1.0).toFloat()
                        LinearProgressIndicator(
                            progress = { fraction },
                            modifier = Modifier.fillMaxWidth().height(6.dp).clip(CircleShape),
                            color = JColors.Cyan, trackColor = JColors.CardHighest,
                            gapSize = 0.dp, drawStopIndicator = {},
                        )
                    }
                    Text("$budget GB available for AI", style = JType.Label, color = JColors.Cyan)
                }
            }
        } else {
            Text("No dedicated graphics card · models run on the processor", style = JType.BodyMd,
                color = JColors.TextMuted)
        }
        val ram = AiHubModel.gb(hw.totalRamGb)
        val free = AiHubModel.gb(hub.freeGb)
        if (ram != null || free != null) {
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(JColors.CardHigh)
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (ram != null) IconText(Icons.Outlined.DeveloperBoard, "$ram GB RAM", Modifier.weight(1f))
                else Spacer(Modifier.weight(1f))
                if (free != null) IconText(Icons.Outlined.Storage, "$free GB free")
            }
        }
    }
}

@Composable
private fun IconText(icon: ImageVector, text: String, modifier: Modifier = Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Icon(icon, contentDescription = null, tint = JColors.TextFaint, modifier = Modifier.size(16.dp))
        Text(text, style = JType.BodySm, color = JColors.TextMuted)
    }
}
@Composable
private fun DownloadCard(hub: AiHubState, busy: Boolean, onCancel: () -> Unit, onRetry: () -> Unit) {
    val d = hub.download
    JCard(Modifier.fillMaxWidth()) {
        if (d.running) {
            val percent = d.progressPercent
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Outlined.Download, contentDescription = null, tint = JColors.Cyan, modifier = Modifier.size(20.dp))
                Text("Downloading ${d.displayName}", style = JType.BodyMd.copy(fontWeight = FontWeight.Medium),
                    color = JColors.Text, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                if (percent != null) Text("$percent%", style = JType.Label, color = JColors.Cyan)
            }
            val progress = d.progress
            val barModifier = Modifier.fillMaxWidth().height(6.dp).clip(CircleShape)
                .semantics { contentDescription = "Downloading ${d.displayName}" }
            if (progress != null) {
                LinearProgressIndicator(progress = { progress }, modifier = barModifier, color = JColors.Cyan,
                    trackColor = JColors.CardHighest, gapSize = 0.dp, drawStopIndicator = {})
            } else {
                LinearProgressIndicator(barModifier, color = JColors.Cyan, trackColor = JColors.CardHighest)
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(AiHubModel.progressLine(d), style = JType.BodySm, color = JColors.TextMuted,
                    modifier = Modifier.weight(1f))
                if (hub.canManage) {
                    TextButton(onClick = onCancel, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) {
                        Text("Cancel", style = JType.Label, color = JColors.Red)
                    }
                }
            }
        } else {
            val title = if (d.cancelled) "Download of ${d.displayName} cancelled" else "Couldn't download ${d.displayName}"
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Outlined.ErrorOutline, contentDescription = null,
                    tint = if (d.cancelled) JColors.TextFaint else JColors.Red, modifier = Modifier.size(20.dp))
                Text(title, style = JType.BodyMd.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                    modifier = Modifier.weight(1f))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(d.error ?: "", style = JType.BodySm, color = JColors.Red, modifier = Modifier.weight(1f))
                if (hub.canManage) {
                    TextButton(onClick = onRetry, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) {
                        Text("Retry", style = JType.Label, color = JColors.CyanSoft)
                    }
                }
            }
        }
    }
}
@Composable
private fun ModelDetails(entry: AiHubEntry, onOpenLink: (String) -> Unit) {
    Column(Modifier.padding(top = 4.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        for (reason in entry.fit.reasons) Text(reason, style = JType.BodySm, color = JColors.TextMuted)
        for (warning in entry.fit.warnings) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Icon(Icons.Outlined.Info, contentDescription = "Warning", tint = JColors.Amber,
                    modifier = Modifier.size(16.dp).padding(top = 1.dp))
                Text(warning, style = JType.BodySm, color = JColors.Amber)
            }
        }
        val specs = listOfNotNull(
            AiHubModel.paramsLine(entry),
            AiHubModel.tokens(entry.contextMaxTokens)?.let { max ->
                val runs = AiHubModel.tokens(entry.fit.contextTokens)
                if (runs != null) "Context up to $max tokens (runs at $runs)" else "Context up to $max tokens"
            },
            entry.quantization?.let { "Quantization $it" },
        )
        if (specs.isNotEmpty()) {
            Text(specs.joinToString(" · "), style = JType.BodySm, color = JColors.TextFaint)
        }
        entry.restrictions?.let { Text(it, style = JType.BodySm, color = JColors.Amber) }
        val url = entry.licenseUrl
        if (url != null) {
            TextButton(onClick = { onOpenLink(url) }, modifier = Modifier.heightIn(min = 48.dp),
                contentPadding = PaddingValues(horizontal = 0.dp)) {
                Text("Licence: ${entry.licenseName ?: "open"}", style = JType.Label, color = JColors.CyanSoft)
                Spacer(Modifier.width(4.dp))
                Icon(Icons.AutoMirrored.Outlined.OpenInNew, contentDescription = "Opens in the browser", tint = JColors.CyanSoft,
                    modifier = Modifier.size(16.dp))
            }
        }
    }
}
@Composable
private fun InstalledRow(
    name: String,
    detail: String?,
    tag: String?,
    hub: AiHubState,
    busy: Boolean,
    onDelete: (String) -> Unit,
) {
    JCard(Modifier.fillMaxWidth(), padding = PaddingValues(start = 14.dp, end = 6.dp, top = 10.dp, bottom = 10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f).semantics(mergeDescendants = true) {}) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(name, style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                        maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                    if (tag != null && tag in hub.hardware.loaded) StatusChip("Loaded", Tone.Ok)
                }
                if (!detail.isNullOrEmpty()) Text(detail, style = JType.BodySm, color = JColors.TextMuted)
            }
            if (tag != null && hub.canDelete(tag)) {
                TextButton(onClick = { onDelete(tag) }, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text("Delete", style = JType.Label, color = JColors.Red,
                        modifier = Modifier.semantics { contentDescription = "Delete $name" })
                }
            }
        }
    }
}
@Composable
private fun Footer(canManage: Boolean) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(JColors.Well).padding(12.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(Icons.Outlined.Lock, contentDescription = null, tint = JColors.TextFaint,
            modifier = Modifier.size(18.dp).padding(top = 1.dp))
        Text(
            if (canManage) "Downloads need your confirmation and are recorded on the PC."
            else "To download or switch models from this phone, allow \"Download, delete and switch AI models\" " +
                "for it in ${Branding.DESKTOP_APP} > Devices.",
            style = JType.BodySm, color = JColors.TextMuted,
        )
    }
}
@Composable
private fun SwitchSheet(hub: AiHubState, choices: AiHubChoices?, busy: Boolean, onChoose: (String) -> Unit) {
    val current = choices?.selected ?: hub.selected
    Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(bottom = 16.dp)) {
        Text("Everyday brain", style = JType.HeadlineMd, color = JColors.Text,
            modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp).semantics { heading() })
        val options = choices?.options.orEmpty()
        if (options.isEmpty()) {
            Text(if (choices == null) "Couldn't load the models to switch to." else "No models to switch to yet.",
                style = JType.BodyMd, color = JColors.TextMuted, modifier = Modifier.padding(16.dp))
        }
        Column(Modifier.selectableGroup()) {
            for (tag in options) {
                val isCurrent = tag == current
                val name = hub.nameForTag(tag)
                Row(
                    Modifier.fillMaxWidth().heightIn(min = 56.dp)
                        .selectable(selected = isCurrent, enabled = !busy, role = Role.RadioButton) {
                            if (!isCurrent) onChoose(tag)
                        }
                        .padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(if (isCurrent) "$name (current)" else name, style = JType.BodyLg,
                            color = if (isCurrent) JColors.CyanSoft else JColors.Text)
                        if (name != tag) Text(tag, style = JType.BodySm, color = JColors.TextFaint)
                    }
                    Icon(
                        if (isCurrent) Icons.Outlined.CheckCircle else Icons.Outlined.RadioButtonUnchecked,
                        contentDescription = null,
                        tint = if (isCurrent) JColors.Cyan else JColors.TextFaint,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun ConfirmDialog(
    title: String,
    text: String,
    confirmLabel: String,
    danger: Boolean,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = JColors.Card,
        titleContentColor = JColors.Text,
        textContentColor = JColors.TextMuted,
        title = { Text(title, style = JType.HeadlineMd) },
        text = { Text(text, style = JType.BodyMd) },
        confirmButton = {
            TextButton(onClick = onConfirm, modifier = Modifier.heightIn(min = 48.dp)) {
                Text(confirmLabel, style = JType.Label, color = if (danger) JColors.Red else JColors.CyanSoft)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, modifier = Modifier.heightIn(min = 48.dp)) {
                Text("Cancel", style = JType.Label, color = JColors.TextMuted)
            }
        },
    )
}
