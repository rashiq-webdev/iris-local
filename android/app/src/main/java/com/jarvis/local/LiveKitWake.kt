package com.jarvis.local

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import java.nio.FloatBuffer
import java.nio.LongBuffer

/*
 * Ported from livekit/wakeword (https://github.com/livekit/wakeword, model.py), Copyright 2025-2026 LiveKit, Inc.,
 * licensed under the Apache License, Version 2.0. See NOTICE and assets/wakeword/LIVEKIT_NOTICE.
 */

/**
 * LiveKit's pretrained streaming "hey_jarvis" model (livekit-wakeword v2.0.0, Apache-2.0; assets/wakeword/
 * livekit_hey_jarvis.onnx + LIVEKIT_NOTICE), ported from livekit/wakeword/model.py. One step = 80 ms of 16 kHz audio
 * (input "chunk" 1x1280, floats in -1..1) plus the state tensors it returns as "<name>_out"; the state starts at zero
 * and is warmed up on 25 steps of silence, as in training.
 *
 * Used as the second check on the user's personal model (2026-11-26): on the user's recordings it scored their
 * "Hey Jarvis" 0.03-0.89 (16/25 at 0.5) but the 4 sounds that falsely woke the phone only 0.01-0.31, with no false
 * wake in 5 minutes of their room sound at 0.5.
 */
class LiveKitWake(
    context: Context,
    private val env: OrtEnvironment,
    /** The model bytes. The default is the Hey Jarvis model; only the wake word test screen passes another. */
    loadModel: () -> ByteArray = { context.assets.open(DEFAULT_ASSET).use { it.readBytes() } },
) : AutoCloseable {
    private val session: OrtSession = env.createSession(
        loadModel(),
        OrtSession.SessionOptions().apply { setIntraOpNumThreads(1) })
    private val stateNames = session.inputNames.filter { it != "chunk" }
    private var state: Map<String, Any> = zeroState()
    private var warm: Map<String, Any>
    private val pending = FloatArray(STEP)
    private var pendingCount = 0

    init {
        repeat(WARMUP) { step(FloatArray(STEP)) }
        warm = state
    }

    private fun zeroState(): Map<String, Any> = stateNames.associateWith { name ->
        val info = session.inputInfo[name]!!.info as ai.onnxruntime.TensorInfo
        val shape = info.shape
        val size = shape.fold(1L) { a, b -> a * b }.toInt()
        if (info.type == ai.onnxruntime.OnnxJavaType.INT64) LongArray(size) as Any to shape
        else FloatArray(size) as Any to shape
    }

    @Suppress("UNCHECKED_CAST")
    private fun tensor(value: Any): OnnxTensor {
        val (data, shape) = value as Pair<Any, LongArray>
        return when (data) {
            is LongArray -> OnnxTensor.createTensor(env, LongBuffer.wrap(data), shape)
            else -> OnnxTensor.createTensor(env, FloatBuffer.wrap(data as FloatArray), shape)
        }
    }

    private fun step(chunk: FloatArray): Float {
        val inputs = HashMap<String, OnnxTensor>()
        try {
            inputs["chunk"] = OnnxTensor.createTensor(env, FloatBuffer.wrap(chunk), longArrayOf(1, STEP.toLong()))
            for (name in stateNames) inputs[name] = tensor(state[name]!!)
            session.run(inputs).use { result ->
                val next = HashMap<String, Any>()
                var score = 0f
                for (entry in result) {
                    val out = entry.value as OnnxTensor
                    val shape = out.info.shape
                    if (entry.key == "score") { score = out.floatBuffer.get(0); continue }
                    val name = entry.key.removeSuffix("_out")
                    next[name] = if (out.info.type == ai.onnxruntime.OnnxJavaType.INT64) {
                        val buffer = out.longBuffer; LongArray(buffer.remaining()).also { buffer.get(it) } to shape
                    } else {
                        val buffer = out.floatBuffer; FloatArray(buffer.remaining()).also { buffer.get(it) } to shape
                    }
                }
                state = next
                return score
            }
        } finally {
            inputs.values.forEach { it.close() }
        }
    }

    /** Forget the audio heard so far (back to the warmed-up state). */
    fun reset() {
        state = warm; pendingCount = 0
    }

    /** Feed 16 kHz 16-bit audio of any length; the best score among the 80 ms steps it completed (0 if none). */
    fun accept(samples: ShortArray, count: Int = samples.size): Float {
        var best = 0f
        for (i in 0 until count) {
            pending[pendingCount++] = samples[i] / 32768f
            if (pendingCount == STEP) {
                best = maxOf(best, step(pending.copyOf()))
                pendingCount = 0
            }
        }
        return best
    }

    override fun close() = session.close()

    companion object {
        const val DEFAULT_ASSET = "wakeword/livekit_hey_jarvis.onnx"
        const val STEP = 1280
        const val WARMUP = 25
    }
}
