package com.jarvis.local.companion.ui

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import kotlin.concurrent.thread

/**
 * Opens Android's own document picker for a [ConnectActions.PickedFileAction] and runs it on the one file the person
 * chooses (no storage permission: the picker hands over only that file). Separate from [CompanionActionActivity]
 * because that one is noHistory, which would drop the picker's result. No screen of its own; not exported.
 */
class ConnectPickerActivity : Activity() {
    private var action: ConnectActions.PickedFileAction? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        action = QuickActionCatalog.byId(intent?.getStringExtra(CompanionActionActivity.EXTRA_ACTION)) as? ConnectActions.PickedFileAction
        if (action == null) { finish(); return }
        if (savedInstanceState != null) return  // the picker is already open (the activity was recreated)
        try {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false), REQUEST)
        } catch (_: Exception) { report(QuickResult("This phone has no file picker.")); finish() }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val uri = data?.data
        val picked = action
        if (requestCode != REQUEST || resultCode != RESULT_OK || uri == null || picked == null) {
            report(QuickResult("No file chosen.")); finish(); return
        }
        val app = applicationContext
        Toast.makeText(app, "Sending…", Toast.LENGTH_SHORT).show()
        thread(name = "jarvis-quick-send-file") {
            val result = try { picked.runWithFile(app, uri) } catch (e: Exception) {
                QuickResult("Couldn't send the file: ${UntrustedText.sanitize(e.message, 100).ifEmpty { "unknown error" }}")
            }.bounded()
            runOnUiThread {
                Toast.makeText(app, result.message, Toast.LENGTH_LONG).show()
                report(result)
                finish()
            }
        }
    }

    private fun report(result: QuickResult) {
        val r = result.bounded()
        applicationContext.sendBroadcast(Intent(QuickActionResult.ACTION).setPackage(packageName)
            .putExtra(QuickActionResult.EXTRA_MESSAGE, r.message)
            .putExtra(QuickActionResult.EXTRA_LINES, r.lines.toTypedArray()))
    }

    companion object {
        private const val REQUEST = 41
        fun intent(context: android.content.Context, actionId: String) =
            Intent(context, ConnectPickerActivity::class.java).putExtra(CompanionActionActivity.EXTRA_ACTION, actionId)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION or Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS)
    }
}
