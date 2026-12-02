package com.jarvis.local

import android.content.Context
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log

/**
 * Jarvis Live on the phone sounds like a phone call (owner's request, 2026-12-01): the earpiece by default, a
 * connected headset if there is one, the loudspeaker on request; while it's at your ear the proximity sensor turns
 * the screen off, like the phone app. Everything goes back when the call ends.
 *
 * A Bluetooth headset (owner, 2026-12-02: "Jarvis Live should work through the Bluetooth mic connected to the
 * phone") carries both ways: its call profile (SCO) is the communication device, so the WebView's microphone
 * (voice-communication source) records from it and the reply plays in it. The route is kept: when a headset
 * connects or drops mid-call, or something else (the WebView's own audio code) moves the call elsewhere, it's
 * chosen again.
 */
class CallAudio(context: Context) {
    enum class Route { EARPIECE, SPEAKER }

    private val audio = requireNotNull(context.getSystemService(AudioManager::class.java))
    private val power = requireNotNull(context.getSystemService(PowerManager::class.java))
    private val main = Handler(Looper.getMainLooper())
    private var proximity: PowerManager.WakeLock? = null
    private var savedMode: Int? = null
    private var route = Route.EARPIECE
    private var legacySco = false
    private var watching = false
    private val reapplied = ArrayDeque<Long>()

    val active get() = savedMode != null

    /** Headsets connecting or dropping mid-call: choose again. */
    private val devices = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(added: Array<out AudioDeviceInfo>) = later()
        override fun onAudioDevicesRemoved(removed: Array<out AudioDeviceInfo>) = later()
    }

    /** Something else moved the call (the WebView sets its own device when it opens the mic): put it back. */
    private val moved: Any? = if (Build.VERSION.SDK_INT >= 31) {
        AudioManager.OnCommunicationDeviceChangedListener { device ->
            if (!active) return@OnCommunicationDeviceChangedListener
            val wanted = pick(route, audio.availableCommunicationDevices.map { it.type })
            if (wanted != null && device?.type != wanted) later()
        }
    } else null

    fun start(route: Route) {
        if (savedMode == null) savedMode = audio.mode
        this.route = route
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        watch(true)
        apply()
    }

    /** Choose again (e.g. after Bluetooth access was granted mid-call). */
    fun refresh() { if (active) apply() }

    fun stop() {
        val mode = savedMode ?: return
        watch(false)
        main.removeCallbacksAndMessages(null)
        if (Build.VERSION.SDK_INT >= 31) audio.clearCommunicationDevice() else @Suppress("DEPRECATION") {
            audio.isSpeakerphoneOn = false
            if (legacySco) { audio.isBluetoothScoOn = false; audio.stopBluetoothSco() }
        }
        legacySco = false
        audio.mode = mode
        savedMode = null
        holdProximity(false)
    }

    /** What the call uses now, for the Live page: "headset:<name>", "earpiece", "speaker" or "" (not in a call). */
    fun current(): String {
        if (!active) return ""
        if (Build.VERSION.SDK_INT >= 31) {
            val device = audio.communicationDevice ?: return "earpiece"
            return when (device.type) {
                in HEADSETS -> "headset:" + device.productName.toString().take(40)
                AudioDeviceInfo.TYPE_BUILTIN_SPEAKER -> "speaker"
                else -> "earpiece"
            }
        }
        @Suppress("DEPRECATION")
        return when {
            legacySco -> "headset:Bluetooth"
            audio.isSpeakerphoneOn -> "speaker"
            else -> "earpiece"
        }
    }

    private fun later() {
        main.removeCallbacksAndMessages(null)
        main.postDelayed({ if (active && calm()) apply() }, 400)
    }

    /** At most 6 re-routes in 10 s: never a tug of war with another app. */
    private fun calm(): Boolean {
        val now = SystemClock.elapsedRealtime()
        while (reapplied.isNotEmpty() && now - reapplied.first() > 10_000) reapplied.removeFirst()
        if (reapplied.size >= 6) return false
        reapplied.addLast(now)
        return true
    }

    private fun apply() {
        if (Build.VERSION.SDK_INT >= 31) {
            val devices = audio.availableCommunicationDevices
            val chosen = pick(route, devices.map { it.type })?.let { type -> devices.first { it.type == type } }
            val ok = if (chosen != null) audio.setCommunicationDevice(chosen) else { audio.clearCommunicationDevice(); true }
            Log.w(TAG, "call audio: $route -> ${chosen?.let { "${it.type} ${it.productName}" } ?: "default"} ok=$ok " +
                "available=${devices.map { it.type }}")
        } else {
            @Suppress("DEPRECATION") run {
                val sco = route == Route.EARPIECE &&
                    audio.getDevices(AudioManager.GET_DEVICES_INPUTS).any { it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO }
                audio.isSpeakerphoneOn = route == Route.SPEAKER
                if (sco && !legacySco) { audio.startBluetoothSco(); audio.isBluetoothScoOn = true }
                if (!sco && legacySco) { audio.isBluetoothScoOn = false; audio.stopBluetoothSco() }
                legacySco = sco
            }
        }
        // The screen goes dark at your ear only when the sound comes from the earpiece itself.
        holdProximity(route == Route.EARPIECE && !hasHeadset())
    }

    private fun watch(on: Boolean) {
        if (on == watching) return
        watching = on
        if (on) {
            audio.registerAudioDeviceCallback(devices, main)
            if (Build.VERSION.SDK_INT >= 31) audio.addOnCommunicationDeviceChangedListener(
                { main.post(it) }, moved as AudioManager.OnCommunicationDeviceChangedListener)
        } else {
            audio.unregisterAudioDeviceCallback(devices)
            if (Build.VERSION.SDK_INT >= 31) audio.removeOnCommunicationDeviceChangedListener(
                moved as AudioManager.OnCommunicationDeviceChangedListener)
        }
    }

    private fun hasHeadset(): Boolean = if (Build.VERSION.SDK_INT >= 31)
        audio.availableCommunicationDevices.any { it.type in HEADSETS } else legacySco

    /** A Bluetooth audio device is connected (for asking for Bluetooth access when a call starts). */
    fun bluetoothNearby(): Boolean = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS or AudioManager.GET_DEVICES_INPUTS)
        .any { it.type in BLUETOOTH }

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
        private const val TAG = "JarvisLive"

        val HEADSETS = setOf(
            AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
            AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_USB_HEADSET, 26 /* TYPE_BLE_HEADSET */,
        )
        private val BLUETOOTH = setOf(AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLUETOOTH_A2DP,
            26 /* TYPE_BLE_HEADSET */, 27 /* TYPE_BLE_SPEAKER */)

        /** The device type to use: a headset when one is connected (unless the speaker was asked for), else the
         *  earpiece or the loudspeaker. A headset with a microphone (Bluetooth call profile, wired headset with mic,
         *  USB headset) comes before wired headphones without one. Pure, for tests. */
        fun pick(route: Route, available: List<Int>): Int? {
            if (route == Route.SPEAKER) return available.firstOrNull { it == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            return PREFERENCE.firstOrNull { it in available }
                ?: available.firstOrNull { it == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE }
        }

        private val PREFERENCE = listOf(
            AudioDeviceInfo.TYPE_BLUETOOTH_SCO, 26 /* TYPE_BLE_HEADSET */, AudioDeviceInfo.TYPE_WIRED_HEADSET,
            AudioDeviceInfo.TYPE_USB_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
        )
    }
}
