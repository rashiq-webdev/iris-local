package com.jarvis.local.companion.access

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import com.jarvis.local.Branding
import com.jarvis.local.Iris
import com.jarvis.local.LanClient
import com.jarvis.local.MainActivity
import com.jarvis.local.PcClient
import com.jarvis.local.PcProblem
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * The one door for tiles, widgets and shortcuts. Not exported (the system launches shortcuts and PendingIntents with
 * this app's own identity), it accepts only the [AccessTarget] allowlist, and it checks the opt-in itself because
 * static shortcuts stay visible while the companion is off. It opens existing screens, or does the single explicit
 * safe action Pause (the PC's own emergency stop route, which only ever stops work).
 */
class AccessLaunchActivity : Activity() {
    companion object {
        const val ACTION = "com.jarvis.local.companion.access.OPEN"
        const val EXTRA_TARGET = "target"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Iris.appContext = applicationContext
        LanClient.load(this)
        val target = if (intent?.action == ACTION) AccessTarget.fromId(intent.getStringExtra(EXTRA_TARGET)) else null
        when {
            target == null -> openApp(null)
            target == AccessTarget.ENABLE -> enableScreen()
            !CompanionAccess.enabled(this) -> {
                Toast.makeText(this, "${Branding.ASSISTANT} Companion is off. Turn it on in ${Branding.ASSISTANT}.", Toast.LENGTH_LONG).show()
                enableScreen()
            }
            target == AccessTarget.PAUSE -> pause()
            target == AccessTarget.PANEL ->
                if (!CompanionAccess.controller.openPanel(this)) openApp(null)
            else -> openApp(target.tab)
        }
        if (target != AccessTarget.PAUSE) finish()
    }

    private fun enableScreen() { if (!CompanionAccess.controller.openEnableScreen(this)) openApp(null) }

    private fun openApp(tab: String?) {
        val screen = when (tab) { "live" -> "iris_live"; "screen" -> "pc_live"; else -> null }
        if (screen != null) {
            // The native screens (AppShellActivity is not exported, so this extra can't come from another app).
            startActivity(Intent(this, com.jarvis.local.AppShellActivity::class.java)
                .putExtra(com.jarvis.local.companion.FeatureIntents.EXTRA_SCREEN, screen)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP))
            return
        }
        MainActivity.internalTab = tab  // in memory, never an intent extra: MainActivity is exported
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP))
    }

    /** Pause Iris = the PC's emergency stop (POST /control {"action":"pause"}), sent with this phone's device key. */
    private fun pause() {
        val key = Iris.deviceKey(this)
        if (key == null) {
            Toast.makeText(this, "This phone isn't paired with your PC yet.", Toast.LENGTH_LONG).show(); finish(); return
        }
        thread {
            val message = try {
                val body = JSONObject().put("action", "pause").toString().toByteArray()
                val reply = PcClient.Http.DEFAULT.call("/control", "POST", body, key, 8_000)
                if (reply.status == 200) "${Branding.ASSISTANT} paused on your PC. Resume it in ${Branding.ASSISTANT}." else "${Branding.ASSISTANT} was not paused. " + PcProblem.of(reply.status)
            } catch (_: Exception) { "Couldn't reach your PC to pause ${Branding.ASSISTANT}." }
            runOnUiThread { Toast.makeText(this, message, Toast.LENGTH_LONG).show(); finish() }
        }
    }
}
