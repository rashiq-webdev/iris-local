package com.jarvis.local.companion.ui

import android.content.Context

/** What a finished quick action tells the person: one sentence, plus a few short lines (a status list, for example). */
data class QuickResult(val message: String, val lines: List<String> = emptyList()) {
    /** Bounded for the panel and the broadcast: at most 12 lines of 140 characters; control characters become spaces. */
    fun bounded() = QuickResult(clean(message, 200), lines.take(MAX_LINES).map { clean(it, 140) }.filter { it.isNotEmpty() })

    companion object {
        const val MAX_LINES = 12
        fun clean(text: String, limit: Int): String =
            text.map { if (it.isISOControl() && it != ' ') ' ' else it }.joinToString("").trim().take(limit)
    }
}

/**
 * One thing the panel does itself in one tap, without opening the app. Every action is an explicit user tap, uses the
 * paired-device key and the PC's permission broker exactly like the app, and ends in a [QuickResult]. Result text from
 * the PC or other apps is data: it is shown as plain text, never acted on.
 *
 * [feature]: the Companion feature whose real availability (pairing, PC grant, switches) gates the tile.
 * [confirm]: null = runs on the first tap; otherwise the short question asked first (the second tap within a few
 * seconds confirms). Use it for anything consequential (locking the PC, changing what it shows).
 * [foreground]: needs one of this app's windows in front for a moment (clipboard read, file picker): run through
 * [CompanionActionActivity]. Otherwise [run] is called on a worker thread inside the service.
 */
interface QuickActionSpec {
    val id: String
    val label: String
    val glyph: String
    val description: String
    val feature: String?
    val confirm: String? get() = null
    val foreground: Boolean get() = false
    fun run(context: Context): QuickResult
}

/** Where the specs live: each lane adds its own list in its own file; this is the only place they are joined. */
object QuickActionCatalog {
    val all: List<QuickActionSpec> by lazy {
        ClipboardActions.all + RemotePcActions.all + ProductivityActions.all + ConnectActions.all
    }
    fun byId(id: String?): QuickActionSpec? = if (id == null) null else all.firstOrNull { it.id == id }
}

/** Tap once to ask, tap again within [WINDOW_MS] to do it. Pure, so it is tested. */
class QuickConfirm(private val clock: () -> Long = System::currentTimeMillis) {
    private var pendingId: String? = null
    private var since = 0L

    /** True when this tap should run the action (no confirmation needed, or it is the confirming second tap). */
    fun tap(spec: QuickActionSpec): Boolean {
        if (spec.confirm == null) return true
        val now = clock()
        if (pendingId == spec.id && now - since <= WINDOW_MS) { pendingId = null; return true }
        pendingId = spec.id; since = now
        return false
    }

    fun cancel() { pendingId = null }

    companion object { const val WINDOW_MS = 6_000L }
}

/** How a finished action is reported back to the orb (it runs in another process: a package-scoped broadcast). */
object QuickActionResult {
    const val ACTION = "com.jarvis.local.companion.QUICK_ACTION_RESULT"
    const val EXTRA_MESSAGE = "message"
    const val EXTRA_LINES = "lines"
}

/** The two clipboard actions (the phone's clipboard can only be read by the app that is in front: [foreground]). */
object ClipboardActions {
    private object ToPc : QuickActionSpec {
        override val id = "qa_clip_to_pc"; override val label = "Clipboard to PC"; override val glyph = "⇪"
        override val description = "Send what you copied on this phone to the PC's clipboard"
        override val feature = "clipboard_sharing"; override val foreground = true
        override fun run(context: Context): QuickResult {
            val text = try { com.jarvis.local.PhoneClipboard.read(context) } catch (_: Exception) { null }
            return QuickResult(clipboardToPc(text) { com.jarvis.local.PhoneClipboard.sendToPc(context, it) })
        }
    }

    private object FromPc : QuickActionSpec {
        override val id = "qa_clip_from_pc"; override val label = "PC clipboard here"; override val glyph = "⇩"
        override val description = "Copy the PC's clipboard onto this phone"
        override val feature = "clipboard_sharing"
        override fun run(context: Context) = QuickResult(com.jarvis.local.PhoneClipboard.getFromPc(context))
    }

    val all: List<QuickActionSpec> = listOf(ToPc, FromPc)

    /** One short sentence. Never contains clipboard text. */
    fun clipboardToPc(text: String?, send: (String) -> String): String =
        if (text.isNullOrEmpty()) "Nothing to send: the phone's clipboard is empty." else send(text)
}
