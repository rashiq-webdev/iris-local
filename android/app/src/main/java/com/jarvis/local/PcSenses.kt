package com.jarvis.local

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext

/** One running-or-not link to the PC (camera, microphone, system sound, or this phone's voice). Called on the main thread. */
internal interface PcSense {
    val running: Boolean
    val status: String
    val ended: String?
    fun start()
    fun stop()
}

internal enum class PcSenseKind(val title: String) {
    CAMERA("PC camera"), MIC("PC microphone"), SOUND("PC system sound"), TALK("Talk through PC")
}

/**
 * Owns the four PC streams so each keeps running while the user moves between screens, and every screen shows the same state.
 * Each stream is independent (the PC has a separate lock and grant for each). Pure logic: [create] makes the real streams in the
 * app and fakes in tests; [changed] is what each stream calls (on the main thread) when its state moves.
 */
internal class PcSenseHolder(private val create: (PcSenseKind, () -> Unit) -> PcSense) {
    companion object { val CALL = listOf(PcSenseKind.CAMERA, PcSenseKind.MIC, PcSenseKind.TALK) }
    private val senses = HashMap<PcSenseKind, PcSense>()
    private val listeners = LinkedHashSet<() -> Unit>()

    fun sense(kind: PcSenseKind): PcSense = senses.getOrPut(kind) { create(kind) { changed() } }

    fun running(kind: PcSenseKind): Boolean = senses[kind]?.running == true
    fun anyRunning(): Boolean = senses.values.any { it.running }

    fun start(kind: PcSenseKind) { sense(kind).start(); changed() }
    fun stop(kind: PcSenseKind) { senses[kind]?.stop(); changed() }

    /** Stops every running stream (leaving the app, or the Stop all button). Keeps each one's last close reason. */
    fun stopAll() {
        for (s in senses.values.toList()) if (s.running) s.stop()
        changed()
    }

    /** A PC call is the camera, the PC's microphone and Talk through PC together, like a video call (system sound is left out: it would echo). */
    fun callRunning(): Boolean = CALL.any { running(it) }
    fun stopCall() {
        for (k in CALL) senses[k]?.let { if (it.running) it.stop() }
        changed()
    }

    /** Talking out of the PC's speakers while the PC's sound plays on the phone feeds the phone's own voice back to it, late. */
    fun echoWarning(): String? =
        if (running(PcSenseKind.TALK) && running(PcSenseKind.SOUND))
            "Talk through PC and PC system sound are both on: your voice will come back to this phone a moment later. Use headphones, or switch one off."
        else null

    fun addListener(l: () -> Unit) { listeners.add(l) }
    fun removeListener(l: () -> Unit) { listeners.remove(l) }
    fun changed() { for (l in listeners.toList()) l() }
}

/** The app's one holder. Created on first use with the application context, so no screen owns a stream. */
internal object PcSenses {
    @Volatile private var holder: PcSenseHolder? = null

    fun holder(context: Context): PcSenseHolder {
        val app = context.applicationContext
        return holder ?: synchronized(this) {
            holder ?: PcSenseHolder { kind, onChange ->
                when (kind) {
                    PcSenseKind.CAMERA -> PcCamStream(app, onChange)
                    PcSenseKind.MIC -> PcAudioStream(app, PcAudioKind.MIC, onChange)
                    PcSenseKind.SOUND -> PcAudioStream(app, PcAudioKind.SOUND, onChange)
                    PcSenseKind.TALK -> PcTalkStream(app, onChange)
                }
            }.also { holder = it }
        }
    }

    /** For the activity's onStop/onDestroy: nothing is created when nothing ever ran. */
    fun stopAll() { holder?.stopAll() }
}

/** The holder, with this composition redrawn whenever any stream changes. */
@Composable
internal fun rememberPcSenses(): PcSenseHolder {
    val context = LocalContext.current
    val holder = remember { PcSenses.holder(context) }
    var tick by remember { mutableStateOf(0) }
    DisposableEffect(holder) {
        val l: () -> Unit = { tick++ }
        holder.addListener(l)
        onDispose { holder.removeListener(l) }
    }
    tick  // read so callers redraw
    return holder
}
