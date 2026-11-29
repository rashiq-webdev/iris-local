package com.jarvis.local

import kotlin.math.max
import kotlin.math.sqrt

/**
 * The microphone loop's sound logic (Jarvis 2.0 milestone 3.8, moved out of JarvisService unchanged): how loud each
 * 100 ms frame is, the room's background level learnt while nobody talks, when speech starts and pauses, and when
 * Android is handing a blocked app pure zeros instead of an error. Pure Kotlin, so it is unit tested on the JVM.
 */
class SoundGate(private val frameMs: Int = 100) {
    /** The room's background level (RMS 0..1). */
    var floor = 0.01
        private set
    var recording = false
        private set
    var voicedMs = 0
        private set
    var quietMs = 0
        private set
    private var silentMs = 0

    data class Heard(val rms: Double, val loud: Boolean, val started: Boolean, val floorBefore: Double)

    /** Exact zeros for 10 s: the microphone is blocked (another app, or a permission), not quiet. Call for every read. */
    fun blocked(frame: ShortArray, read: Int = frame.size): Boolean {
        var anySound = false
        for (i in 0 until read) if (frame[i].toInt() != 0) { anySound = true; break }
        silentMs = if (anySound) 0 else silentMs + frameMs
        return silentMs >= 10_000
    }

    /** One frame while listening: updates the background level and the speech counters. */
    fun level(frame: ShortArray): Heard {
        val rms = rms(frame)
        val before = floor
        // Learnt only while not recording: quick to follow a quieter room, slow to follow a louder one.
        if (!recording) floor += (rms - floor) * (if (rms < floor) 0.2 else 0.02)
        val loud = rms > max(0.03, floor * 3)
        var started = false
        if (loud) {
            voicedMs += frameMs; quietMs = 0
            if (!recording) { recording = true; started = true }
        } else if (recording) quietMs += frameMs
        return Heard(rms, loud, started, before)
    }

    /** Start recording now (a wake word was heard); true when it wasn't recording yet. */
    fun startRecording(): Boolean {
        if (recording) return false
        recording = true
        return true
    }

    fun resetQuiet() { quietMs = 0 }

    /** A sentence ended or was dropped. The background level is kept. */
    fun reset() { recording = false; voicedMs = 0; quietMs = 0 }

    companion object {
        fun rms(frame: ShortArray): Double {
            if (frame.isEmpty()) return 0.0
            var energy = 0.0
            for (sample in frame) { val v = sample / 32768.0; energy += v * v }
            return sqrt(energy / frame.size)
        }
    }
}
