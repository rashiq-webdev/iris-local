package com.jarvis.local

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper

/** What the running app does when this phone starts using another PC (Iris.switchPc, a new pairing, or "Forget this PC"). */
internal object PcSwitch {
    const val CHANGED = "com.jarvis.local.PC_CHANGED"

    /** End everything that belongs to the PC used until now, and tell the listener (another process) to do the same. */
    fun tellApp(context: Context) {
        val app = context.applicationContext
        Handler(Looper.getMainLooper()).post {
            PcSenses.stopAll()  // camera, microphone, sound, talk
            try { LanWeb.stop() } catch (_: Exception) { }
            try { app.stopService(Intent(app, MirrorService::class.java)) } catch (_: Exception) { }  // the phone's screen on that PC
            try { com.jarvis.local.companion.CompanionRuntime.get(app).notifier.cancelAll() } catch (_: Exception) { }
            app.sendBroadcast(Intent(CHANGED).setPackage(app.packageName))
        }
    }

    /** A clean start of the app's screens, so no chat, status or question of the last PC stays on screen. */
    fun reopen(from: Activity, tab: String = "devices") {
        from.startActivity(Intent(from, AppShellActivity::class.java).setAction(Intent.ACTION_MAIN)
            .putExtra(com.jarvis.local.companion.FeatureIntents.EXTRA_TAB, tab)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
    }
}
