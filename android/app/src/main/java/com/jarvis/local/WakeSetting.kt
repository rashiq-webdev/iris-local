package com.jarvis.local

import java.io.File

/**
 * The phone's "Hey Iris" on/off choice. The listening service runs in its own process (:listener), so the choice is a
 * small marker file in the app's private files folder, which both processes can read: present = Hey Iris is off (the
 * service stays muted, as the notification's Mute does), absent = on. It survives restarts of the service and the phone.
 */
object WakeSetting {
    private const val NAME = "wake_off"

    fun isOff(dir: File): Boolean = File(dir, NAME).exists()

    fun setOff(dir: File, off: Boolean) {
        val marker = File(dir, NAME)
        try {
            if (off) marker.writeText("off") else marker.delete()
        } catch (_: java.io.IOException) {
            // A phone with a full or read-only app folder keeps the in-memory mute for this run; nothing else to do.
        }
    }
}
