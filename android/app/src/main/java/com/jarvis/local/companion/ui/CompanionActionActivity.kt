package com.jarvis.local.companion.ui

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import kotlin.concurrent.thread

/**
 * Runs one [QuickAction] that needs this app to be in front for a moment (the phone's clipboard can only be read by the
 * focused app). It has no screen: it appears invisibly, does the one thing the user just tapped, reports a short status
 * to the orb and as a toast, and finishes. Not exported; started only by the orb. The clipboard text is never logged or
 * put in the status.
 */
class CompanionActionActivity : Activity() {
    private var started = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val spec = QuickActionCatalog.byId(intent?.getStringExtra(EXTRA_ACTION))
        if (spec == null) { finish(); return }
        if (spec is ConnectActions.PickedFileAction) {  // needs a picker result: noHistory would lose it, so hand over
            started = true
            try { startActivity(ConnectPickerActivity.intent(this, spec.id)) } catch (_: Exception) { }
            finish(); overridePendingTransition(0, 0)
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus || started) return
        started = true
        val spec = QuickActionCatalog.byId(intent?.getStringExtra(EXTRA_ACTION)) ?: return finish()
        val app = applicationContext
        // The window is in front now: that is what lets the action read the clipboard or open a picker. The work runs
        // right here for the part that needs focus, then off the main thread for the network.
        thread(name = "jarvis-quick-action") {
            val result = try { spec.run(app) } catch (e: Exception) { QuickResult("Couldn't do that: ${e.message ?: "unknown error"}") }.bounded()
            runOnUiThread {
                Toast.makeText(app, result.message, Toast.LENGTH_SHORT).show()
                app.sendBroadcast(Intent(QuickActionResult.ACTION).setPackage(app.packageName)
                    .putExtra(QuickActionResult.EXTRA_MESSAGE, result.message)
                    .putExtra(QuickActionResult.EXTRA_LINES, result.lines.toTypedArray()))
                finish()
                overridePendingTransition(0, 0)
            }
        }
    }

    companion object {
        const val EXTRA_ACTION = "action"
        fun intent(context: android.content.Context, action: QuickActionSpec) =
            Intent(context, CompanionActionActivity::class.java).putExtra(EXTRA_ACTION, action.id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION or Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS)
    }
}
