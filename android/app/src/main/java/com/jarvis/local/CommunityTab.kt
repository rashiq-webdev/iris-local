package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Computer
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/** The Community tab of the AI Hub: experimental community models installed on the PC (view and choose only). */
internal fun LazyListScope.communityItems(
    hub: AiHubState,
    state: AiHubUiState,
    busy: Boolean,
    onUse: (CommunityItem) -> Unit,
) {
    val community = state.community
    item(key = "community-banner") {
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(JColors.AmberTint)
                .border(1.dp, JColors.Amber, RoundedCornerShape(12.dp)).padding(12.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Icon(Icons.Outlined.Info, contentDescription = null, tint = JColors.Amber,
                modifier = Modifier.size(18.dp).padding(top = 1.dp))
            Text(CommunityModel.BANNER, style = JType.BodySm, color = JColors.Amber)
        }
    }
    if (community == null) {
        item(key = "community-state") {
            Text(state.communityError ?: "Loading community models", style = JType.BodyMd,
                color = if (state.communityError != null) JColors.Red else JColors.TextMuted,
                modifier = Modifier.padding(vertical = 8.dp).semantics { liveRegion = LiveRegionMode.Polite })
        }
    } else {
        item(key = "community-active") {
            Text(CommunityModel.activeSummary(hub, community).text,
                style = JType.BodyMd.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }
        val error = state.communityError
        if (error != null) {
            item(key = "community-error") { Text(error, style = JType.BodySm, color = JColors.Red) }
        }
        if (community.installedModels.isEmpty()) {
            item(key = "community-empty") {
                Text(CommunityModel.EMPTY, style = JType.BodyMd, color = JColors.TextMuted,
                    modifier = Modifier.padding(vertical = 4.dp))
            }
        }
        items(community.models, key = { "community-${it.id}" }) { item ->
            CommunityCard(item, hub.canManage, busy, onUse)
        }
        if (community.imports.isNotEmpty()) {
            item(key = "community-imports-title") {
                Text("IMPORTED ON YOUR PC", style = JType.Section, color = JColors.TextFaint,
                    modifier = Modifier.padding(top = 8.dp).semantics { heading() })
            }
            items(community.imports, key = { "import-${it.id}" }) { imp -> ImportRow(imp) }
        }
        item(key = "community-note") {
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Color(0xFF070E1C)).padding(12.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Icon(Icons.Outlined.Computer, contentDescription = null, tint = JColors.TextFaint,
                    modifier = Modifier.size(18.dp).padding(top = 1.dp))
                Text(CommunityModel.PC_ONLY_NOTE, style = JType.BodySm, color = JColors.TextMuted)
            }
        }
        if (!hub.canManage) {
            item(key = "community-grant") {
                Text("To choose one of these from this phone, allow \"Download, delete and switch AI models\" " +
                    "for it in ${Branding.DESKTOP_APP} > Devices.", style = JType.BodySm, color = JColors.TextMuted)
            }
        }
    }
}

@Composable
private fun CommunityCard(item: CommunityItem, canManage: Boolean, busy: Boolean, onUse: (CommunityItem) -> Unit) {
    Surface(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)),
        shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line),
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(item.name, style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                    maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                StatusChip("Experimental", Tone.Warn)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                for (badge in CommunityModel.badges(item)) {
                    Box(
                        Modifier.clip(RoundedCornerShape(4.dp)).background(JColors.CardHigh)
                            .padding(horizontal = 6.dp, vertical = 1.dp),
                    ) { Text(badge, style = JType.Section, color = JColors.TextFaint, maxLines = 1) }
                }
                StatusChip(CommunityModel.levelLabel(item.level), CommunityModel.levelTone(item.level), dot = false)
                if (item.active) StatusChip("Active", Tone.Ok)
            }
            val facts = listOfNotNull(
                item.publisher?.let { "Publisher: $it" },
                item.baseName?.let { "Based on $it" },
                item.licenseName?.let { "Licence: $it" },
                CommunityModel.sizeLine(item),
            )
            for (line in facts) Text(line, style = JType.BodySm, color = JColors.TextMuted)
            Text(CommunityModel.toolsLine(item), style = JType.BodySm, color = JColors.TextMuted)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(if (item.installed) "Installed on your PC" else "Not installed on your PC",
                    style = JType.BodySm, color = if (item.installed) JColors.Green else JColors.TextFaint,
                    modifier = Modifier.weight(1f))
                if (item.installed && !item.active) {
                    Spacer(Modifier.width(8.dp))
                    SecondaryButton("Use", { onUse(item) }, enabled = CommunityModel.canSelect(item, canManage) && !busy)
                }
            }
            if (!item.installed) {
                Text("Installing happens on your PC.", style = JType.BodySm, color = JColors.TextFaint)
            }
        }
    }
}

@Composable
private fun ImportRow(imp: CommunityImport) {
    JCard(Modifier.fillMaxWidth(), padding = PaddingValues(14.dp)) {
        Column(Modifier.semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(imp.name, style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                    maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                if (imp.active) StatusChip("Active", Tone.Ok)
            }
            Text(
                listOfNotNull(
                    CommunityModel.importKindLabel(imp.kind), CommunityModel.levelLabel(imp.level),
                    if (imp.installed) null else "Not installed",
                ).joinToString(" · "),
                style = JType.BodySm, color = JColors.TextMuted,
            )
        }
    }
}
