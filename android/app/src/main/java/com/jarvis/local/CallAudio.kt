package com.jarvis.local

import android.content.Context
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.os.PowerManager

/**
 * Jarvis Live on the phone sounds like a phone call (owner's request, 2026-12-01): the earpiece by default, a
 * connected headset if there is one, the loudspeaker on request; while it's at your ear the proximity sensor turns
 * the screen off, like the phone app. Everything goes back when the call ends.
 */
class CallAudio(context: Context) {
    enum class Route { EARPIECE, SPEAKER }

    private val audio = requireNotNull(context.getSystemService(AudioManager::class.java))
    private val power = requireNotNull(context.getSystemService(PowerManager::class.java))
    private var proximity: PowerManager.WakeLock? = null
    private var savedMode: Int? = null

    val active get() = savedMode != null

    fun start(route: Route) {
        if (savedMode == null) savedMode = audio.mode
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        apply(route)
    }

    fun stop() {
        val mode = savedMode ?: return
        if (Build.VERSION.SDK_INT >= 31) audio.clearCommunicationDevice() else @Suppress("DEPRECATION") {
            audio.isSpeakerphoneOn = false
        }
        audio.mode = mode
        savedMode = null
        holdProximity(false)
    }

    private fun apply(route: Route) {
        if (Build.VERSION.SDK_INT >= 31) {
            val devices = audio.availableCommunicationDevices
            val chosen = pick(route, devices.map { it.type })?.let { type -> devices.first { it.type == type } }
            if (chosen != null) audio.setCommunicationDevice(chosen) else audio.clearCommunicationDevice()
        } else {
            @Suppress("DEPRECATION")
            audio.isSpeakerphoneOn = route == Route.SPEAKER
        }
        // The screen goes dark at your ear only when the sound comes from the earpiece itself.
        holdProximity(route == Route.EARPIECE && !hasHeadset())
    }

    private fun hasHeadset(): Boolean = Build.VERSION.SDK_INT >= 31 &&
        audio.availableCommunicationDevices.any { it.type in HEADSETS }

    private fun holdProximity(on: Boolean) {
        if (on && proximity == null &&
            power.isWakeLockLevelSupported(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK)) {
            proximity = power.newWakeLock(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK, "jarvis:live-call").apply {
                setReferenceCounted(false)
                acquire(2 * 60 * 60 * 1000L)  // released when the call ends; a 2 h cap like the call itself
            }
        } else if (!on) {
            proximity?.let { if (it.isHeld) it.release() }
            proximity = null
        }
    }

    companion object {
        val HEADSETS = setOf(
            AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
            AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_USB_HEADSET, 26 /* TYPE_BLE_HEADSET */,
        )

        /** The device type to use: a headset when one is connected (unless the speaker was asked for), else the
         *  earpiece or the loudspeaker. Pure, for tests. */
        fun pick(route: Route, available: List<Int>): Int? {
            if (route == Route.SPEAKER) return available.firstOrNull { it == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            return available.firstOrNull { it in HEADSETS }
                ?: available.firstOrNull { it == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE }
        }
    }
}
