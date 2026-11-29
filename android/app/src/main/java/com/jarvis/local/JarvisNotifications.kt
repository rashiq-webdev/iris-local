package com.jarvis.local

import android.app.Notification
import android.content.Context
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * Shares this phone's notifications with the PC (Jarvis Connect C6), only while the owner's switch in the app is
 * on (default off) and Android's notification access is granted; the PC also needs this device's "notifications"
 * grant. Only the title and text go, with one-time codes hidden (NotifyRedact). Never: this app's own
 * notifications, ongoing or summary ones, password managers and authenticators; a notification its app marks
 * secret goes as "hidden" (no content). Sent from a small in-memory queue; dropped when the PC can't be reached;
 * nothing is written to disk. The PC can dismiss one (a command on the events feed: dismissFromPc).
 */
class JarvisNotifications : NotificationListenerService() {
    companion object {
        private const val SWITCH = "notifications-to-pc"
        @Volatile var instance: JarvisNotifications? = null
        private val queue = LinkedBlockingQueue<JSONObject>(50)
        @Volatile private var pausedUntil = 0L
        private val NEVER = setOf(
            "com.x8bit.bitwarden", "com.onepassword.android", "com.agilebits.onepassword", "com.lastpass.lpandroid",
            "com.dashlane", "keepass2android.keepass2android", "com.kunzisoft.keepass.free",
            "com.kunzisoft.keepass.libre", "com.google.android.apps.authenticator2", "com.azure.authenticator",
            "com.authy.authy", "org.fedorahosted.freeotp", "com.beemdevelopment.aegis", "proton.android.pass",
            "com.enpass.passwordmanager",
        )

        fun enabled(context: Context) = File(context.filesDir, SWITCH).exists()

        fun setEnabled(context: Context, on: Boolean) {
            val flag = File(context.filesDir, SWITCH)
            if (on) flag.writeText("1") else flag.delete()
        }

        fun accessGranted(context: Context): Boolean =
            androidx.core.app.NotificationManagerCompat.getEnabledListenerPackages(context).contains(context.packageName)

        /** What leaves the phone for one notification, or null when it must not (pure: unit tested). */
        fun describe(ownPackage: String, packageName: String, key: String, app: String, title: CharSequence?,
                     text: CharSequence?, ongoing: Boolean, summary: Boolean, secret: Boolean,
                     canReply: Boolean = false): JSONObject? {
            if (packageName == ownPackage || packageName in NEVER || ongoing || summary) return null
            val out = JSONObject().put("key", key.take(200)).put("package", packageName.take(120)).put("app", app.take(60))
            if (secret) return out.put("hidden", true).put("title", "").put("text", "")
            return out.put("title", NotifyRedact.redact(title?.toString()).take(120))
                .put("text", NotifyRedact.redact(text?.toString()).take(500)).put("reply", canReply)
        }

        /** Notifications with their own free-text reply action (C10): key -> (title shown, action). In memory, at most
         *  100, dropped when the notification goes. */
        private val replies = object : LinkedHashMap<String, Pair<String, Notification.Action>>() {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Pair<String, Notification.Action>>?) = size > 100
        }

        fun replyAction(notification: Notification): Notification.Action? = notification.actions?.firstOrNull { action ->
            action.remoteInputs?.any { it.allowFreeFormInput } == true
        }

        /** Reply through the notification's own action; refused if it changed since the PC showed it. */
        fun reply(context: Context, key: String, title: String, text: String): String {
            val (shownTitle, action) = synchronized(replies) { replies[key] } ?: return "no_reply_action"
            if (shownTitle != title) return "title_changed"
            val input = action.remoteInputs?.firstOrNull { it.allowFreeFormInput } ?: return "no_reply_action"
            val intent = android.content.Intent()
            android.app.RemoteInput.addResultsToIntent(arrayOf(input), intent,
                android.os.Bundle().apply { putCharSequence(input.resultKey, text.take(1000)) })
            action.actionIntent.send(context, 0, intent)
            return "done"
        }

        /** The PC asked to dismiss one (from the events feed). */
        fun dismissFromPc(key: String) {
            try { instance?.cancelNotification(key) } catch (_: Exception) { }
        }
    }

    private var worker: Thread? = null

    override fun onListenerConnected() {
        instance = this
        Jarvis.appContext = applicationContext
        if (worker?.isAlive != true) {
            worker = Thread({ sendLoop() }, "jarvis-notifications").apply { isDaemon = true; start() }
        }
    }

    override fun onListenerDisconnected() {
        if (instance === this) instance = null
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (!enabled(this)) return
        val notification = sbn.notification ?: return
        val extras = notification.extras
        val app = try {
            packageManager.getApplicationLabel(packageManager.getApplicationInfo(sbn.packageName, 0)).toString()
        } catch (_: Exception) { sbn.packageName }
        val secret = notification.visibility == Notification.VISIBILITY_SECRET
        val action = if (secret) null else replyAction(notification)
        val title = extras?.getCharSequence(Notification.EXTRA_TITLE)
        val item = describe(packageName, sbn.packageName, sbn.key, app, title,
            extras?.getCharSequence(Notification.EXTRA_TEXT), sbn.isOngoing,
            notification.flags and Notification.FLAG_GROUP_SUMMARY != 0, secret, canReply = action != null) ?: return
        if (action != null) {
            synchronized(replies) { replies[sbn.key] = item.optString("title") to action }  // the title the PC shows
        }
        queue.offer(JSONObject().put("posted", item))  // full: dropped (never piles up)
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        synchronized(replies) { replies.remove(sbn.key) }
        if (!enabled(this)) return
        queue.offer(JSONObject().put("removed", sbn.key))
    }

    private fun sendLoop() {
        while (true) {
            val first = try { queue.poll(60, TimeUnit.SECONDS) } catch (_: InterruptedException) { return } ?: continue
            val batch = mutableListOf(first)
            queue.drainTo(batch, 19)
            if (System.currentTimeMillis() < pausedUntil) continue  // the PC said no recently: drop, don't retry
            val posted = JSONArray()
            val removed = JSONArray()
            batch.forEach { entry ->
                entry.optJSONObject("posted")?.let { posted.put(it) }
                entry.optString("removed").takeIf { it.isNotEmpty() }?.let { removed.put(it) }
            }
            val key = Jarvis.deviceKey(this) ?: continue
            try {
                val reply = Jarvis.call("/app/notifications", "POST",
                    JSONObject().put("posted", posted).put("removed", removed).toString().toByteArray(),
                    deviceKey = key, timeoutMs = 15_000)
                if (reply.status == 403) pausedUntil = System.currentTimeMillis() + 10 * 60_000L  // no grant at the PC
            } catch (_: Exception) {
                // the PC can't be reached: these are dropped (nothing is kept on the phone)
            }
        }
    }
}
