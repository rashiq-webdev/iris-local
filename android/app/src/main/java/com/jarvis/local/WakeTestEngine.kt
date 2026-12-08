package com.jarvis.local

import ai.onnxruntime.OrtEnvironment
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.SystemClock
import kotlin.math.max
import kotlin.math.sqrt

/**
 * The audio loop of the wake word test: microphone -> "Hey Iris" model -> a score and a trigger every 100 ms. It runs only
 * between start() and stop() (the screen's onResume and onPause): no service, no file, no network. The audio is scored in
 * memory and dropped. Each chunk is stamped on this thread right after it was read, so the timing does not depend on when
 * the screen thread gets round to it.
 */
class WakeTestEngine(
    private val context: Context,
    private val onChunk: (Chunk) -> Unit,
    private val onProblem: (String) -> Unit,
) {
    /** [atMs] is SystemClock.elapsedRealtime() when the chunk had been read. */
    data class Chunk(val atMs: Long, val score: Float, val rms: Double, val triggered: Boolean)

    @Volatile private var running = false
    private var thread: Thread? = null

    fun start() {
        if (running) return
        running = true
        thread = Thread({ loop() }, "wake-test").also { it.start() }
    }

    /** Stops listening and waits until the microphone is released. */
    fun stop() {
        running = false
        thread?.join(2_000)
        thread = null
    }

    private fun loop() {
        var recorder: AudioRecord? = null
        var model: LiveKitWake? = null
        try {
            model = LiveKitWake(context, OrtEnvironment.getEnvironment()) { HeyIrisModel.load(context) }
            val minBuffer = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, max(minBuffer, RATE * 2))
            if (recorder.state != AudioRecord.STATE_INITIALIZED) {
                onProblem("The microphone is not available."); return
            }
            recorder.startRecording()
            val gate = TriggerGate()
            val samples = ShortArray(CHUNK)
            while (running) {
                var filled = 0
                while (running && filled < CHUNK) {
                    val n = recorder.read(samples, filled, CHUNK - filled)
                    if (n <= 0) { onProblem("The microphone stopped giving audio (read error $n)."); return }
                    filled += n
                }
                if (!running) break
                val now = SystemClock.elapsedRealtime()
                val score = model.accept(samples, CHUNK)
                var sum = 0.0
                for (s in samples) sum += s.toDouble() * s
                onChunk(Chunk(now, score, sqrt(sum / CHUNK), gate.offer(score, now)))
            }
        } catch (error: Throwable) {
            android.util.Log.e("JarvisWakeTest", "wake test engine failed", error)
            onProblem(error.message?.take(120) ?: "The test could not start.")
        } finally {
            try { recorder?.stop() } catch (_: Throwable) { }
            recorder?.release()
            model?.close()
            running = false
        }
    }

    companion object {
        const val RATE = 16000
        const val CHUNK = 1600  // 100 ms
    }
}
