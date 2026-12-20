package com.jarvis.local

import android.graphics.Bitmap
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Everything the lock-screen control screen shows. */
data class LockControlUi(
    val fingerprint: String? = null,
    val fingerprintError: Boolean = false,
    val availability: LockControl.Availability? = null,
    val frame: Bitmap? = null,
    val frameProblem: LockControl.Outcome? = null,
    val sending: Boolean = false,
    val note: String? = null,
    /** The PC's lock screen typing key as the PC offers it now (130 hex digits), and the one this phone trusts. */
    val helperKey: String? = null,
    val pinnedKey: String? = null,
) {
    /** Why nothing can be done at all right now (null when viewing and control are on and a frame can show). */
    val blocker: String?
        get() = LockControl.offProblem(control = true, availability = availability)?.text

    /** Taps and keys are possible: control is on (as far as the PC says) and a lock screen is on view. */
    val canControl: Boolean
        get() = blocker == null && frame != null && fingerprint != null
}

private val KEY_LABELS = mapOf(
    "enter" to "Enter", "tab" to "Tab", "esc" to "Esc", "backspace" to "⌫",
    "left" to "←", "up" to "↑", "right" to "→", "down" to "↓",
)

@Composable
internal fun LockControlScreen(
    state: LockControlUi,
    onBack: () -> Unit,
    onTap: (Int, Int) -> Unit,
    onKey: (String) -> Unit,
    onTrustKey: (String) -> Unit = {},
) {
    Column(
        Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = JColors.Text) }
            Text("PC lock screen", Modifier.semantics { heading() }, style = JType.HeadlineMd, color = JColors.Text)
        }
        FingerprintCard(state)
        TypingKeyCard(state, onTrustKey)
        Banner(state)

        // The lock screen: a tap on it is a tap on the PC (letterboxing is accounted for in LockControl.mapTap).
        Box(
            Modifier.fillMaxWidth().weight(1f).background(JColors.Card, RoundedCornerShape(12.dp)),
            contentAlignment = Alignment.Center,
        ) {
            val frame = state.frame
            if (frame == null) {
                Text(
                    if (state.frameProblem == null && state.blocker == null) "Waiting for the lock screen…" else "No picture",
                    style = JType.BodyMd, color = JColors.TextFaint,
                )
            } else {
                var size by remember { mutableStateOf(IntSize.Zero) }
                Image(
                    bitmap = frame.asImageBitmap(),
                    contentDescription = "The PC's lock screen. Tap to tap on the PC.",
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize().onSizeChanged { size = it }
                        .pointerInput(frame.width, frame.height, state.canControl) {
                            if (!state.canControl) return@pointerInput
                            detectTapGestures { offset ->
                                LockControl.mapTap(offset.x, offset.y, size.width.toFloat(), size.height.toFloat(), frame.width, frame.height)
                                    ?.let { (x, y) -> onTap(x, y) }
                            }
                        },
                )
            }
        }

        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(LockControl.KEYS) { key ->
                SecondaryButton(
                    KEY_LABELS[key] ?: key, onClick = { onKey(key) },
                    enabled = state.canControl && !state.sending,
                    modifier = Modifier.semantics { contentDescription = "Press ${key} on the PC" },
                )
            }
        }

        Text(
            "Typing from the phone isn't available yet. To enter a PIN, tap the numbers on the lock screen's own PIN pad above.",
            Modifier.padding(bottom = 8.dp), style = JType.BodySm, color = JColors.TextFaint,
        )
    }
}

/** This phone's security key fingerprint, large: the enrolment script on the PC asks for exactly this. */
@Composable
private fun FingerprintCard(state: LockControlUi) {
    JCard(Modifier.fillMaxWidth()) {
        Text("This phone's security key", style = JType.Section, color = JColors.TextMuted)
        Text(
            state.fingerprint ?: if (state.fingerprintError) "Not available" else "…",
            Modifier.padding(vertical = 4.dp).semantics { contentDescription = "Security key fingerprint ${state.fingerprint.orEmpty()}" },
            style = JType.HeadlineMd.copy(fontFamily = FontFamily.Monospace, fontSize = 22.sp),
            color = JColors.CyanSoft,
        )
        Text(
            "To allow this phone to tap and type on the lock screen, open ${Branding.DESKTOP_APP} on the PC, go to Settings > Lock screen > Enrol a phone, and type this when it asks.",
            style = JType.BodySm, color = JColors.TextFaint,
        )
    }
}

/**
 * The PC's lock screen typing key. A PIN typed on a UAC prompt is encrypted to THIS key, so it must be the helper's and not one a program
 * on the PC made up: the owner compares the fingerprint below with the one the PC's elevated enrolment window prints (Settings > Lock
 * screen > Show typing key) and only then trusts it. A key that later changes is never trusted without asking again.
 */
@Composable
private fun TypingKeyCard(state: LockControlUi, onTrust: (String) -> Unit) {
    val offered = state.helperKey?.let { HelperKey.parse(it) }
    if (offered == null && state.pinnedKey == null) return
    val offeredHex = offered?.let { HelperKey.hex(it) }
    val trusted = state.pinnedKey != null && (offeredHex == null || state.pinnedKey == offeredHex)
    val shown = offered ?: state.pinnedKey?.let { HelperKey.parse(it) }
    var typed by remember { mutableStateOf("") }
    JCard(Modifier.fillMaxWidth()) {
        Text("Typing a PIN on the PC", style = JType.Section, color = JColors.TextMuted)
        // Not shown while untrusted: the owner types what the PC's own window prints, so it cannot be copied from here into the box.
        if (shown != null && trusted) Text(
            HelperKey.fingerprint(shown),
            Modifier.padding(vertical = 4.dp).semantics { contentDescription = "PC typing key fingerprint ${HelperKey.fingerprint(shown)}" },
            style = JType.HeadlineMd.copy(fontFamily = FontFamily.Monospace, fontSize = 22.sp),
            color = if (trusted) JColors.CyanSoft else JColors.Amber,
        )
        Text(
            when {
                trusted && offered == null -> "Trusted. The PC didn't answer just now, so its key could not be checked again."
                trusted -> "Trusted. What you type as a PIN on a Windows prompt is encrypted to this key, so only the PC's lock screen helper can read it."
                state.pinnedKey != null ->
                    "This PC's key CHANGED since you trusted it. Trust the new one only if you just repaired or reinstalled unlock on the PC."
                else -> "Not trusted yet."
            } + if (trusted) "" else " On the PC open ${Branding.DESKTOP_APP} > Settings > Lock screen > Show typing key, approve the Windows prompt, and TYPE here the fingerprint that window prints.",
            style = JType.BodySm, color = JColors.TextFaint,
        )
        if (!trusted && offeredHex != null) {
            androidx.compose.foundation.text.BasicTextField(
                typed, { typed = it }, Modifier.fillMaxWidth().background(JColors.Card, RoundedCornerShape(8.dp)).padding(12.dp),
                textStyle = JType.BodyMd.copy(color = JColors.Text, fontFamily = FontFamily.Monospace), singleLine = true,
                cursorBrush = androidx.compose.ui.graphics.SolidColor(JColors.Cyan),
                decorationBox = { inner -> androidx.compose.foundation.layout.Box { if (typed.isEmpty()) Text("Fingerprint from the PC window", style = JType.BodyMd, color = JColors.TextFaint); inner() } },
            )
            // The whole fingerprint is typed and compared by the phone, so a look-alike key that matches only a few groups is not accepted.
            val matches = HelperKey.sameFingerprint(typed, HelperKey.fingerprint(offered!!))
            androidx.compose.material3.TextButton(onClick = { onTrust(offeredHex) }, enabled = matches) {
                Text(if (state.pinnedKey != null) "Trust the new key" else "Trust this key", color = if (matches) JColors.Cyan else JColors.TextFaint)
            }
        }
    }
}

/** One plain line about what is wrong or what just failed; a green chip when all is well. */
@Composable
private fun Banner(state: LockControlUi) {
    val problem: String? = state.blocker
        ?: when (val outcome = state.frameProblem) {
            null -> null
            is LockControl.Outcome.Done -> null
            is LockControl.Outcome.Failed -> if (outcome.problem == LockControl.Problem.TooFast) null else outcome.problem.text
            is LockControl.Outcome.Refused -> outcome.message
        }
    val shown = state.note ?: problem
    if (shown != null) {
        Text(shown, Modifier.fillMaxWidth().background(JColors.AmberTint, RoundedCornerShape(8.dp)).padding(10.dp)
            .semantics { contentDescription = shown }, style = JType.BodySm, color = JColors.Amber)
    } else if (state.frame != null) {
        StatusChip(if (state.availability?.controlOn == true) "Tap, press keys or type" else "Viewing only", Tone.Ok)
    }
}
