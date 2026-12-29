package com.jarvis.local.companion

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import com.jarvis.local.Iris
import com.jarvis.local.JarvisNotifications
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * The Companion's parts wired together for the running app (one per process): settings, features, events, sync,
 * notifications. Everything is created lazily and does nothing until the user enables the Companion.
 */
class CompanionRuntime private constructor(private val appContext: Context) {
    companion object {
        @Volatile private var instance: CompanionRuntime? = null
        fun get(context: Context): CompanionRuntime = instance ?: synchronized(this) {
            instance ?: CompanionRuntime(context.applicationContext).also { instance = it }
        }
    }

    private val kv = SharedPrefsStore(appContext.getSharedPreferences("jarvis_companion", Context.MODE_PRIVATE))
    private val dir = File(appContext.filesDir, "companion")
    val prefs = CompanionPrefs(kv)
    val features = FeatureLibrary(kv)
    val store = EventStore(DiskTextFile(File(dir, "events.json")), allowedOrigins = { prefs.current.authorizedSources })
    private val queue = OfflineQueue(DiskTextFile(File(dir, "outbox.json")))
    val notifier = CompanionNotifier(appContext)
    private val limiter = RateLimiter(kv)
    /** Replace to plug in a local summarizer later; nothing calls a model today. */
    @Volatile var summaries: SummaryProvider = SummaryProvider.NONE
    val sync = EventSync(store, queue, PcEventApi({ Iris.deviceKey(appContext) }))
    private val engine = NotifyEngine(store, { prefs.current }, ::policyEnv, limiter, notifier, kv, SummaryProvider { r -> summaries.summarize(r) })

    init {
        // Widgets, tile and shortcuts follow the event store: redrawn only when the unread count or favorites change.
        store.addListener {
            try {
                val access = com.jarvis.local.companion.access.CompanionAccess
                access.setUnread(appContext, store.unread.value)
                access.setFavorites(appContext, features.favorites().map { it.id })
            } catch (_: Exception) { }
        }
    }

    private fun policyEnv(): PolicyEnv {
        val now = System.currentTimeMillis()
        return PolicyEnv(now, NotificationPolicy.minuteOfDay(now), NotificationPolicy.dayOfWeek(now), notifier.interruption(),
            notifier.permitted(), legacyApprovalNotifications = true)
    }

    /** Whether the Companion should do anything at all: switched on by the user AND this phone is paired. */
    fun active() = prefs.current.enabled && Iris.deviceKey(appContext) != null

    private fun ownerId(): String {
        val key = Iris.deviceKey(appContext) ?: return ""
        val digest = MessageDigest.getInstance("SHA-256").digest((Iris.base + "|" + key).toByteArray())
        return digest.take(8).joinToString("") { "%02x".format(it) }
    }

    /** One sync + the notifications it allows. Call from a background thread (the worker does). */
    fun syncAndNotify(force: Boolean = false): SyncResult? {
        if (!active()) return null
        store.bindOwner(ownerId())
        notifier.createChannels()
        val result = sync.sync(force)
        if (result.mayNotify) engine.run()
        planWake()
        return result
    }

    /** A snooze or quiet hours ended: notify what is due from the phone's own copy. No network, works with the PC off. */
    fun notifyDue() {
        if (!active()) return
        store.bindOwner(ownerId())
        store.purgeExpired()
        store.refresh()
        engine.run()
        planWake()
    }

    /** Keep exactly one wake-up planned, for the next stored update that comes due (none when nothing waits). */
    @Synchronized private fun planWake() = CompanionScheduler.wakeAt(appContext, if (active()) engine.nextWakeMs() else null)

    // ---- the user's changes (UI calls these): local at once, delivered to the PC later
    fun markRead(ids: Collection<String>) { sync.markRead(ids); ids.forEach(notifier::cancel); CompanionHooks.requestSync(appContext) }
    fun markAllRead() { sync.markAllRead(); notifier.cancelAll(); CompanionHooks.requestSync(appContext) }
    fun dismiss(ids: Collection<String>) { sync.dismiss(ids); ids.forEach(notifier::cancel); CompanionHooks.requestSync(appContext) }
    fun snooze(id: String, untilMs: Long) { sync.snooze(id, untilMs); notifier.cancel(id); planWake(); CompanionHooks.requestSync(appContext) }

    /** Delete every Companion file and setting on this phone (the PC's copy is untouched). */
    fun deleteAllData() {
        notifier.cancelAll()
        CompanionScheduler.cancel(appContext)
        store.deleteAll(); queue.clear(); limiter.clear(); features.clear(); prefs.deleteAll()
        kv.put(NotifyEngine.DIGEST_KEY, null)
        dir.deleteRecursively()
    }

    fun snapshot(pcReachable: Boolean? = null, grants: Set<String>? = null): DeviceSnapshot = CompanionState.snapshot(appContext, pcReachable, grants)
}

/** Entry points for the rest of the app. */
object CompanionHooks {
    // WorkManager keeps scheduled work under these names across updates: a new name would leave the old work running too.
    private const val UNIQUE_NOW = "jarvis-companion-sync-now"

    /**
     * The existing connection (JarvisService's /app/events long-poll) saw a change: refresh the events. Coalesced:
     * several pings run one deferred sync. Does nothing while the Companion is off or the phone isn't paired.
     */
    fun onPcPing(context: Context) {
        val app = context.applicationContext
        if (!CompanionRuntime.get(app).active()) return
        requestSync(app)
    }

    /** Ask for one sync as soon as the network allows (WorkManager; no wake lock, no loop). */
    fun requestSync(context: Context) {
        val app = context.applicationContext
        if (!CompanionRuntime.get(app).active()) return
        val request = OneTimeWorkRequestBuilder<CompanionSyncWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()
        WorkManager.getInstance(app).enqueueUniqueWork(UNIQUE_NOW, ExistingWorkPolicy.KEEP, request)
    }
}

object CompanionScheduler {
    private const val UNIQUE_PERIODIC = "jarvis-companion-sync"
    private const val UNIQUE_WAKE = "jarvis-companion-wake"
    const val MIN_INTERVAL_MINUTES = 30L   // WorkManager's floor is 15; Doze/App Standby may delay it further

    /** Start (or stop) the periodic catch-up sync. Call when the user switches the Companion on or off, and at app start. */
    fun apply(context: Context, enabled: Boolean, intervalMinutes: Long = 60) {
        val manager = WorkManager.getInstance(context.applicationContext)
        if (!enabled) { manager.cancelUniqueWork(UNIQUE_PERIODIC); return }
        val request = PeriodicWorkRequestBuilder<CompanionSyncWorker>(maxOf(intervalMinutes, MIN_INTERVAL_MINUTES), TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).setRequiresBatteryNotLow(true).build())
            .build()
        manager.enqueueUniquePeriodicWork(UNIQUE_PERIODIC, ExistingPeriodicWorkPolicy.UPDATE, request)
    }

    /**
     * One local pass at [atMs] (null = none). No network constraint: it needs nothing from the PC. Inexact on purpose:
     * Doze may delay it to a maintenance window. REPLACE, so the newest plan wins; the wake worker plans the next one
     * as its very last step, when being replaced no longer matters.
     */
    fun wakeAt(context: Context, atMs: Long?) {
        val manager = WorkManager.getInstance(context.applicationContext)
        if (atMs == null) { manager.cancelUniqueWork(UNIQUE_WAKE); return }
        val request = OneTimeWorkRequestBuilder<CompanionWakeWorker>()
            .setInitialDelay((atMs - System.currentTimeMillis()).coerceAtLeast(0L), TimeUnit.MILLISECONDS).build()
        manager.enqueueUniqueWork(UNIQUE_WAKE, ExistingWorkPolicy.REPLACE, request)
    }

    fun cancel(context: Context) {
        val manager = WorkManager.getInstance(context.applicationContext)
        manager.cancelUniqueWork(UNIQUE_PERIODIC)
        manager.cancelUniqueWork("jarvis-companion-sync-now")
        manager.cancelUniqueWork(UNIQUE_WAKE)
    }
}

class CompanionSyncWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        val runtime = CompanionRuntime.get(applicationContext)
        return when (val result = try { runtime.syncAndNotify() } catch (_: Exception) { SyncResult.Failed(0, true) }) {
            null, SyncResult.Disabled, SyncResult.Revoked -> Result.success()
            is SyncResult.Ok, is SyncResult.Skipped -> Result.success()
            is SyncResult.Failed -> if (result.retryable && runAttemptCount < 5) Result.retry() else Result.success()
        }
    }
}

/** Shows what came due on the phone itself (see [NotifyWake]). */
class CompanionWakeWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        try { CompanionRuntime.get(applicationContext).notifyDue() } catch (_: Exception) { }
        return Result.success()
    }
}

/** Notification buttons: Mark read / Snooze. They change this phone's copy only; delivery to the PC is deferred. */
class CompanionActionReceiver : BroadcastReceiver() {
    companion object {
        const val READ = "com.jarvis.local.companion.READ"
        const val SNOOZE = "com.jarvis.local.companion.SNOOZE"
        const val EXTRA_ID = "event_id"
    }

    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra(EXTRA_ID) ?: return
        val runtime = CompanionRuntime.get(context)
        when (intent.action) {
            READ -> runtime.markRead(listOf(id))
            SNOOZE -> runtime.snooze(id, System.currentTimeMillis() + CompanionNotifier.SNOOZE_MS)
        }
    }
}

/** Reads the real device state that feature availability is computed from. */
object CompanionState {
    private val PERMISSIONS = listOf(
        android.Manifest.permission.RECORD_AUDIO, android.Manifest.permission.POST_NOTIFICATIONS,
        android.Manifest.permission.READ_PHONE_STATE, android.Manifest.permission.ANSWER_PHONE_CALLS,
        android.Manifest.permission.CALL_PHONE, android.Manifest.permission.READ_CONTACTS,
    )

    fun snapshot(context: Context, pcReachable: Boolean?, grants: Set<String>?): DeviceSnapshot {
        val granted = PERMISSIONS.filter {
            // POST_NOTIFICATIONS only exists (and is only needed) on Android 13+
            if (it == android.Manifest.permission.POST_NOTIFICATIONS && android.os.Build.VERSION.SDK_INT < 33) true
            else context.checkSelfPermission(it) == android.content.pm.PackageManager.PERMISSION_GRANTED
        }.toSet()
        val access = HashSet<AccessKind>()
        if (JarvisNotifications.accessGranted(context)) access.add(AccessKind.NOTIFICATION_LISTENER)
        if (android.provider.Settings.canDrawOverlays(context)) access.add(AccessKind.OVERLAY)
        if (androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled()) access.add(AccessKind.POST_NOTIFICATIONS)
        val switches = HashSet<String>()
        if (JarvisNotifications.enabled(context)) switches.add("notifications-to-pc")
        if (com.jarvis.local.Continuity.ringAndMediaAllowed(context)) switches.add("ring_media")
        val paired = Iris.deviceKey(context) != null
        // Grants the PC told this phone in its last sync (null = unknown: tiles stay usable and the PC decides).
        val known = grants ?: if (paired) DeviceGrants.load(DeviceGrants.file(context)) else null
        return DeviceSnapshot(paired, pcReachable, known, granted, access, switches)
    }
}
