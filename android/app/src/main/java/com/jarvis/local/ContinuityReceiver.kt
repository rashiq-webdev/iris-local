package com.jarvis.local

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.widget.Toast

/** The buttons on Continuity's notifications (Jarvis Connect C9): copy text from the PC, stop ringing. Not exported. */
class ContinuityReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Jarvis.appContext = context.applicationContext  // the saved PC address and key, even in a fresh process
        when (intent.action) {
            Continuity.COPY -> {
                PhoneClipboard.put(context, intent.getStringExtra("text") ?: return)
                context.getSystemService(NotificationManager::class.java).cancel(intent.getIntExtra("id", 0))
                Toast.makeText(context, "Copied.", Toast.LENGTH_SHORT).show()
            }
            Continuity.STOP_RING -> Continuity.stopRing(context)
        }
    }
}
