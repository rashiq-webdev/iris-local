package com.jarvis.local.companion.ui

import android.content.Context
import android.content.Intent
import android.os.FileObserver
import com.jarvis.local.Branding
import com.jarvis.local.companion.Availability
import com.jarvis.local.companion.CompanionActionReceiver
import com.jarvis.local.companion.CompanionState
import com.jarvis.local.companion.DiskTextFile
import com.jarvis.local.companion.EventStore
import com.jarvis.local.companion.Feature
import com.jarvis.local.companion.FeatureCategory
import com.jarvis.local.companion.FeatureRegistry
import com.jarvis.local.companion.FeatureTarget
import com.jarvis.local.companion.LocalActions
import java.io.File

/**
 * The one place the overlay touches the core lane's classes (FeatureRegistry, EventStore, CompanionActionReceiver).
 *
 * Cross-process note: the orb runs in the `:listener` process, the core's sync runs in the app process. The overlay
 * therefore never writes the core's files: it re-reads events.json when the file changes (FileObserver, no polling)
 * and asks the core's own receiver (app process) to mark events read.
 */
object CoreAdapters {
    /** Built-in tiles first, then the user's pinned features (or the defaults) from the core registry. */
    fun shortcutSource(context: Context, config: () -> OrbConfig) = ShortcutSource {
        val builtIn = ShortcutSource.BUILT_IN.shortcuts()
        val ids = config().pinned.ifEmpty { DEFAULT_PINNED }
        val snapshot = try { CompanionState.snapshot(context, null, null) } catch (_: Exception) { null }
        val features = ids.mapNotNull { FeatureRegistry.get(it) }.map { f ->
            val status = snapshot?.let { FeatureRegistry.availability(f, it) }
            val reason = status?.takeIf { s -> !s.usable }?.reason?.ifBlank { "Not available right now" }
            Shortcut(FEATURE_PREFIX + f.id, f.title, glyph(f), f.summary.ifBlank { f.title }, unavailableReason = reason)
        }
        // One-tap actions the panel does itself; each is gated by the real availability of the feature it belongs to.
        val quick = QuickActionCatalog.all.map { q ->
            val status = q.feature?.let { FeatureRegistry.get(it) }?.let { f -> snapshot?.let { FeatureRegistry.availability(f, it) } }
            val reason = status?.takeIf { s -> !s.usable }?.reason?.ifBlank { "Not available right now" }
            Shortcut(q.id, q.label, q.glyph, q.description, needsConfirm = q.confirm != null, unavailableReason = reason)
        }
        builtIn + quick + features
    }

    /** Decides what a tapped feature tile does: a local action, or "open the app at this feature". */
    fun localAction(featureId: String): String? =
        (FeatureRegistry.get(featureId)?.target as? FeatureTarget.LocalAction)?.actionId?.takeIf { it in LocalActions.ALL }

    fun featureId(shortcutId: String): String? = shortcutId.removePrefix(FEATURE_PREFIX).takeIf { shortcutId.startsWith(FEATURE_PREFIX) }

    fun updateSource(context: Context): UpdateSource = FileUpdateSource(context.applicationContext)

    const val FEATURE_PREFIX = "feature:"
    private val DEFAULT_PINNED = listOf("claude_activity", "developer_approvals", "pc_status", "remote_desktop", "power_controls", "privacy_mode")

    private fun glyph(f: Feature) = when (f.category) {
        FeatureCategory.INTELLIGENCE -> "✦"; FeatureCategory.REMOTE_PC -> "▭"; FeatureCategory.CONNECT -> "⇄"
        FeatureCategory.PRODUCTIVITY -> "✓"; FeatureCategory.SAFETY -> "■"
    }

    @Suppress("unused") private val keepImport = Availability.AVAILABLE
}

/** Reads the core's events file on demand (fresh when it changed on disk). Read only. */
class FileUpdateSource(private val context: Context) : UpdateSource {
    private val dir = File(context.filesDir, "companion")
    private val file = File(dir, "events.json")
    private var store: EventStore? = null
    private var stamp = Long.MIN_VALUE
    private val clock = { System.currentTimeMillis() }

    @Synchronized private fun fresh(): EventStore {
        val modified = if (file.exists()) file.lastModified() else -1L
        val current = store
        if (current != null && modified == stamp) return current
        stamp = modified
        return EventStore(DiskTextFile(file), allowedOrigins = { setOf("pc") }).also { store = it }
    }

    override fun unreadCount(): Int = try { fresh().unreadCount() } catch (_: Exception) { 0 }

    override fun items(limit: Int): List<UpdateItem> = try {
        val now = clock()
        // A locked phone shows no message text: only that something is waiting.
        val locked = context.getSystemService(android.app.KeyguardManager::class.java)?.isDeviceLocked == true
        fresh().visible().take(limit).map { s ->
            val e = s.event
            if (locked) UpdateItem(e.id, "Update", "Unlock your phone to read it.", ago(now - e.timeMs), s.read)
            else if (e.private) UpdateItem(e.id, "Private update", "Open ${Branding.ASSISTANT} to read it.", ago(now - e.timeMs), s.read)
            else UpdateItem(e.id, e.title, e.body, ago(now - e.timeMs), s.read)
        }
    } catch (_: Exception) { emptyList() }

    override fun markRead(id: String) = send(id)

    override fun markAllRead() {
        try { fresh().visible().filter { !it.read }.forEach { send(it.id) } } catch (_: Exception) { }
    }

    private fun send(id: String) {
        // Explicit, same-package broadcast to the core's receiver (app process, owns the store and the outbox).
        val intent = Intent(CompanionActionReceiver.READ).setClass(context, CompanionActionReceiver::class.java)
            .putExtra(CompanionActionReceiver.EXTRA_ID, id)
        try { context.sendBroadcast(intent) } catch (_: Exception) { }
    }

    @Suppress("DEPRECATION")
    override fun observe(onChange: () -> Unit): AutoCloseable {
        dir.mkdirs()
        val observer = object : FileObserver(dir.path, CLOSE_WRITE or MOVED_TO or DELETE) {
            override fun onEvent(event: Int, path: String?) { if (path == null || path.startsWith("events.json")) onChange() }
        }
        observer.startWatching()
        return AutoCloseable { observer.stopWatching() }
    }

    private fun ago(ms: Long): String {
        val s = (ms / 1000).coerceAtLeast(0)
        return when { s < 60 -> "Just now"; s < 3600 -> "${s / 60} min ago"; s < 86_400 -> "${s / 3600} h ago"; else -> "${s / 86_400} d ago" }
    }
}
