package com.jarvis.local

import android.content.Context
import org.json.JSONObject
import java.io.File
import kotlin.math.exp
import kotlin.math.max

/**
 * The user's own "Hey Jarvis" model (trained on the PC by scripts/train_wakeword.py from their recordings, the user's
 * choice, 2026-11-26): a tiny network over the same 16 x 96 speech features the generic classifier uses. Takes its
 * place in WakeDetector when the file exists; `threshold` is the one the training picked on held-out clips.
 */
class PersonalWake private constructor(
    private val mean: FloatArray, private val std: FloatArray,
    private val w1: Array<FloatArray>, private val b1: FloatArray,
    private val w2: FloatArray, private val b2: Float,
    val threshold: Float, val version: Long,
) {
    companion object {
        fun file(context: Context) = File(context.filesDir, "wake-personal.json")

        fun load(context: Context): PersonalWake? = try {
            val json = JSONObject(file(context).readText())
            fun floats(key: String) = json.getJSONArray(key).let { a -> FloatArray(a.length()) { a.getDouble(it).toFloat() } }
            val rows = json.getJSONArray("w1")
            PersonalWake(floats("mean"), floats("std"),
                Array(rows.length()) { r -> rows.getJSONArray(r).let { a -> FloatArray(a.length()) { a.getDouble(it).toFloat() } } },
                floats("b1"), floats("w2"), json.getDouble("b2").toFloat(),
                json.optDouble("threshold", 0.5).toFloat(), json.optLong("version"))
                .takeIf { it.mean.size == 16 * 96 && it.w1.all { row -> row.size == 16 * 96 } && it.w2.size == it.w1.size }
        } catch (_: Exception) { null }
    }

    /** Probability (0..1) that the last 16 frames end with the user's "Hey Jarvis". */
    fun score(features: FloatArray): Float {
        val x = FloatArray(features.size) { (features[it] - mean[it]) / std[it] }
        var out = b2
        for (unit in w1.indices) {
            val row = w1[unit]
            var sum = b1[unit]
            for (i in x.indices) sum += row[i] * x[i]
            out += w2[unit] * max(0f, sum)
        }
        return (1.0 / (1.0 + exp(-out.toDouble()))).toFloat()
    }
}
