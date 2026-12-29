package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Laptop
import androidx.compose.material.icons.outlined.Wifi
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.selection.selectable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.material.icons.outlined.PhoneAndroid
import androidx.compose.material.icons.outlined.SmartScreen
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

/**
 * Devices, laid out as in the approved IRIS Aurora design: the Iris header, "Devices / Paired with <phone>" with Add PC,
 * the PC card (route chip, "Connected over private link", Test private link, Files) and the Connection route card
 * (private link as the default, home Wi-Fi/LAN optional and off by default). The readings, remote controls and this
 * phone's status stay below as before.
 *
 * [lanEnabled] / [onLanChange]: the home Wi-Fi/LAN setting lives on the PC; the switch is shown only when the caller
 * can read and change it. [onAddPc] defaults to opening the setup screen.
 */
@Composable
internal fun DevicesScreen(
    state: DevicesState,
    pcLoad: ShellLoadState,
    onPhoneScreen: () -> Unit,
    onPcScreen: () -> Unit,
    onPcTools: () -> Unit,
    onPcClipboard: (() -> Unit)? = null,
    onPcFiles: (() -> Unit)? = null,
    pcLocked: Boolean = false,
    unlockReady: Boolean = true,
    onUnlock: () -> Unit = {},
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
    onLockScreen: (() -> Unit)? = null,
    onClaudeCodex: (() -> Unit)? = null,
    onAddPc: (() -> Unit)? = null,
    lanEnabled: Boolean? = null,
    onLanChange: ((Boolean) -> Unit)? = null,
    pcs: List<PcBook.Pc> = emptyList(),
    onUsePc: (String) -> Unit = {},
    onRenamePc: (String, String) -> Unit = { _, _ -> },
    onForgetPc: (String) -> Unit = {},
) {
    val context = LocalContext.current
    val paired = remember { try { Iris.deviceKey(context) != null } catch (_: Exception) { false } }
    val route = remember(state) {
        try {
            val (kind, at) = RouteMemory.saved(context)
            val offline = try {
                val manager = context.getSystemService(android.net.ConnectivityManager::class.java)
                manager?.getNetworkCapabilities(manager.activeNetwork) == null
            } catch (_: Exception) { false }
            RoutePlan.describe(paired, kind, if (offline) RoutePlan.OFFLINE else "online",
                System.currentTimeMillis() - at)
        } catch (_: Exception) { null }
    }
    val addPc = onAddPc ?: { if (paired) SetupActivity.addPc(context) else SetupActivity.launch(context, SetupGuide.Step.CONNECT) }  // the pairing steps, not the setup status page

    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        DevicesHeader()
        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            item {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Devices", Modifier.semantics { heading() }, style = JType.HeadlineLg,
                            color = JColors.Text, maxLines = 1)
                        Text(when {
                            !paired -> "Not paired yet"
                            route != null && !route.ok -> "Paired, but the PC is not reachable right now"
                            else -> "Paired with your PC"
                        },
                            style = JType.BodySm, color = JColors.TextMuted, maxLines = 2,
                            overflow = TextOverflow.Ellipsis)
                    }
                    Spacer(Modifier.width(8.dp))
                    PrimaryButton("Add PC", addPc, Modifier.height(36.dp),
                        icon = { Icon(Icons.Outlined.Add, contentDescription = null, modifier = Modifier.size(16.dp)) })
                }
            }
            item {
                PcRouteCard(pcs.firstOrNull { it.current }?.name ?: "Your PC", route, onTest = onRetry, onFiles = onPcTools)
            }
            if (pcs.isNotEmpty()) item(key = "pcs") { PcsCard(pcs, onUsePc, onRenamePc, onForgetPc) }
            if (paired) item(key = "pc-live") { PcLiveCard() }
            item {
                ConnectionRouteCard(route)
            }
            shellLoadItem(
                state = pcLoad,
                empty = state.pc.isEmpty(),
                loadingText = "Loading PC status…",
                emptyText = "No PC readings",
                errorText = "Could not load PC status",
                onRetry = onRetry,
            )
            if (pcLocked) item {
                JCard(Modifier.fillMaxWidth()) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Icon(Icons.Outlined.Lock, null, tint = JColors.Cyan)
                        Column(Modifier.weight(1f)) {
                            Text("The PC is locked", style = JType.HeadlineMd, color = JColors.Text)
                            Text(if (unlockReady) "Unlock it with the PIN saved on the PC." else "Unlock isn't set up on the PC yet: open ${Branding.DESKTOP_APP} > Settings > Lock screen > Set up unlock.", style = JType.BodySm, color = JColors.TextMuted)
                        }
                        if (unlockReady) PrimaryButton("Unlock", onUnlock)
                    }
                }
            }
            item {
                PcCard(state.pc)
            }
            item {
                SectionLabel("Remote controls")
            }
            item {
                Row(
                    Modifier.fillMaxWidth().height(IntrinsicSize.Min),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    DeviceAction("PC live screen", Icons.Outlined.DesktopWindows, onPcScreen,
                        Modifier.weight(1f).fillMaxHeight())
                    DeviceAction("Files on the PC", Icons.Outlined.Folder, onPcFiles ?: onPcTools,
                        Modifier.weight(1f).fillMaxHeight())
                }
            }
            item {
                Row(
                    Modifier.fillMaxWidth().height(IntrinsicSize.Min),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    DeviceAction("PC tools", Icons.Outlined.Build, onPcClipboard ?: onPcTools,
                        Modifier.weight(1f).fillMaxHeight())
                    DeviceAction("Phone screen on the PC", Icons.Outlined.SmartScreen, onPhoneScreen,
                        Modifier.weight(1f).fillMaxHeight())
                }
            }
            if (onLockScreen != null) item {
                Row(
                    Modifier.fillMaxWidth().height(IntrinsicSize.Min),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    DeviceAction("PC lock screen", Icons.Outlined.Lock, onLockScreen, Modifier.weight(1f).fillMaxHeight())
                    if (onClaudeCodex != null) DeviceAction("Claude & Codex", Icons.Outlined.Terminal, onClaudeCodex,
                        Modifier.weight(1f).fillMaxHeight())
                    else Spacer(Modifier.weight(1f))
                }
            }
            if (onLockScreen == null && onClaudeCodex != null) item {
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    DeviceAction("Claude & Codex", Icons.Outlined.Terminal, onClaudeCodex, Modifier.weight(1f).fillMaxHeight())
                    Spacer(Modifier.weight(1f))
                }
            }
            item {
                JCard(Modifier.fillMaxWidth(), padding = PaddingValues(14.dp)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        DeviceIcon(Icons.Outlined.PhoneAndroid, compact = true)
                        DeviceHeading("This phone")
                    }
                    if (state.phone.isEmpty()) {
                        Text("Phone status unavailable", style = JType.BodySm, color = JColors.TextMuted)
                    } else {
                        ReadingGrid(state.phone)
                    }
                }
            }
        }
    }
}

/** The Iris eye, "IRIS Local", the full tagline, and this phone's name on the right (same as Home). */
@Composable
private fun DevicesHeader() {
    IrisHeader()
}

/** True when the route that last worked is the home network (the optional route), not the private link. */
private fun isHomeRoute(route: RoutePlan.Status?) = route?.label == "Home Wi-Fi"

/** The PC card of the design: name, route chip, the connection line and the two quick buttons. */
@Composable
private fun PcRouteCard(name: String, route: RoutePlan.Status?, onTest: () -> Unit, onFiles: () -> Unit) {
    JCard(Modifier.fillMaxWidth(), border = JColors.Cyan.copy(alpha = 0.6f)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
            Icon(Icons.Outlined.Laptop, contentDescription = null, modifier = Modifier.size(24.dp), tint = JColors.Cyan)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(name, Modifier.semantics { heading() }, style = JType.HeadlineMd, color = JColors.Text,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                val (line, ok) = when {
                    route == null -> "Checking the connection…" to false
                    !route.ok -> route.label to false
                    isHomeRoute(route) -> "Last reached over home Wi-Fi (optional)" to true
                    else -> "Last reached over private link" to true
                }
                Text(line, style = JType.BodySm, color = if (ok) JColors.CyanSoft else JColors.Amber)
            }
            if (route != null && route.ok) {
                Spacer(Modifier.width(8.dp))
                StatusChip(route.label, Tone.Info, dot = false)
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PrimaryButton("Test private link", onTest, Modifier.weight(1f), compact = true)
            SecondaryButton("Files", onFiles, Modifier.weight(1f),
                icon = { Icon(Icons.Outlined.Folder, contentDescription = null, modifier = Modifier.size(18.dp)) })
        }
    }
}

/** The PCs this phone is paired with. One is in use at a time; the others keep their own key and are one tap away. */
@Composable
private fun PcsCard(pcs: List<PcBook.Pc>, onUse: (String) -> Unit, onRename: (String, String) -> Unit, onForget: (String) -> Unit) {
    var menuFor by remember { mutableStateOf<String?>(null) }
    var renaming by remember { mutableStateOf<PcBook.Pc?>(null) }
    var forgetting by remember { mutableStateOf<PcBook.Pc?>(null) }
    var switching by remember { mutableStateOf(false) }
    JCard(Modifier.fillMaxWidth()) {
        Text("Your PCs", Modifier.semantics { heading() }, style = JType.HeadlineMd, color = JColors.Text)
        pcs.forEach { pc ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(pc.name, style = JType.BodyMd.copy(fontWeight = FontWeight.Medium), color = JColors.Text, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                    Text(pc.address.removePrefix("https://"), style = JType.BodySm, color = JColors.TextMuted, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                }
                Spacer(Modifier.width(8.dp))
                if (pc.current) StatusChip("In use", Tone.Ok)
                else SecondaryButton("Use", { switching = true; onUse(pc.id) }, enabled = !switching)
                Box {
                    androidx.compose.material3.IconButton(onClick = { menuFor = pc.id }) {
                        Icon(Icons.Outlined.MoreVert, contentDescription = "More for ${pc.name}", tint = JColors.TextMuted)
                    }
                    androidx.compose.material3.DropdownMenu(expanded = menuFor == pc.id, onDismissRequest = { menuFor = null }) {
                        androidx.compose.material3.DropdownMenuItem(text = { Text("Rename") }, onClick = { menuFor = null; renaming = pc })
                        androidx.compose.material3.DropdownMenuItem(text = { Text("Forget this PC") }, onClick = { menuFor = null; forgetting = pc })
                    }
                }
            }
        }
        Text("Another PC: tap Add PC above. Another phone: install Iris on it, then on the PC open Iris > My devices > Pair a new " +
            "device. A PC can have several phones and tablets.", style = JType.BodySm, color = JColors.TextFaint)
    }
    renaming?.let { pc ->
        var name by remember(pc.id) { mutableStateOf(pc.name) }
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { renaming = null },
            title = { Text("Rename PC") },
            text = { androidx.compose.material3.OutlinedTextField(name, { name = it.take(40) }, singleLine = true, label = { Text("Name on this phone") }) },
            dismissButton = { androidx.compose.material3.TextButton({ renaming = null }) { Text("Cancel") } },
            confirmButton = { androidx.compose.material3.TextButton({ renaming = null; onRename(pc.id, name) }, enabled = PcBook.cleanName(name).isNotEmpty()) { Text("Save") } },
        )
    }
    forgetting?.let { pc ->
        val next = pcs.firstOrNull { !it.current }?.name
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { forgetting = null },
            title = { Text("Forget ${pc.name}?") },
            text = { Text("This phone deletes its key for that PC. To use it again you pair again. Also remove this phone on that PC: Iris > My devices." +
                (if (pc.current && next != null) " This phone then uses $next." else "")) },
            dismissButton = { androidx.compose.material3.TextButton({ forgetting = null }) { Text("Cancel") } },
            confirmButton = { androidx.compose.material3.TextButton({ forgetting = null; onForget(pc.id) }) { Text("Forget") } },
        )
    }
}

/** "Connection route": the phone's own choice. Private link only never uses the home Wi-Fi; Home Wi-Fi when available also tries it
 *  (faster at home) once the PC's own switch for it is on (that switch is this-PC-only, so it is turned on at the PC). */
@Composable
private fun ConnectionRouteCard(route: RoutePlan.Status?) {
    val context = androidx.compose.ui.platform.LocalContext.current
    var homeAllowed by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(LanClient.homeAllowed(context)) }
    val onHome = isHomeRoute(route)
    @Composable
    fun Choice(selected: Boolean, title: String, subtitle: String, badge: String?, onClick: () -> Unit) {
        Row(
            Modifier.fillMaxWidth()
                .clip(RoundedCornerShape(8.dp))
                .then(if (selected) Modifier.background(JColors.CyanTint.copy(alpha = 0.08f)) else Modifier)
                .border(1.dp, if (selected) JColors.Cyan else JColors.Line, RoundedCornerShape(8.dp))
                .selectable(selected = selected, role = androidx.compose.ui.semantics.Role.RadioButton, onClick = onClick)
                .padding(horizontal = 10.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(18.dp).border(2.dp, if (selected) JColors.Cyan else JColors.Line, CircleShape).padding(3.dp)
                .background(if (selected) JColors.Cyan else Color.Transparent, CircleShape))
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(title, style = JType.BodyMd.copy(fontWeight = FontWeight.Medium), color = JColors.Text)
                Text(subtitle, style = JType.BodySm, color = JColors.TextMuted)
            }
            if (badge != null) { Spacer(Modifier.width(8.dp)); StatusChip(badge, Tone.Info, dot = false) }
        }
    }
    JCard(Modifier.fillMaxWidth()) {
        Text("Connection route", Modifier.semantics { heading() }, style = JType.HeadlineMd, color = JColors.Text)
        Text("How this phone reaches your PC. Your choice applies to this phone only.", style = JType.BodySm, color = JColors.TextMuted)
        val link = when (route?.label) { "Tunnel" -> "WireGuard tunnel"; "Tailscale" -> "Tailscale"; else -> "WireGuard tunnel or Tailscale" }
        Choice(!homeAllowed, "Private link only", "Always through your private link ($link). Works anywhere.",
            if (route != null && route.ok && !onHome) "Active" else null) {
            homeAllowed = false; LanClient.setHomeAllowed(context, false)
        }
        Choice(homeAllowed, "Home Wi-Fi when available", "Faster at home, private networks only. Falls back to the private link.",
            if (onHome) "Active" else null) {
            homeAllowed = true; LanClient.setHomeAllowed(context, true)
        }
        if (homeAllowed && !onHome) Text("The PC must also have its home Wi-Fi connection switched on: in Iris on the PC, Devices, Pair.",
            style = JType.BodySm, color = JColors.TextFaint)
    }
}

@Composable
private fun PcCard(readings: List<DevicesState.Reading>) {
    val metrics = readings.filter { it.label != "Uptime" && it.label != "Active app" }
    JCard(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            DeviceIcon(Icons.Outlined.DesktopWindows)
            Column(Modifier.weight(1f)) {
                DeviceHeading("PC status")
                readings.filter { it.label == "Uptime" }.forEach {
                    Text("${it.label} ${it.value}", style = JType.BodySm, color = JColors.TextMuted)
                }
            }
            // Readings only come from a PC that answered: that is the "Online" of the design.
            StatusChip(
                text = if (readings.isNotEmpty()) "Online" else "No readings",
                tone = if (readings.isNotEmpty()) Tone.Ok else Tone.Neutral,
            )
        }
        ReadingGrid(metrics)
        readings.filter { it.label == "Active app" }.forEach {
            ReadingTile(it, Modifier.fillMaxWidth())
        }
    }
}

@Composable
private fun DeviceHeading(text: String) {
    Text(text, Modifier.semantics { heading() }, style = JType.HeadlineMd, color = JColors.Text)
}

@Composable
private fun DeviceIcon(icon: ImageVector, compact: Boolean = false) {
    Box(
        Modifier.size(if (compact) 32.dp else 40.dp)
            .background(JColors.CardHigh, RoundedCornerShape(8.dp)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = null, modifier = Modifier.size(if (compact) 18.dp else 22.dp),
            tint = JColors.CyanSoft)
    }
}

@Composable
private fun DeviceAction(label: String, icon: ImageVector, onClick: () -> Unit, modifier: Modifier) {
    ActionTile(
        label = label,
        onClick = onClick,
        icon = { Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp), tint = JColors.CyanSoft) },
        modifier = modifier.semantics { role = Role.Button },
    )
}

@Composable
private fun ReadingGrid(readings: List<DevicesState.Reading>) {
    if (readings.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        readings.chunked(2).forEach { pair ->
            Row(
                Modifier.fillMaxWidth().height(IntrinsicSize.Min),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                pair.forEach {
                    ReadingTile(it, Modifier.weight(1f).fillMaxHeight())
                }
                if (pair.size == 1) Spacer(Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ReadingTile(reading: DevicesState.Reading, modifier: Modifier) {
    Column(
        modifier.background(JColors.CardHigh, RoundedCornerShape(8.dp))
            .semantics(mergeDescendants = true) {}
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(reading.label, style = JType.Section, color = JColors.TextMuted)
        // "NVIDIA GeForce RTX ... · 54 °C": the temperature is the value, the GPU's name a quiet line under it.
        val parts = reading.value.split(" · ")
        if (reading.label == "GPU" && parts.size == 2) {
            Text(parts[1], style = JType.BodyMd, color = JColors.Text)
            Text(parts[0], style = JType.BodySm, color = JColors.TextFaint, maxLines = 1,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        } else {
            Text(reading.value, style = JType.BodyMd, color = JColors.Text)
        }
        readingFraction(reading)?.let { fraction ->
            Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(JColors.CardHighest)) {
                Box(Modifier.fillMaxWidth(fraction).fillMaxHeight().background(JColors.Cyan, CircleShape))
            }
        }
    }
}

private fun readingFraction(reading: DevicesState.Reading): Float? {
    val value = reading.value
    val fraction = when (reading.label) {
        "CPU", "Battery" -> {
            if (!value.endsWith('%')) return null
            val percent = value.dropLast(1).toDoubleOrNull() ?: return null
            percent / 100.0
        }
        "RAM" -> {
            if (!value.endsWith(" GiB")) return null
            val parts = value.removeSuffix(" GiB").split(" / ", limit = 2)
            val used = parts.first().toDoubleOrNull() ?: return null
            val total = parts.getOrNull(1)?.toDoubleOrNull() ?: return null
            if (!total.isFinite() || total <= 0.0) return null
            used / total
        }
        else -> return null
    }
    return fraction.takeIf { it in 0.0..1.0 }?.toFloat()
}
