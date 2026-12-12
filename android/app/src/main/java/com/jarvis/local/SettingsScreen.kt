package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.automirrored.outlined.HelpOutline
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.StopCircle
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.PhoneAndroid
import androidx.compose.material.icons.outlined.Security
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.material.icons.outlined.SystemUpdate
import androidx.compose.material3.Surface
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.Dp
import kotlinx.coroutines.launch
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ChevronRight
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.jarvis.local.PhoneOverview.Switch as PhoneSwitch

internal sealed interface SettingsUpdateState {
    data object Idle : SettingsUpdateState
    data object Checking : SettingsUpdateState
    data class Finished(val result: AndroidUpdates.Result) : SettingsUpdateState
}

@Composable
internal fun SettingsScreen(
    onOpenActivity: () -> Unit,
    onOpenHelp: () -> Unit = {},
    onOpenPrivacy: (() -> Unit)? = null,
    onOpenHistory: (() -> Unit)? = null,
    onStopIris: (() -> Unit)? = null,
    overview: PhoneOverview,
    openSettings: (PhoneOverview.Settings) -> Unit,
    changeSwitch: (PhoneSwitch, Boolean) -> Unit,
    saveAddress: (String) -> Boolean,
    onSetup: () -> Unit,
    updateState: SettingsUpdateState,
    onCheckForUpdates: () -> Unit,
    onOpenRelease: (String) -> Unit,
    appVersion: String,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
) {
    var pendingSwitch by rememberSaveable { mutableStateOf<PhoneSwitch?>(null) }
    var editingAddress by rememberSaveable { mutableStateOf(false) }
    var address by rememberSaveable { mutableStateOf("") }
    var addressError by rememberSaveable { mutableStateOf(false) }
    var showPairAgain by rememberSaveable { mutableStateOf(false) }
    var confirmDrop by rememberSaveable { mutableStateOf<String?>(null) }
    val addressContext = androidx.compose.ui.platform.LocalContext.current

    val sections = overview.sections()
    val renderRow: @Composable (PhoneOverview.Row) -> Unit = { row ->
        when (row) {
            is PhoneOverview.Row.Status -> {
                if (row.label == "PC address") {
                    SettingsItem(
                        title = row.label,
                        detail = row.value,
                        singleLineDetail = true,
                        leading = {
                            SettingsIconWell {
                                Icon(
                                    Icons.Outlined.DesktopWindows,
                                    contentDescription = null,
                                    modifier = Modifier.size(20.dp),
                                    tint = JColors.Cyan,
                                )
                            }
                        },
                        trailing = {
                            SecondaryButton("Change", onClick = {
                                address = row.value
                                addressError = false
                                editingAddress = true
                            })
                        },
                    )
                } else {
                    SettingsItem(
                        title = row.label,
                        detail = row.value,
                        singleLineDetail = false,
                    )
                }
            }

            is PhoneOverview.Row.Toggle -> SettingsSwitchRow(
                title = row.id.label,
                detail = row.id.description,
                checked = row.enabled,
                onCheckedChange = { enabled ->
                    if (enabled && row.id.needsConfirm) pendingSwitch = row.id
                    else changeSwitch(row.id, enabled)
                },
            )

            is PhoneOverview.Row.PermissionState -> {
                val status = if (row.allowed) "Allowed" else "Not allowed"
                val destination = row.settings
                SettingsItem(
                    title = row.permission.label,
                    detail = row.permission.why + if (destination != null) " Tap to open Android settings." else "",
                    singleLineDetail = false,
                    modifier = if (destination == null) Modifier else Modifier.clickable(
                        role = Role.Button,
                        onClickLabel = "Open settings",
                        onClick = { openSettings(destination) },
                    ),
                    trailing = {
                        StatusChip(
                            text = status,
                            tone = if (row.allowed) Tone.Ok else Tone.Warn,
                            modifier = Modifier.clearAndSetSemantics {
                                contentDescription = status
                            },
                        )
                    },
                )
            }

            PhoneOverview.Row.CheckForUpdates ->
                SettingsUpdateRow(updateState, onCheckForUpdates, onOpenRelease)
        }
    }

    val scrollState = remember { androidx.compose.foundation.ScrollState(0) }
    val scope = rememberCoroutineScope()
    val groupTops = remember { mutableMapOf<String, Int>() }
    val scrollTo: (String) -> Unit = { key ->
        groupTops[key]?.let { top -> scope.launch { scrollState.animateScrollTo(top) } }
    }
    val permissionRows = sections.flatMap { it.rows }.filterIsInstance<PhoneOverview.Row.PermissionState>()
    val pcAddressValue = sections.flatMap { it.rows }.filterIsInstance<PhoneOverview.Row.Status>()
        .firstOrNull { it.label == "PC address" }?.value
    val pairedValue = sections.flatMap { it.rows }.filterIsInstance<PhoneOverview.Row.Status>()
        .firstOrNull { it.label == "Paired with PC" }?.value
    val wakeModelPresent = HeyIrisModel.present(addressContext)
    val micAllowed = permissionRows.firstOrNull { it.permission == PhoneOverview.Permission.MICROPHONE }?.allowed
    var wakeOn by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(!WakeSetting.isOff(addressContext.filesDir)) }
    val updateDetail = when (updateState) {
        SettingsUpdateState.Idle -> "Internal builds only"
        SettingsUpdateState.Checking -> "Checking for updates..."
        is SettingsUpdateState.Finished -> when (val finished = updateState.result) {
            AndroidUpdates.Result.UpToDate -> "${Branding.ASSISTANT} is up to date"
            AndroidUpdates.Result.Failed -> "Couldn't check for updates"
            is AndroidUpdates.Result.Available -> "${Branding.ASSISTANT} ${finished.version} is available"
        }
    }

    Column(modifier = modifier.fillMaxSize().background(JColors.Ground)) {
    SettingsHeader()
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(scrollState)
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Settings",
                style = JType.HeadlineLg,
                color = JColors.Text,
                maxLines = 1,
                modifier = Modifier.weight(1f).semantics { heading() },
            )
            onBack?.let { SecondaryButton("Back", onClick = it) }
        }

        // The design's grouped list. Each row opens or jumps to the real setting below.
        JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(0.dp)) {
            Column(modifier = Modifier.fillMaxWidth()) {
                SettingsNavRow(
                    icon = Icons.Outlined.PhoneAndroid,
                    title = "Companion",
                    detail = "Floating orb shortcut, optional",
                    onClick = {
                        addressContext.startActivity(android.content.Intent(addressContext, com.jarvis.local.companion.ui.CompanionSetupActivity::class.java))
                    },
                )
                SettingsDivider()
                SettingsNavRow(
                    icon = Icons.Outlined.Devices,
                    title = "Connected devices",
                    detail = pcAddressValue ?: "PC address",
                    value = pairedValue,
                    onClick = {
                        address = pcAddressValue.orEmpty()
                        addressError = false
                        editingAddress = true
                    },
                )
                SettingsDivider()
                SettingsNavRow(
                    icon = Icons.Outlined.Mic,
                    title = "Voice",
                    badge = "Experimental",
                    detail = if (!wakeModelPresent) "Needs the Iris wake model"
                    else if (wakeOn && micAllowed == false) "On, but the microphone is not allowed, so Iris can't hear you. See Privacy and security."
                    else if (wakeOn) "\"${Branding.WAKE_PHRASE}\" wakes Iris on this phone" else "Off: tap Talk to speak to Iris",
                    onClick = null,
                    switch = if (wakeModelPresent) wakeOn to { on: Boolean ->
                        wakeOn = on
                        WakeSetting.setOff(addressContext.filesDir, !on)
                        androidx.core.content.ContextCompat.startForegroundService(addressContext,
                            android.content.Intent(addressContext, JarvisService::class.java)
                                .setAction(if (on) JarvisService.UNMUTE else JarvisService.MUTE))
                    } else null,
                )
                SettingsDivider()
                SettingsNavRow(
                    icon = Icons.Outlined.Notifications,
                    title = "Notifications",
                    detail = "Approval prompts and alerts",
                    onClick = { openSettings(PhoneOverview.Settings.NOTIFICATIONS) },
                )
                SettingsDivider()
                if (onStopIris != null) {
                    SettingsNavRow(
                        icon = Icons.Outlined.StopCircle,
                        title = "Stop Iris",
                        detail = "Stop listening, watching and any PC stream now",
                        onClick = onStopIris,
                    )
                    SettingsDivider()
                }
                if (onOpenHistory != null) {
                    SettingsNavRow(
                        icon = Icons.Outlined.History,
                        title = "Chat history",
                        detail = "Your earlier chats with Iris",
                        onClick = onOpenHistory,
                    )
                    SettingsDivider()
                }
                if (onOpenPrivacy != null) {
                    SettingsNavRow(
                        icon = Icons.Outlined.VerifiedUser,
                        title = "Your data and privacy",
                        detail = "What stays on your PC, clear history, forget this PC",
                        onClick = onOpenPrivacy,
                    )
                    SettingsDivider()
                }
                SettingsNavRow(
                    icon = Icons.Outlined.Security,
                    title = "Privacy and security",
                    detail = if (permissionRows.isEmpty()) "Private link and local access"
                    else "Android permissions: ${permissionRows.count { it.allowed }} of ${permissionRows.size} allowed",
                    onClick = { scrollTo("Android permissions") },
                )
                SettingsDivider()
                SettingsNavRow(
                    icon = Icons.Outlined.SystemUpdate,
                    title = "Updates",
                    detail = updateDetail,
                    onClick = { scrollTo("App updates") },
                )
                SettingsDivider()
                SettingsNavRow(
                    icon = Icons.AutoMirrored.Outlined.HelpOutline,
                    title = "Help and FAQ",
                    detail = "Guides and troubleshooting",
                    onClick = onOpenHelp,
                )
            }
        }

        val (aboutSections, settingsSections) = sections.partition {
            it.title.equals("About", ignoreCase = true)
        }
        settingsSections.sortedByDescending { section ->
            section.title.equals("Connection", ignoreCase = true) ||
                section.rows.any { it is PhoneOverview.Row.Status && it.label == "PC address" }
        }.forEach { section ->
            val permissions = section.rows.filterIsInstance<PhoneOverview.Row.PermissionState>()
            SettingsGroup(
                title = section.title,
                modifier = Modifier.onGloballyPositioned { groupTops[section.title] = it.positionInParent().y.toInt() },
                labelEnd = {
                    if (permissions.isNotEmpty() && permissions.size == section.rows.size) {
                        Text(
                            "${permissions.count { it.allowed }} of ${permissions.size} allowed",
                            style = JType.Section,
                            color = JColors.TextFaint,
                        )
                    } else if (section.title.equals(Branding.WAKE_PHRASE, ignoreCase = true)) {
                        JarvisCore(size = 18.dp)
                    }
                },
            ) {
                section.rows.forEachIndexed { index, row ->
                    if (index > 0) SettingsDivider()
                    renderRow(row)
                }
            }
        }

        SettingsGroup("App preferences") {
            SettingsActionRow(
                title = "Activity",
                detail = "Approvals, running tasks and what ${Branding.ASSISTANT} did",
                action = "Open",
                onClick = onOpenActivity,
            )
            SettingsDivider()
            SettingsActionRow(
                title = "Set up this phone",
                detail = "A short guide to the permissions ${Branding.ASSISTANT} uses",
                action = "Open guide",
                onClick = onSetup,
            )
            SettingsDivider()
            val context = androidx.compose.ui.platform.LocalContext.current
            SettingsActionRow(  // Companion: optional floating orb, off until the user opts in
                title = "Floating orb (Companion)",
                detail = "An optional shortcut bubble over other apps. Off until you turn it on",
                action = "Open",
                onClick = {
                    context.startActivity(android.content.Intent(context, com.jarvis.local.companion.ui.CompanionSetupActivity::class.java))
                },
            )
        }

        val wakeTestContext = androidx.compose.ui.platform.LocalContext.current
        if (HeyIrisModel.present(wakeTestContext)) {  // only in a build that bundles the Hey Iris model
            SettingsGroup("Wake word check") {
                SettingsActionRow(
                    title = "Wake word check",
                    detail = "A short self-check of \"${Branding.WAKE_PHRASE}\" (Experimental) with your own voice (small sample)",
                    action = "Open",
                    onClick = { wakeTestContext.startActivity(android.content.Intent(wakeTestContext, WakeTestActivity::class.java)) },
                )
            }
        }

        SettingsGroup(aboutSections.firstOrNull()?.title ?: "About") {
            SettingsItem(
                title = Branding.MOBILE_APP,
                detail = "Version $appVersion",
                singleLineDetail = false,
                leading = { SettingsIconWell { JarvisCore(size = 24.dp) } },
            )
            aboutSections.forEach { section ->
                section.rows.forEach { row ->
                    SettingsDivider()
                    renderRow(row)
                }
            }
        }
    }
    }

    if (editingAddress) {
        AlertDialog(
            onDismissRequest = { editingAddress = false },
            title = { Text("Change PC address") },
            text = {
                PcAddressField(address, addressError) {
                    address = it
                    addressError = false
                }
            },
            dismissButton = {
                TextButton(onClick = { editingAddress = false }) { Text("Cancel") }
            },
            confirmButton = {
                TextButton(onClick = {
                    val normalized = PcAddress.normalize(address)
                    if (normalized == null) {
                        addressError = true
                    } else {
                        editingAddress = false
                        AddressChange.check(addressContext, normalized) { drops ->
                            if (drops) confirmDrop = normalized else showPairAgain = saveAddress(normalized)
                        }
                    }
                }) { Text("Save") }
            },
        )
    }
    confirmDrop?.let { target ->
        AlertDialog(
            onDismissRequest = { confirmDrop = null },
            title = { Text("Another PC?") },
            text = { Text(AddressChange.DROP_MESSAGE) },
            dismissButton = { TextButton(onClick = { confirmDrop = null }) { Text("Cancel") } },
            confirmButton = { TextButton(onClick = { confirmDrop = null; showPairAgain = saveAddress(target) }) { Text("Switch and pair again") } },
        )
    }
    if (showPairAgain) {
        AlertDialog(
            onDismissRequest = { showPairAgain = false },
            text = { Text("Pair again from ${Branding.DESKTOP_APP}: the new PC doesn't know this phone yet.") },
            confirmButton = { TextButton(onClick = { showPairAgain = false }) { Text("OK") } },
        )
    }
    pendingSwitch?.let { id ->
        AlertDialog(
            onDismissRequest = { pendingSwitch = null },
            title = { Text(id.label) },
            text = { Text("${id.description}. Turn on this access?") },
            dismissButton = {
                TextButton(onClick = { pendingSwitch = null }) { Text("Cancel") }
            },
            confirmButton = {
                TextButton(onClick = {
                    pendingSwitch = null
                    changeSwitch(id, true)
                }) { Text("Turn on") }
            },
        )
    }
}

@Composable
private fun SettingsGroup(
    title: String,
    modifier: Modifier = Modifier,
    labelEnd: (@Composable () -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        SectionLabel(title, modifier = Modifier.semantics(mergeDescendants = true) { heading() }) {
            labelEnd?.invoke()
        }
        JCard(modifier = Modifier.fillMaxWidth(), padding = PaddingValues(0.dp)) {
            Column(modifier = Modifier.fillMaxWidth()) { content() }
        }
    }
}

@Composable
private fun SettingsDivider() {
    HorizontalDivider(color = JColors.Line)
}

@Composable
private fun SettingsIconWell(content: @Composable () -> Unit) {
    val shape = RoundedCornerShape(8.dp)
    Box(
        modifier = Modifier
            .size(36.dp)
            .background(JColors.CardHigh, shape)
            .border(1.dp, JColors.Line, shape),
        contentAlignment = Alignment.Center,
    ) { content() }
}

@Composable
private fun SettingsItem(
    title: String,
    detail: String? = null,
    modifier: Modifier = Modifier,
    singleLineDetail: Boolean = true,
    leading: (@Composable () -> Unit)? = null,
    titleBadge: String? = null,
    verticalPadding: Dp = 16.dp,
    trailing: (@Composable () -> Unit)? = null,
) {
    Row(
        modifier = modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = verticalPadding),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        leading?.invoke()
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    title,
                    style = JType.BodyLg.copy(fontWeight = FontWeight.Medium),
                    color = JColors.Text,
                )
                if (titleBadge != null) {
                    Text(
                        titleBadge,
                        style = JType.Section,
                        color = JColors.Violet,
                        maxLines = 1,
                        modifier = Modifier
                            .clip(CircleShape)
                            .background(JColors.VioletTint)
                            .padding(horizontal = 8.dp, vertical = 2.dp),
                    )
                }
            }
            if (detail != null) {
                Text(
                    detail,
                    style = JType.BodySm,
                    color = JColors.TextMuted,
                    maxLines = if (singleLineDetail) 1 else Int.MAX_VALUE,
                    overflow = if (singleLineDetail) TextOverflow.Ellipsis else TextOverflow.Clip,
                )
            }
        }
        trailing?.invoke()
    }
}

/** A row of the design's grouped list: icon well, title (+ optional badge), one-line detail, optional value, chevron. */
@Composable
private fun SettingsNavRow(
    icon: ImageVector,
    title: String,
    detail: String,
    onClick: (() -> Unit)?,
    badge: String? = null,
    value: String? = null,
    switch: Pair<Boolean, (Boolean) -> Unit>? = null,
) {
    SettingsItem(
        title = title,
        detail = detail,
        modifier = if (onClick == null) Modifier else Modifier.clickable(role = Role.Button, onClick = onClick),
        verticalPadding = 10.dp,
        leading = {
            SettingsIconWell {
                Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp), tint = JColors.Cyan)
            }
        },
        titleBadge = badge,
        trailing = {
            if (value != null) Text(value, style = JType.BodySm, color = JColors.TextMuted, maxLines = 1)
            if (switch != null) androidx.compose.material3.Switch(checked = switch.first, onCheckedChange = switch.second)
            if (onClick != null) SettingsChevron()
        },
    )
}

/** The Iris eye, "IRIS Local", the full tagline, and this phone's name (same header as Home). */
@Composable
private fun SettingsHeader() {
    IrisHeader()
}

@Composable
private fun SettingsSwitchRow(
    title: String,
    detail: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    SettingsItem(title = title, detail = detail) {
        Switch(
            checked = checked,
            onCheckedChange = onCheckedChange,
            modifier = Modifier.semantics { contentDescription = title },
        )
    }
}

@Composable
private fun SettingsActionRow(
    title: String,
    detail: String,
    action: String,
    onClick: () -> Unit,
) {
    SettingsItem(
        title = title,
        detail = detail,
        modifier = Modifier.clickable(
            role = Role.Button,
            onClickLabel = action,
            onClick = onClick,
        ),
        trailing = { SettingsChevron() },
    )
}

@Composable
private fun SettingsChevron() {
    Icon(
        Icons.Outlined.ChevronRight,
        contentDescription = null,
        modifier = Modifier.size(20.dp),
        tint = JColors.TextFaint,
    )
}

@Composable
private fun SettingsUpdateRow(
    state: SettingsUpdateState,
    onCheck: () -> Unit,
    onOpenRelease: (String) -> Unit,
) {
    val result = (state as? SettingsUpdateState.Finished)?.result
    val detail = when (state) {
        SettingsUpdateState.Idle -> null
        SettingsUpdateState.Checking -> "Checking for updates..."
        is SettingsUpdateState.Finished -> when (val finished = state.result) {
            AndroidUpdates.Result.UpToDate -> "${Branding.ASSISTANT} is up to date"
            AndroidUpdates.Result.Failed -> "Couldn't check for updates. Try again."
            is AndroidUpdates.Result.Available -> "${Branding.ASSISTANT} ${finished.version} is available"
        }
    }

    SettingsItem(
        title = "Check for updates",
        detail = detail,
        singleLineDetail = false,
        modifier = Modifier.clickable(
            enabled = state != SettingsUpdateState.Checking,
            role = Role.Button,
            onClick = onCheck,
        ),
        trailing = { if (state != SettingsUpdateState.Checking) SettingsChevron() },
    )

    if (result is AndroidUpdates.Result.Available) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            val apk = result.apk
            Text(
                if (apk == null) "No APK with verified release metadata is listed"
                else "${apk.sizeBytes} bytes\nSHA-256: ${apk.sha256}",
                style = JType.BodySm,
                color = JColors.TextMuted,
            )
            SecondaryButton("Open release page", onClick = { onOpenRelease(result.releaseUrl) })
        }
    }
}
