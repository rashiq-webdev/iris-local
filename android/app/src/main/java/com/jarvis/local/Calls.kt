package com.jarvis.local

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.telecom.TelecomManager
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import org.json.JSONObject
import java.io.File

/**
 * Calls and replies from the PC (Jarvis Connect C10), in the listener process. Only with the owner's switch on this
 * phone (default off) and Android's permissions (call, answer calls, phone state); otherwise each command is
 * reported back as refused, so Jarvis Desktop never says "calling" when nothing happened. Call audio stays on the
 * phone. The call state goes to the PC without the number or a name.
 */
object Calls {
    private const val SWITCH = "calls-from-pc"
    private val NUMBER = Regex("^\\+?[0-9][0-9 ]{2,19}$")
    private var lastState = ""
    @Volatile private var watching = false

    fun allowed(context: Context) = File(context.filesDir, SWITCH).exists()

    fun setAllowed(context: Context, on: Boolean) {
        val flag = File(context.filesDir, SWITCH)
        if (on) flag.writeText("1") else flag.delete()
    }

    /** A number the phone dials for the PC: digits, spaces and one leading "+"; never a "*"/"#" code. */
    fun validNumber(number: String): Boolean = NUMBER.matches(number.trim()) && number.count { it.isDigit() } >= 3

    private fun granted(context: Context, permission: String) =
        context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    fun permissionsMissing(context: Context): List<String> = listOf(Manifest.permission.CALL_PHONE,
        Manifest.permission.ANSWER_PHONE_CALLS, Manifest.permission.READ_PHONE_STATE).filterNot { granted(context, it) }

    private fun report(context: Context, body: JSONObject) {
        val key = Jarvis.deviceKey(context) ?: return
        Thread {
            try { Jarvis.call("/app/calls", "POST", body.toString().toByteArray(), deviceKey = key, timeoutMs = 15_000) }
            catch (_: Exception) { }
        }.start()
    }

    private fun result(context: Context, command: String, result: String) =
        report(context, JSONObject().put("command", command).put("result", result))

    /** One command from Jarvis Desktop (the events feed). */
    @Suppress("DEPRECATION")  // acceptRingingCall / endCall: deprecated since Android 10, still the documented way
    fun handle(context: Context, command: JSONObject) {
        val type = command.optString("type")
        if (!allowed(context)) { result(context, type, "switch_off"); return }
        if (permissionsMissing(context).isNotEmpty()) { result(context, type, "permission_missing"); return }
        val telecom = context.getSystemService(TelecomManager::class.java)
        try {
            when (type) {
                "dial" -> {
                    val number = command.optString("number").trim()
                    if (!validNumber(number)) { result(context, type, "failed"); return }
                    notify(context, "Your PC is calling $number", "Talk on the phone; hang up here or on the PC.")
                    telecom.placeCall(Uri.fromParts("tel", number.replace(" ", ""), null), Bundle())
                    result(context, type, "done")
                }
                "answer" -> {
                    if (telecom.isInCall) { telecom.acceptRingingCall(); result(context, type, "done") }
                    else result(context, type, "not_ringing")
                }
                "decline", "hangup" -> result(context, type, if (telecom.endCall()) "done" else "failed")
                "reply" -> result(context, type, JarvisNotifications.reply(context, command.optString("key"),
                    command.optString("title"), command.optString("text")))
            }
        } catch (_: SecurityException) {
            result(context, type, "permission_missing")
        } catch (_: Exception) {
            result(context, type, "failed")
        }
    }

    private fun notify(context: Context, title: String, text: String) {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("calls", "Calls from your PC", NotificationManager.IMPORTANCE_HIGH))
        manager.notify(7601, Notification.Builder(context, "calls").setSmallIcon(android.R.drawable.sym_action_call)
            .setContentTitle(title).setContentText(text).setAutoCancel(true).build())
    }

    /** Tell the PC when the phone rings, is in a call, or is idle (no number, no name); only with the switch on. */
    @Suppress("DEPRECATION")
    fun watchState(context: Context) {
        if (watching || !granted(context, Manifest.permission.READ_PHONE_STATE)) return
        watching = true
        val telephony = context.getSystemService(TelephonyManager::class.java)
        val onState: (Int) -> Unit = { code ->
            val state = when (code) {
                TelephonyManager.CALL_STATE_RINGING -> "ringing"
                TelephonyManager.CALL_STATE_OFFHOOK -> "offhook"
                else -> "idle"
            }
            if (state != lastState && allowed(context)) {
                lastState = state
                report(context, JSONObject().put("state", state))
            }
        }
        if (Build.VERSION.SDK_INT >= 31) {
            telephony.registerTelephonyCallback(context.mainExecutor,
                object : TelephonyCallback(), TelephonyCallback.CallStateListener {
                    override fun onCallStateChanged(state: Int) = onState(state)
                })
        } else {
            android.os.Handler(android.os.Looper.getMainLooper()).post {
                telephony.listen(object : android.telephony.PhoneStateListener() {
                    @Deprecated("Deprecated in Java")
                    override fun onCallStateChanged(state: Int, phoneNumber: String?) = onState(state)
                }, android.telephony.PhoneStateListener.LISTEN_CALL_STATE)
            }
        }
    }
}
