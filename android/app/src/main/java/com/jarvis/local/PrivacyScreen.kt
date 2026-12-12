package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.outlined.Cloud
import androidx.compose.material.icons.outlined.Computer
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.LinkOff
import androidx.compose.material.icons.outlined.PhoneAndroid
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Hub
import androidx.compose.material.icons.outlined.NetworkCheck
import androidx.compose.material.icons.outlined.Science
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.TextButton
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Privacy and troubleshooting (IRIS Aurora). Only facts the app stands behind: what runs on the computer, approval
 * before risky actions, how the phone connects, where the data folder is, and what to try when the PC is unreachable
 * or the phone is not paired. [pcName] names the paired computer when known; [onTestLink] (the owner's wiring) adds the
 * "Test private link" button and row.
 */
@Composable
internal fun PrivacyScreen(
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
    pcName: String? = null,
    onTestLink: (() -> Unit)? = null,
    hasConversation: Boolean = false,
    onClearConversation: (() -> Unit)? = null,
    paired: Boolean = false,
    onForgetPc: (() -> Unit)? = null,
) {
    val pc = pcName?.takeIf { it.isNotBlank() } ?: "your computer"
    var confirmForget by rememberSaveable { mutableStateOf(false) }
    if (confirmForget && onForgetPc != null) {
        AlertDialog(
            onDismissRequest = { confirmForget = false },
            title = { Text("Forget this PC?") },
            text = {
                Text("This phone will delete its pairing key and the saved connection details for $pc, and stop working with it until you pair again. " +
                    "${pc.replaceFirstChar { it.uppercase() }} will still list this phone: to remove it there, open ${Branding.DESKTOP_APP} > My devices.")
            },
            confirmButton = { TextButton(onClick = { confirmForget = false; onForgetPc() }) { Text("Forget this PC") } },
            dismissButton = { TextButton(onClick = { confirmForget = false }) { Text("Keep it") } },
        )
    }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(
            Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text("Privacy and troubleshooting", style = JType.HeadlineMd.copy(fontSize = 20.sp, lineHeight = 28.sp),
                color = JColors.Text, modifier = Modifier.semantics { heading() })
            JCard {
                Text("Privacy", style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Fact(Icons.Outlined.Computer, "Models run on your PC", "$pc runs your prompts and files; this phone sends requests to it.")
                Fact(Icons.Outlined.VerifiedUser, "Approval before action", "${Branding.ASSISTANT} asks before risky actions.")
                Fact(Icons.Outlined.Hub, "How your phone connects",
                    "Private link over Tailscale, WireGuard, or a private network. Home Wi-Fi is optional: it works only after you switch it on at the PC, and only on private networks.")
                Fact(Icons.Outlined.Folder, "Your data folder", "It is on your PC, not on this phone.")
                Row(
                    Modifier.fillMaxWidth().background(JColors.CardHigh, RoundedCornerShape(6.dp)).padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(Icons.Outlined.Science, contentDescription = null, tint = JColors.Violet, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(12.dp))
                    Text("Hey ${Branding.ASSISTANT} is experimental", style = JType.Section.copy(fontSize = 12.sp, letterSpacing = 0.sp), color = JColors.TextMuted)
                }
            }
            JCard {
                Text("Your data", style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Fact(Icons.Outlined.PhoneAndroid, "On this phone",
                    "The key that pairs it with $pc (in Android's secure storage), $pc's address and your settings. " +
                        "Your Ask conversation is not saved on the phone.")
                Fact(Icons.Outlined.Computer, "On your PC", "Your prompts, your files and the record of what ${Branding.ASSISTANT} did stay in the data folder on the PC.")
                Fact(Icons.Outlined.Cloud, "Cloud AI",
                    "Used only if you set up a cloud model. When the PC can't be reached, the phone offers it for text you share to ${Branding.ASSISTANT}, and asks first.")
                if (onClearConversation != null && hasConversation) {
                    SecondaryButton("Clear this conversation", onClearConversation, Modifier.fillMaxWidth(),
                        icon = { Icon(Icons.Outlined.DeleteOutline, contentDescription = null, modifier = Modifier.size(18.dp)) })
                }
                if (onForgetPc != null && paired) {
                    SecondaryButton("Forget this PC", { confirmForget = true }, Modifier.fillMaxWidth(),
                        icon = { Icon(Icons.Outlined.LinkOff, contentDescription = null, modifier = Modifier.size(18.dp)) })
                }
            }
            Text("Troubleshooting", style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
                Column {
                    Accordion("Phone can't reach PC",
                        "Check that $pc is on and awake, and that Tailscale (or your private network) is connected on both the phone and the PC. " +
                            "Then open Devices and try again.")
                    HorizontalDivider(color = JColors.Line)
                    Accordion("Not paired",
                        "Open ${Branding.DESKTOP_APP} on your PC, go to My devices, then Pair a new device. Scan its QR code or type the 6-digit code, " +
                            "and confirm the check code matches. If it doesn't match, cancel and start again with a fresh code.")
                    if (onTestLink != null) {
                        HorizontalDivider(color = JColors.Line)
                        Accordion("Test private link", "Run a link check between this phone and $pc.")
                    }
                }
            }
        }
        if (onTestLink != null) {
            PrimaryButton("Test private link", onTestLink, Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
                icon = { Icon(Icons.Outlined.NetworkCheck, contentDescription = null, modifier = Modifier.size(20.dp)) })
        }
    }
}

@Composable
private fun Fact(icon: ImageVector, title: String, body: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(icon, contentDescription = null, tint = JColors.Cyan, modifier = Modifier.padding(top = 2.dp).size(20.dp))
        Column {
            Text(title, style = JType.Label.copy(fontSize = 15.sp, lineHeight = 20.sp), color = JColors.Text)
            Text(body, style = JType.BodySm.copy(fontSize = 12.sp, lineHeight = 16.sp), color = JColors.TextMuted)
        }
    }
}

@Composable
private fun Accordion(title: String, body: String) {
    var open by rememberSaveable(title) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().clickable { open = !open }.padding(horizontal = 16.dp, vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(title, style = JType.Label.copy(fontSize = 15.sp, fontWeight = FontWeight.Medium), color = JColors.Text, modifier = Modifier.weight(1f))
            Icon(if (open) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore, contentDescription = if (open) "Collapse" else "Expand", tint = JColors.TextMuted)
        }
        if (open) Text(body, style = JType.BodySm.copy(fontSize = 12.sp, lineHeight = 16.sp), color = JColors.TextMuted, modifier = Modifier.padding(top = 6.dp))
    }
}
