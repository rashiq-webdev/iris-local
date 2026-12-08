package com.jarvis.local

import android.app.DownloadManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.media.session.MediaSessionManager
import android.net.Uri
import android.os.Environment
import org.json.JSONObject
import java.io.File

/**
 * Continuity on the phone (Jarvis Connect C9): what the PC sends (a link or text as a notification, a file as a
 * download, ringing, media control) and what the phone sends to the PC (open a link there, the PC's media keys).
 * Ringing and media control from the PC need the owner's switch on this phone (default off); links, text and files
 * only ever show a notification.
 */
object Continuity {
    private const val SWITCH = "continuity-ring-media"
    private const val CHANNEL = "continuity"
    const val COPY = "com.jarvis.local.CONTINUITY_COPY"
    const val STOP_RING = "com.jarvis.local.CONTINUITY_STOP_RING"
    private const val RING_ID = 7501
    private var player: MediaPlayer? = null
    private var savedVolume = -1

    fun ringAndMediaAllowed(context: Context) = File(context.filesDir, SWITCH).exists()

    fun setRingAndMediaAllowed(context: Context, on: Boolean) {
        val flag = File(context.filesDir, SWITCH)
        if (on) flag.writeText("1") else flag.delete()
    }

    /** Only plain web links become a notification that opens them. */
    fun webLink(url: String): Boolean {
        val uri = try { java.net.URI(url) } catch (_: Exception) { return false }  // java.net: testable on the JVM
        val scheme = uri.scheme?.lowercase()
        return (scheme == "https" || scheme == "http") && !uri.host.isNullOrEmpty() && uri.userInfo == null
    }

    private fun manager(context: Context): NotificationManager {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "From your PC", NotificationManager.IMPORTANCE_HIGH))
        return manager
    }

    /** One command from the PC (the events feed). */
    fun handle(context: Context, command: JSONObject) {
        when (command.optString("type")) {
            "link" -> link(context, command.optString("url"))
            "text" -> text(context, command.optString("text"))
            "file" -> file(context, command.optString("url"), command.optString("name"))
            "ring" -> if (ringAndMediaAllowed(context)) ring(context)
            "ring_stop" -> stopRing(context)
            "media" -> if (ringAndMediaAllowed(context)) media(context, command.optString("action"))
        }
    }

    private fun link(context: Context, url: String) {
        if (!webLink(url)) return
        val open = PendingIntent.getActivity(context, url.hashCode(), Intent(Intent.ACTION_VIEW, Uri.parse(url))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
        manager(context).notify(url.hashCode(), Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_share).setContentTitle("Link from your PC")
            .setContentText(url).setContentIntent(open).setAutoCancel(true).build())
    }

    private fun text(context: Context, text: String) {
        if (text.isEmpty()) return
        val id = text.hashCode()
        val copy = PendingIntent.getBroadcast(context, id, Intent(context, ContinuityReceiver::class.java).setAction(COPY)
            .putExtra("text", text).putExtra("id", id), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        manager(context).notify(id, Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_edit).setContentTitle("Text from your PC")
            .setContentText(text.take(200)).setStyle(Notification.BigTextStyle().bigText(text.take(2000)))
            .addAction(Notification.Action.Builder(null, "Copy", copy).build()).setAutoCancel(true).build())
    }

    /** A file the owner sent from the PC: a one-time address, so no device key is handed to the download manager. */
    private fun file(context: Context, path: String, rawName: String) {
        if (!path.startsWith("/app/outbox/")) return
        val name = ShareUpload.safeName(rawName)
        Jarvis.requireSystemTrust(Jarvis.base)
        val request = DownloadManager.Request(Uri.parse(Jarvis.base + path)).setTitle(name)
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
        context.getSystemService(DownloadManager::class.java).enqueue(request)
    }

    /** Ring as an alarm (heard even on silent where Android allows), at full alarm volume for 30 s; restored after. */
    @Synchronized
    fun ring(context: Context) {
        if (player != null) return
        val audio = context.getSystemService(AudioManager::class.java)
        try {
            savedVolume = audio.getStreamVolume(AudioManager.STREAM_ALARM)
            audio.setStreamVolume(AudioManager.STREAM_ALARM, audio.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0)
        } catch (_: SecurityException) {
            savedVolume = -1  // Do Not Disturb may refuse the change: ring at the current alarm volume
        }
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM) ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
        player = MediaPlayer().apply {
            setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            setDataSource(context, uri)
            isLooping = true
            prepare()
            start()
        }
        val stop = PendingIntent.getBroadcast(context, RING_ID, Intent(context, ContinuityReceiver::class.java).setAction(STOP_RING),
            PendingIntent.FLAG_IMMUTABLE)
        manager(context).notify(RING_ID, Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm).setContentTitle("Your PC is ringing this phone")
            .setContentText("Tap Stop.").setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build()).build())
        android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({ stopRing(context) }, 30_000)
    }

    @Synchronized
    fun stopRing(context: Context) {
        val current = player ?: return
        player = null
        try { current.stop(); current.release() } catch (_: Exception) { }
        if (savedVolume >= 0) {
            try {
                context.getSystemService(AudioManager::class.java).setStreamVolume(AudioManager.STREAM_ALARM, savedVolume, 0)
            } catch (_: SecurityException) { }
        }
        context.getSystemService(NotificationManager::class.java).cancel(RING_ID)
    }

    /** The phone's own media: needs Android's notification access (Jarvis's listener), not the C6 share switch. */
    private fun media(context: Context, action: String) {
        val sessions = try {
            context.getSystemService(MediaSessionManager::class.java)
                .getActiveSessions(ComponentName(context, JarvisNotifications::class.java))
        } catch (_: SecurityException) { return }
        val controls = sessions.firstOrNull()?.transportControls ?: return
        when (action) {
            "play_pause" -> {
                val playing = sessions.first().playbackState?.state == android.media.session.PlaybackState.STATE_PLAYING
                if (playing) controls.pause() else controls.play()
            }
            "next" -> controls.skipToNext()
            "previous" -> controls.skipToPrevious()
        }
    }

    /** Phone -> PC: open a web link on the PC, or press one of its media keys. Returns a short status. */
    fun toPc(context: Context, body: JSONObject): String {
        val key = Jarvis.deviceKey(context) ?: return "This phone isn't paired."
        val reply = Jarvis.call("/api/v1/connect/continuity/pc", "POST", body.toString().toByteArray(),
            deviceKey = key, timeoutMs = 15_000)
        return if (reply.status == 200) "Done on the PC." else
            JSONObject(reply.body.ifEmpty { "{}" }).optString("error", "The PC said ${reply.status}.")
    }
}
