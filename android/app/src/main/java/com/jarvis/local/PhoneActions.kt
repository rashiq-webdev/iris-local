package com.jarvis.local

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.Settings
import android.view.KeyEvent
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Commands done directly with Android (no screen reading): what the on-phone model (LocalModel) picks. Each returns
 * the short spoken reply. Calls and messages are confirmed by the user first (confirm()), like the cloud brain's taps.
 */
class PhoneActions(private val context: Context, private val confirm: (String) -> Boolean) {

    private fun start(intent: Intent): Boolean = try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); true
    } catch (_: Exception) { false }

    private fun granted(permission: String) =
        context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    /** Run one action; null means "not something I can do directly" (the cloud brain takes it). */
    fun run(decision: JSONObject): String? {
        val args = decision.optJSONObject("args") ?: JSONObject()
        fun text(key: String) = args.optString(key).trim()
        return when (decision.optString("action")) {
            "open_app" -> openApp(text("name"))
            "set_alarm" -> {
                val hour = args.optInt("hour", -1); val minute = args.optInt("minute", 0)
                if (hour !in 0..23 || minute !in 0..59) return null
                val ok = start(Intent(AlarmClock.ACTION_SET_ALARM).putExtra(AlarmClock.EXTRA_HOUR, hour)
                    .putExtra(AlarmClock.EXTRA_MINUTES, minute).putExtra(AlarmClock.EXTRA_SKIP_UI, true)
                    .apply { text("label").takeIf { it.isNotEmpty() }?.let { putExtra(AlarmClock.EXTRA_MESSAGE, it) } })
                if (ok) "Alarm set for ${"%d:%02d".format(hour, minute)}." else "I couldn't open the clock app."
            }
            "set_timer" -> {
                val seconds = args.optInt("seconds", 0)
                if (seconds !in 1..86_400) return null
                val ok = start(Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH, seconds)
                    .putExtra(AlarmClock.EXTRA_SKIP_UI, true))
                if (ok) "Timer set for ${duration(seconds)}." else "I couldn't open the clock app."
            }
            "call" -> call(text("who"))
            "message" -> message(text("app"), text("who"), text("text"))
            "flashlight" -> flashlight(text("state") != "off")
            "volume" -> volume(text("level"))
            "media" -> media(text("command"))
            "play_youtube" -> text("query").takeIf { it.isNotEmpty() }?.let { query ->
                if (start(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/results?search_query=" + Uri.encode(query)))))
                    "Here's $query on YouTube." else "I couldn't open YouTube."
            }
            "navigate" -> text("place").takeIf { it.isNotEmpty() }?.let { place ->
                if (start(Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=" + Uri.encode(place)))))
                    "Starting directions to $place." else "I couldn't open Maps."
            }
            "search_web" -> text("query").takeIf { it.isNotEmpty() }?.let { query ->
                if (start(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/search?q=" + Uri.encode(query)))))
                    "Searching for $query." else "I couldn't open the browser."
            }
            "open_settings" -> openSettings(text("page"))
            "tell_time" -> "It's ${SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date())}."
            "tell_date" -> "Today is ${SimpleDateFormat("EEEE, d MMMM", Locale.getDefault()).format(Date())}."
            "battery" -> {
                val level = (context.getSystemService(Context.BATTERY_SERVICE) as android.os.BatteryManager)
                    .getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY)
                "The battery is at $level percent."
            }
            else -> null
        }
    }

    private fun duration(seconds: Int) = when {
        seconds % 3600 == 0 -> "${seconds / 3600} hour${if (seconds / 3600 == 1) "" else "s"}"
        seconds % 60 == 0 -> "${seconds / 60} minute${if (seconds / 60 == 1) "" else "s"}"
        else -> "$seconds seconds"
    }

    private fun openApp(name: String): String? {
        if (name.isEmpty()) return null
        val pm = context.packageManager
        val apps = pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .map { it.loadLabel(pm).toString() to it.activityInfo.packageName }
        val wanted = name.lowercase()
        val match = apps.firstOrNull { it.first.lowercase() == wanted }
            ?: apps.firstOrNull { it.first.lowercase().startsWith(wanted) }
            ?: apps.firstOrNull { wanted in it.first.lowercase() }
            ?: return "I couldn't find an app called $name."
        val launch = pm.getLaunchIntentForPackage(match.second) ?: return "I can't open ${match.first}."
        return if (start(launch)) "Opening ${match.first}." else "I can't open ${match.first}."
    }

    /** A contact's name and number (best match), or the number itself when one was said. */
    private fun contact(who: String): Pair<String, String>? {
        ContactMatch.spokenNumber(who)?.let { return who to it }
        if (!granted(Manifest.permission.READ_CONTACTS)) return null
        context.contentResolver.query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
            arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER),
            null, null, null)?.use { cursor ->
            val found = mutableListOf<Pair<String, String>>()
            while (cursor.moveToNext()) found += (cursor.getString(0) ?: "") to (cursor.getString(1) ?: "")
            return ContactMatch.best(who, found)  // the matching rules, unit tested (ContactMatchTest)
        }
        return null
    }

    private fun call(who: String): String? {
        if (who.isEmpty()) return null
        val (name, number) = contact(who)
            ?: return if (!granted(Manifest.permission.READ_CONTACTS)) "Let ${Branding.ASSISTANT} read your contacts first: open ${Branding.ASSISTANT} phone mode and tap Allow contacts."
            else "I couldn't find $who in your contacts."
        if (!confirm("Call $name ($number)?")) return "Okay, not calling."
        val direct = granted(Manifest.permission.CALL_PHONE)
        val ok = start(Intent(if (direct) Intent.ACTION_CALL else Intent.ACTION_DIAL, Uri.parse("tel:" + Uri.encode(number))))
        return if (!ok) "I couldn't start the call." else if (direct) "Calling $name." else "Dialing $name: tap call."
    }

    private fun message(app: String, who: String, body: String): String? {
        if (who.isEmpty() || body.isEmpty()) return null
        val (name, number) = contact(who) ?: return "I couldn't find $who in your contacts."
        if (!confirm("Send \"${body.take(80)}\" to $name on ${if (app == "sms") "SMS" else "WhatsApp"}?")) return "Okay, not sending."
        val ok = if (app == "sms") {
            start(Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(number))).putExtra("sms_body", body))
        } else {
            val international = number.filter { it.isDigit() }.let { if (number.trim().startsWith("+") || it.length > 10) it else "91$it" }
            start(Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/$international?text=" + Uri.encode(body))))
        }
        if (!ok) return "I couldn't open ${if (app == "sms") "Messages" else "WhatsApp"}."
        // With phone control on, press Send in the opened chat (the user already said yes).
        val hands = PhoneControl.instance ?: return "The message is ready: tap send."
        Thread.sleep(2500)
        val screen = hands.readScreen().optJSONArray("elements")
        val send = (0 until (screen?.length() ?: 0)).map { screen!!.getJSONObject(it) }
            .firstOrNull { it.optBoolean("tap") && it.optString("text").lowercase().trim() == "send" }
        return if (send != null && hands.tap(send.getInt("n")).startsWith("tapped")) "Sent to $name."
        else "The message is ready: tap send."
    }

    private fun flashlight(on: Boolean): String {
        return try {
            val camera = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val id = camera.cameraIdList.firstOrNull {
                camera.getCameraCharacteristics(it).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            } ?: return "This phone has no flashlight I can use."
            camera.setTorchMode(id, on)
            if (on) "Flashlight on." else "Flashlight off."
        } catch (_: Exception) { "I couldn't switch the flashlight." }
    }

    private fun volume(level: String): String {
        val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val stream = AudioManager.STREAM_MUSIC
        when (level) {
            "up" -> audio.adjustStreamVolume(stream, AudioManager.ADJUST_RAISE, AudioManager.FLAG_SHOW_UI)
            "down" -> audio.adjustStreamVolume(stream, AudioManager.ADJUST_LOWER, AudioManager.FLAG_SHOW_UI)
            "mute" -> audio.adjustStreamVolume(stream, AudioManager.ADJUST_MUTE, AudioManager.FLAG_SHOW_UI)
            "max" -> audio.setStreamVolume(stream, audio.getStreamMaxVolume(stream), AudioManager.FLAG_SHOW_UI)
            else -> return "Say volume up, down, mute or max."
        }
        return when (level) { "mute" -> "Muted."; "max" -> "Volume at maximum."; else -> "Volume $level." }
    }

    private fun media(command: String): String {
        val code = when (command) {
            "play" -> KeyEvent.KEYCODE_MEDIA_PLAY; "pause" -> KeyEvent.KEYCODE_MEDIA_PAUSE
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT; "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            else -> return "Say play, pause, next or previous."
        }
        val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
        return when (command) { "play" -> "Playing."; "pause" -> "Paused."; "next" -> "Next track."; else -> "Previous track." }
    }

    private fun openSettings(page: String): String {
        val action = when (page) {
            "wifi" -> Settings.Panel.ACTION_WIFI
            "data" -> Settings.Panel.ACTION_INTERNET_CONNECTIVITY
            "bluetooth" -> Settings.ACTION_BLUETOOTH_SETTINGS
            "display" -> Settings.ACTION_DISPLAY_SETTINGS
            "sound" -> Settings.ACTION_SOUND_SETTINGS
            "battery" -> Intent.ACTION_POWER_USAGE_SUMMARY
            "location" -> Settings.ACTION_LOCATION_SOURCE_SETTINGS
            else -> Settings.ACTION_SETTINGS
        }
        return if (start(Intent(action))) "Opening ${if (page == "all" || page.isEmpty()) "settings" else "$page settings"}."
        else "I couldn't open settings."
    }
}
