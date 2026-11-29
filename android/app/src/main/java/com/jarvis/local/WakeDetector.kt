package com.jarvis.local

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import java.nio.FloatBuffer
import kotlin.random.Random

/*
 * Portions ported from openWakeWord (https://github.com/dscripka/openWakeWord, openwakeword/utils.py),
 * Copyright David Scripka, licensed under the Apache License, Version 2.0. See NOTICE.
 * openWakeWord's pre-trained models are not covered by that licence and are not part of this repository.
 */

/**
 * "Hey Jarvis" on the phone itself: openWakeWord's streaming pipeline (melspectrogram -> speech embedding ->
 * hey_jarvis classifier), ported from openwakeword/utils.py and checked against it on the user's own recordings
 * (2026-11-25: same scores within ~0.01). Feed 16 kHz 16-bit audio of any chunk size; returns the best score of
 * the 80 ms steps it completed (0..1).
 *
 * openWakeWord's three models (melspectrogram, embedding, hey_jarvis) are non-commercial (CC BY-NC-SA) and only in the
 * owner's debug builds (src/debug/assets: launch brief D2). Without them, as in every public build, this runs LiveKit's
 * Apache-2.0 model alone: accept() returns 0 for the first check, there is no personal model, and WakeDecision lets
 * LiveKit decide alone (CONFIRM_ALONE).
 */
class WakeDetector(context: Context) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private val options = OrtSession.SessionOptions().apply { setIntraOpNumThreads(1) }
    /** openWakeWord is present (the owner's debug builds only). */
    val openWakeWord: Boolean = OPEN_WAKE_WORD.all { name -> hasAsset(context, name) }
    private val mel = if (openWakeWord) session(context, "melspectrogram.onnx") else null
    private val embedding = if (openWakeWord) session(context, "embedding_model.onnx") else null
    private val classifier = if (openWakeWord) session(context, "hey_jarvis_v0.1.onnx") else null
    /** The user's own "Hey Jarvis" model (PersonalWake), used instead of the generic classifier when present. It is
     *  built on openWakeWord's features, so it needs openWakeWord too. */
    val personal: PersonalWake? = if (openWakeWord) PersonalWake.load(context) else null
    /** LiveKit's "hey_jarvis" model, run alongside as the second check (null if it can't load). */
    val confirm: LiveKitWake? = try { LiveKitWake(context, env) } catch (error: Throwable) {
        android.util.Log.e("JarvisWake", "LiveKit wake model unavailable", error); null
    }
    private val confirmScores = ArrayDeque<Float>()  // its last CONFIRM_STEPS scores (one per accept call)

    private val raw = ShortArray(RAW)          // the last 1760 samples (80 ms step + 30 ms of context)
    private var rawFilled = 0
    private val pending = ShortArray(STEP)
    private var pendingCount = 0
    private val melFrames = ArrayDeque<FloatArray>()  // last 76 mel frames x 32
    private val features = ArrayDeque<FloatArray>()   // last 16 embeddings x 96

    init {
        reset()
    }

    private fun session(context: Context, name: String): OrtSession =
        env.createSession(context.assets.open("wakeword/$name").use { it.readBytes() }, options)

    private fun hasAsset(context: Context, name: String): Boolean =
        try { context.assets.open("wakeword/$name").close(); true } catch (_: java.io.IOException) { false }

    /** Start fresh, like openWakeWord: mel buffer of ones, embeddings of random noise. */
    fun reset() {
        rawFilled = 0; pendingCount = 0
        confirm?.reset(); confirmScores.clear()
        if (!openWakeWord) return
        melFrames.clear(); repeat(WINDOW) { melFrames.addLast(FloatArray(32) { 1f }) }
        features.clear()
        val random = Random(0)
        val noise = FloatArray(16000 * 4) { (random.nextInt(-1000, 1000)).toFloat() }
        val frames = melspectrogram(noise)
        var start = 0
        while (start + WINDOW <= frames.size) {
            features.addLast(embed(frames.subList(start, start + WINDOW)))
            start += 8
        }
        while (features.size > FEATURES) features.removeFirst()
    }

    /** The second check's best score over the last ~2 s (0 when it isn't loaded). */
    fun confirmPeak(): Float = confirmScores.maxOrNull() ?: 0f

    /** The second check back to its warmed-up state, as after loading (see WakeDecision.refreshDue). */
    fun refreshConfirm() {
        confirm?.reset(); confirmScores.clear()
    }

    /** The second check's score for the latest audio (for the log). */
    fun confirmLast(): Float = confirmScores.lastOrNull() ?: 0f

    fun accept(samples: ShortArray, count: Int = samples.size): Float {
        confirm?.let { model ->
            confirmScores.addLast(try { model.accept(samples, count) } catch (_: Throwable) { 0f })
            while (confirmScores.size > CONFIRM_STEPS) confirmScores.removeFirst()
        }
        if (!openWakeWord) return 0f  // LiveKit alone (public builds): no first check
        var best = 0f
        for (i in 0 until count) {
            pending[pendingCount++] = samples[i]
            if (pendingCount == STEP) {
                best = maxOf(best, step())
                pendingCount = 0
            }
        }
        return best
    }

    private fun step(): Float {
        // Slide the raw window and append the new 80 ms.
        if (rawFilled + STEP > RAW) {
            val keep = RAW - STEP
            System.arraycopy(raw, rawFilled - keep, raw, 0, keep)
            rawFilled = keep
        }
        System.arraycopy(pending, 0, raw, rawFilled, STEP)
        rawFilled += STEP
        val input = FloatArray(rawFilled) { raw[it].toFloat() }  // int16 values as floats, as openWakeWord does
        for (frame in melspectrogram(input)) {
            melFrames.addLast(frame)
            if (melFrames.size > WINDOW) melFrames.removeFirst()
        }
        features.addLast(embed(melFrames.toList()))
        if (features.size > FEATURES) features.removeFirst()
        return classify()
    }

    private fun melspectrogram(audio: FloatArray): List<FloatArray> {
        OnnxTensor.createTensor(env, FloatBuffer.wrap(audio), longArrayOf(1, audio.size.toLong())).use { tensor ->
            mel!!.run(mapOf("input" to tensor)).use { result ->
                val out = (result[0] as OnnxTensor)
                val flat = out.floatBuffer
                val frames = flat.remaining() / 32
                return List(frames) { f -> FloatArray(32) { flat.get(f * 32 + it) / 10f + 2f } }
            }
        }
    }

    private fun embed(window: List<FloatArray>): FloatArray {
        val flat = FloatArray(WINDOW * 32)
        window.forEachIndexed { f, frame -> System.arraycopy(frame, 0, flat, f * 32, 32) }
        OnnxTensor.createTensor(env, FloatBuffer.wrap(flat), longArrayOf(1, WINDOW.toLong(), 32, 1)).use { tensor ->
            embedding!!.run(mapOf("input_1" to tensor)).use { result ->
                val out = (result[0] as OnnxTensor).floatBuffer
                return FloatArray(96) { out.get(it) }
            }
        }
    }

    private fun classify(): Float {
        val flat = FloatArray(FEATURES * 96)
        features.forEachIndexed { i, feature -> System.arraycopy(feature, 0, flat, i * 96, 96) }
        personal?.let { return it.score(flat) }  // the user's own model, when trained
        OnnxTensor.createTensor(env, FloatBuffer.wrap(flat), longArrayOf(1, FEATURES.toLong(), 96)).use { tensor ->
            classifier!!.run(mapOf("x.1" to tensor)).use { result ->
                return (result[0] as OnnxTensor).floatBuffer.get(0)
            }
        }
    }

    override fun close() {
        mel?.close(); embedding?.close(); classifier?.close(); confirm?.close()
    }

    companion object {
        const val STEP = 1280
        const val RAW = 1760
        const val WINDOW = 76
        const val FEATURES = 16
        const val CONFIRM_STEPS = 20  // accept() calls of 100 ms: the last 2 s
        val OPEN_WAKE_WORD = listOf("melspectrogram.onnx", "embedding_model.onnx", "hey_jarvis_v0.1.onnx")
    }
}
