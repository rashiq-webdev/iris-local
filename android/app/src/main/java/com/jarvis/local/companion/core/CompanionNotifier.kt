package com.jarvis.local.companion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.jarvis.local.AiHubActivity
import com.jarvis.local.AppShellActivity
import com.jarvis.local.Branding
import com.jarvis.local.LockControlActivity
import com.jarvis.local.MainActivity
import com.jarvis.local.R
import com.jarvis.local.ThisPhoneActivity

/**
 * Turns a [FeatureTarget] into an Intent that OPENS something of this app. Never a command; local actions have no
 * Intent here (the overlay/access lanes run them in-process).
 * The shell tab is passed as the extra [EXTRA_TAB] (home, ai, devices, activity, settings): AppShellActivity may
 * read it to select that tab; until it does, the intent simply opens the app.
 */
object FeatureIntents {
    const val EXTRA_TAB = "com.jarvis.local.companion.TAB"
    /** A native overlay of the main app to open on launch: "pc_live", "iris_live", "pc_tools", "pc_files", "pc_mic" or "pc_sound". */
    const val EXTRA_SCREEN = "com.jarvis.local.companion.SCREEN"
    val APP_SCREENS = setOf("pc_live", "iris_live", "pc_tools", "pc_files", "pc_mic", "pc_sound", "pc_cam", "pc_talk", "pc_senses", "claude_codex")
    private fun appScreen(context: Context, screen: String) = Intent(context, AppShellActivity::class.java).putExtra(EXTRA_SCREEN, screen)

    fun intentFor(context: Context, target: FeatureTarget): Intent? {
        val intent = when (target) {
            is FeatureTarget.Tab -> Intent(context, AppShellActivity::class.java).putExtra(EXTRA_TAB, target.tab)
            is FeatureTarget.Screen -> when (target.screen) {
                "ai_hub" -> Intent(context, AiHubActivity::class.java)
                "this_phone" -> Intent(context, ThisPhoneActivity::class.java)
                "lock_control" -> Intent(context, LockControlActivity::class.java)
                in APP_SCREENS -> Intent(context, AppShellActivity::class.java).putExtra(EXTRA_SCREEN, target.screen)
                else -> return null
            }
            // The old web tabs "live" and "screen" now have native screens; "pc" is now only the web fallback (the PC camera and Talk through PC have native screens "pc_cam", "pc_talk"; "pc_senses" holds all four); the PC microphone and PC sound have native screens ("pc_mic", "pc_sound").
            is FeatureTarget.Classic -> when (target.tab) {
                "live" -> appScreen(context, "iris_live")
                "screen" -> appScreen(context, "pc_live")
                else -> Intent(context, MainActivity::class.java).putExtra(EXTRA_TAB, target.tab)
            }
            is FeatureTarget.DeepLink -> {
                if (!(target.uri.startsWith("https://") || target.uri.startsWith("jarvis://"))) return null
                Intent(Intent.ACTION_VIEW, android.net.Uri.parse(target.uri)).setPackage(context.packageName)
            }
            is FeatureTarget.LocalAction -> return null
        }
        return intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
    }

    fun pending(context: Context, requestCode: Int, target: FeatureTarget): PendingIntent? =
        intentFor(context, target)?.let { PendingIntent.getActivity(context, requestCode, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT) }
}

/** The Android side of [NotificationSink]: channels, the shade notification, a generic lock-screen version, groups. */
class CompanionNotifier(private val context: Context) : NotificationSink {
    companion object {
        // The old name stays in the tag and the groups: notifications shown before an update are found and cleared by them.
        const val TAG = "jarvis.companion"
        const val GROUP_PREFIX = "jarvis.companion.group."
        const val SNOOZE_MS = 60 * 60_000L
        fun notificationId(eventId: String) = eventId.hashCode() and 0x7fffffff
        private fun summaryId(groupKey: String) = ("group:$groupKey").hashCode() and 0x7fffffff
    }

    private val manager get() = context.getSystemService(NotificationManager::class.java)

    /** Urgent approvals: high importance, the alarm sound and a strong vibration. Ordinary updates: low, silent. */
    fun createChannels() {
        val urgent = NotificationChannel(NotifyChannel.URGENT.id, NotifyChannel.URGENT.title, NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Approvals and alerts that need you now"
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM),
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            enableVibration(true); vibrationPattern = longArrayOf(0, 300, 150, 300)
            lockscreenVisibility = Notification.VISIBILITY_PRIVATE
        }
        val important = NotificationChannel(NotifyChannel.IMPORTANT.id, NotifyChannel.IMPORTANT.title, NotificationManager.IMPORTANCE_DEFAULT).apply {
            description = "Task results and things worth a look"
            lockscreenVisibility = Notification.VISIBILITY_PRIVATE
        }
        val updates = NotificationChannel(NotifyChannel.UPDATES.id, NotifyChannel.UPDATES.title, NotificationManager.IMPORTANCE_LOW).apply {
            description = "Quiet, ordinary updates"
            setShowBadge(false); lockscreenVisibility = Notification.VISIBILITY_PRIVATE
        }
        listOf(urgent, important, updates).forEach { manager.createNotificationChannel(it) }
    }

    /** Whether Android lets this app notify at all (Android 13+ permission, or the app's notifications switched off). */
    fun permitted() = NotificationManagerCompat.from(context).areNotificationsEnabled()

    fun interruption(): Interruption = when (manager.currentInterruptionFilter) {
        NotificationManager.INTERRUPTION_FILTER_ALL -> Interruption.ALL
        NotificationManager.INTERRUPTION_FILTER_PRIORITY -> Interruption.PRIORITY
        NotificationManager.INTERRUPTION_FILTER_ALARMS -> Interruption.ALARMS_ONLY
        NotificationManager.INTERRUPTION_FILTER_NONE -> Interruption.NONE
        else -> Interruption.UNKNOWN
    }

    private fun action(code: Int, op: String, eventId: String) = PendingIntent.getBroadcast(context, code,
        Intent(context, CompanionActionReceiver::class.java).setAction(op).putExtra(CompanionActionReceiver.EXTRA_ID, eventId),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    override fun post(stored: StoredEvent, decision: Decision, shade: Rendered, lockScreen: Rendered, groupKey: String) {
        createChannels()
        val event = stored.event
        val channel = decision.channel ?: NotifyChannel.UPDATES
        val id = notificationId(event.id)
        // The lock screen gets this generic version when the event is private or sensitive; otherwise the same text.
        val publicVersion = NotificationCompat.Builder(context, channel.id).setSmallIcon(R.drawable.ic_stat_jarvis)
            .setContentTitle(if (decision.lockScreenGeneric) lockScreen.title else shade.title)
            .setContentText(if (decision.lockScreenGeneric) lockScreen.body else shade.body).build()
        val open = event.actions.firstOrNull()?.let { FeatureRegistry.alertTarget(it.target) }
            ?: FeatureTarget.Tab("home")  // approvals too: Home is where a waiting request is answered
        val builder = NotificationCompat.Builder(context, channel.id)
            .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle(shade.title).setContentText(shade.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(shade.body))
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setPublicVersion(publicVersion)
            .setCategory(when {
                event.category == EventCategory.REMINDER -> NotificationCompat.CATEGORY_REMINDER
                channel == NotifyChannel.URGENT -> NotificationCompat.CATEGORY_MESSAGE
                else -> NotificationCompat.CATEGORY_STATUS
            })
            .setPriority(when (channel) { NotifyChannel.URGENT -> NotificationCompat.PRIORITY_HIGH; NotifyChannel.IMPORTANT -> NotificationCompat.PRIORITY_DEFAULT; else -> NotificationCompat.PRIORITY_LOW })
            .setAutoCancel(true).setOnlyAlertOnce(true).setWhen(event.timeMs).setShowWhen(true)
            .setGroup(GROUP_PREFIX + groupKey).setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            .setContentIntent(FeatureIntents.pending(context, id, open) ?: FeatureIntents.pending(context, id, FeatureTarget.Tab("home")))
            .setDeleteIntent(action(id, CompanionActionReceiver.READ, event.id))   // swiped away = read, not dismissed
            .addAction(0, "Mark read", action(id + 1, CompanionActionReceiver.READ, event.id))
            .addAction(0, "Snooze 1h", action(id + 2, CompanionActionReceiver.SNOOZE, event.id))
        // At most one explicit action of the event: it opens a screen (its target is a feature id), never runs anything.
        event.actions.firstOrNull()?.let { a ->
            FeatureRegistry.alertTarget(a.target)?.let { t -> FeatureIntents.pending(context, id + 3, t)?.let { builder.addAction(0, a.label, it) } }
        }
        event.expiresMs?.let { exp -> val left = exp - System.currentTimeMillis(); if (left > 0) builder.setTimeoutAfter(left) }
        manager.notify(TAG, id, builder.build())
    }

    override fun postGroupSummary(groupKey: String, summary: Rendered, channel: NotifyChannel) {
        val n = NotificationCompat.Builder(context, channel.id).setSmallIcon(R.drawable.ic_stat_jarvis)
            .setContentTitle(summary.title).setContentText(summary.body)
            .setGroup(GROUP_PREFIX + groupKey).setGroupSummary(true).setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setAutoCancel(true)
            .setContentIntent(FeatureIntents.pending(context, summaryId(groupKey), FeatureTarget.Tab("home"))).build()
        manager.notify(TAG, summaryId(groupKey), n)
    }

    override fun postDigest(summary: Rendered) {
        createChannels()
        val n = NotificationCompat.Builder(context, NotifyChannel.UPDATES.id).setSmallIcon(R.drawable.ic_stat_jarvis)
            .setContentTitle(summary.title).setContentText(summary.body).setAutoCancel(true)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPublicVersion(NotificationCompat.Builder(context, NotifyChannel.UPDATES.id).setSmallIcon(R.drawable.ic_stat_jarvis)
                .setContentTitle(Branding.ASSISTANT).setContentText("New updates are waiting").build())
            .setContentIntent(FeatureIntents.pending(context, 7, FeatureTarget.Tab("home"))).build()
        manager.notify(TAG, "digest".hashCode() and 0x7fffffff, n)
    }

    override fun cancel(eventId: String) = manager.cancel(TAG, notificationId(eventId))

    override fun cancelAll() {
        manager.activeNotifications.filter { it.tag == TAG }.forEach { manager.cancel(TAG, it.id) }
    }
}
