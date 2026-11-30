package com.jarvis.local

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import org.json.JSONObject
import kotlin.concurrent.thread

/** Allow / Deny tapped on a Claude Code or Codex approval notification: sends the answer to the PC. */
class ActionReceiver : BroadcastReceiver() {
    companion object {
        const val ANSWER = "com.jarvis.local.ANSWER"
    }

    override fun onReceive(context: Context, intent: Intent) {
        Jarvis.appContext = context.applicationContext  // the saved PC address and key, even in a fresh process
        if (intent.action != ANSWER) return
        val id = intent.getStringExtra("id") ?: return
        val decision = intent.getStringExtra("decision")
        val question = intent.getStringExtra("question")
        val answer = intent.getStringExtra("answer")
        if (decision == null && (question == null || answer == null)) return
        val key = Jarvis.deviceKey(context) ?: return
        val pending = goAsync()
        thread {
            try {
                // A choice (Yes / Yes, don't ask again / No / plan), or the option picked for Claude's question.
                val body = (if (decision != null) JSONObject().put("id", id).put("decision", decision)
                            else JSONObject().put("id", id).put("answers", JSONObject().put(question!!, answer)))
                    .toString().toByteArray()
                Jarvis.call("/claude/approve", "POST", body, deviceKey = key)
            } catch (_: Exception) {
            } finally {
                context.getSystemService(NotificationManager::class.java).cancel(id.hashCode())
                pending.finish()
            }
        }
    }
}
