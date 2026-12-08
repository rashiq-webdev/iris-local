package com.jarvis.local

import ai.onnxruntime.OrtEnvironment
import android.content.Context

/**
 * "Hey Iris" on the phone itself: the livekit-wakeword streaming model bundled at build time (HeyIrisModel; weights
 * from the owner's build, never in git or a public build) run by [LiveKitWake] with the onnxruntime-android already in
 * the app. Feed 16 kHz 16-bit audio of any chunk size.
 *
 * There is one check, so [accept] (the old "first check") always returns 0 and WakeDecision lets the model decide
 * alone at HeyIrisModel.THRESHOLD (its CONFIRM_ALONE rule). Constructing this throws when the build has no wake model
 * or the file cannot be loaded; JarvisService then reports "no wake model" instead of listening (HeyIrisModel.NEEDS_MODEL).
 * The older openWakeWord pipeline and the personal wake model for the old phrase were removed on 2026-12-08.
 */
class WakeDetector(context: Context) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    /** The Hey Iris model, the one check. */
    val confirm: LiveKitWake = LiveKitWake(context, env) { HeyIrisModel.load(context) }
    private val confirmScores = ArrayDeque<Float>()  // its last CONFIRM_STEPS scores (one per accept call)

    /** Start fresh. */
    fun reset() {
        confirm.reset(); confirmScores.clear()
    }

    /** The model's best score over the last ~2 s. */
    fun confirmPeak(): Float = confirmScores.maxOrNull() ?: 0f

    /** The model back to its warmed-up state, as after loading (see WakeDecision.refreshDue). */
    fun refreshConfirm() {
        confirm.reset(); confirmScores.clear()
    }

    /** The model's score for the latest audio (for the log). */
    fun confirmLast(): Float = confirmScores.lastOrNull() ?: 0f

    /** Runs the model on this audio; returns 0 (there is no first check, see the class comment). */
    fun accept(samples: ShortArray, count: Int = samples.size): Float {
        confirmScores.addLast(try { confirm.accept(samples, count) } catch (_: Throwable) { 0f })
        while (confirmScores.size > CONFIRM_STEPS) confirmScores.removeFirst()
        return 0f
    }

    override fun close() = confirm.close()

    companion object {
        const val CONFIRM_STEPS = 20  // accept() calls of 100 ms: the last 2 s
    }
}
