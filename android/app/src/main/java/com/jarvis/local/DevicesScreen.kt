package com.jarvis.local

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.material.icons.outlined.ContentPaste
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Lock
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

@Composable
internal fun DevicesScreen(
    state: DevicesState,
    pcLoad: ShellLoadState,
    onPhoneScreen: () -> Unit,
    onPcScreen: () -> Unit,
    onPcTools: () -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
    onLockScreen: (() -> Unit)? = null,
) {
    LazyColumn(
        modifier = modifier.fillMaxSize().background(JColors.Ground),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            ScreenHeader("Devices", modifier = Modifier.semantics { heading() })
        }
        item {
            PcCard(state.pc)
        }
        shellLoadItem(
            state = pcLoad,
            empty = state.pc.isEmpty(),
            loadingText = "Loading PC status…",
            emptyText = "No PC readings",
            errorText = "Could not load PC status",
            onRetry = onRetry,
        )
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
                DeviceAction("Files on the PC", Icons.Outlined.Folder, onPcTools,
                    Modifier.weight(1f).fillMaxHeight())
            }
        }
        item {
            Row(
                Modifier.fillMaxWidth().height(IntrinsicSize.Min),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                DeviceAction("Clipboard", Icons.Outlined.ContentPaste, onPcTools,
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
                DeviceHeading("PC")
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
