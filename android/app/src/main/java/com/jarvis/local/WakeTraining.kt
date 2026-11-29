package com.jarvis.local

import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.math.max

/**
 * Teaching Jarvis the user's own "Hey Jarvis" (Jarvis 2.0 milestone 3.8: moved out of JarvisService, and the two
 * copies of record -> zip -> upload -> wait for the model merged into one).
 *
 *  - teach(): 25 x "Hey Jarvis", 10 other phrases and 20 s of the room, guided in the card.
 *  - recordRoom(): 5 minutes of normal surroundings plus the false wakes saved since, to retrain.
 *  - saveFalseWake(): keeps the ~2 s that woke Jarvis when nobody then spoke (a "not the wake word" example).
 *  - fetchModel(): the PC's newer personal model, if any.
 * The PC trains the model (scripts/train_wakeword.py); `onNewModel` tells the listener to load it.
 * `stopped` is true when the user stopped (✕ in the card); `micFree` is called once recording ends, so the
 * listener can take the microphone back while the PC trains.
 */
class WakeTraining(
    private val context: Context,
    private val overlay: Overlay,
    private val stopped: () -> Boolean,
    private val micFree: () -> Unit,
    private val onNewModel: () -> Unit,
) {
    fun teach() {
        val folder = File(context.filesDir, "wake-samples").apply { deleteRecursively(); mkdirs() }
        val others = listOf("What's the weather today", "Hey Travis", "Play some music", "Call my brother",
            "Jarvis", "Hey, how are you", "Turn off the lights", "Harvest moon", "Hey Charles", "Open the camera")
        val plan = (1..25).map { "wake" to "Say: Hey Jarvis  ($it of 25)" } +
            others.mapIndexed { i, text -> "other" to "Say: \"$text\"  (${i + 1} of ${others.size})" } +
            listOf("room" to "Stay quiet for 20 seconds (the room's normal sound)")
        session("teaching failed") {
            val recorded = withRecorder { recorder ->
                plan.forEachIndexed { index, (kind, prompt) ->
                    if (stopped()) return@withRecorder false
                    overlay.show(you = prompt, status = "Get ready…", reply = "", working = true, fresh = index == 0)
                    read(recorder, RATE * 900 / 1000)  // the prompt, then record
                    overlay.show(status = "● Recording", working = true)
                    val seconds = if (kind == "room") 20 else if (kind == "other") 3 else 2
                    File(folder, "%s-%02d.wav".format(kind, index)).writeBytes(wav(read(recorder, seconds * RATE)))
                }
                true
            }
            if (recorded) uploadAndWait(folder, "/wake/samples", 120_000,
                "Sent. Your PC is training your \"Hey Jarvis\" (a few minutes)…",
                "Your own \"Hey Jarvis\" is ready. Try it!")
        }
    }

    fun recordRoom() {
        val folder = File(context.filesDir, "wake-room").apply { deleteRecursively(); mkdirs() }
        session("recording failed") {
            val recorded = withRecorder { recorder ->
                for (piece in 0 until 10) {
                    if (stopped()) return@withRecorder false
                    val left = (10 - piece) * 30
                    overlay.show(you = "Recording normal sounds: talk, play TV or music, move around. Don't say \"Hey Jarvis\".",
                        status = "● ${left / 60}:${"%02d".format(left % 60)} left", reply = "", working = true,
                        fresh = piece == 0)
                    File(folder, "room-%02d.wav".format(50 + piece)).writeBytes(wav(read(recorder, 30 * RATE)))
                }
                true
            }
            if (!recorded) return@session
            File(context.filesDir, "wake-negatives").listFiles()?.sortedBy { it.name }?.takeLast(50)
                ?.forEachIndexed { i, file -> file.copyTo(File(folder, "falsewake-%02d.wav".format(i)), true) }
            uploadAndWait(folder, "/wake/samples?add=1", 180_000,
                "Sent. Your PC is retraining (a few minutes). It's used only if it passes the check.",
                "Your retrained \"Hey Jarvis\" is ready. Try it!",
                afterUpload = { File(context.filesDir, "wake-negatives").deleteRecursively() })  // sent: collect afresh
        }
    }

    /** The ~2 s that woke Jarvis when nobody then spoke: a "not the wake word" example for the next training. */
    fun saveFalseWake(frames: List<ShortArray>) {
        try {
            val folder = File(context.filesDir, "wake-negatives").apply { mkdirs() }
            val pcm = frames.takeLast(20).flatMap { it.toList() }.toShortArray()
            if (pcm.size < RATE) return
            folder.listFiles()?.sortedBy { it.name }?.dropLast(49)?.forEach { it.delete() }  // the newest 50
            File(folder, "falsewake-%d.wav".format(System.currentTimeMillis())).writeBytes(wav(pcm))
        } catch (_: Exception) { }
    }

    /** Get the user's own wake-word model from the PC when it has a newer one. True when a new one was saved. */
    fun fetchModel(): Boolean {
        val key = Jarvis.deviceKey(context) ?: return false
        return try {
            val reply = Jarvis.call("/wake/model", deviceKey = key, timeoutMs = 30_000)
            if (reply.status != 200) return false
            val version = JSONObject(reply.body).optLong("version")
            if (version <= (PersonalWake.load(context)?.version ?: 0L)) return false
            PersonalWake.file(context).writeText(reply.body)
            onNewModel()
            android.util.Log.i("JarvisWake", "personal wake model $version saved")
            true
        } catch (_: Exception) { false }
    }

    // ---------------------------------------------------------------------------------------------------------------

    private inline fun session(what: String, block: () -> Unit) {
        try {
            Thread.sleep(400)  // let the listener release the microphone
            block()
        } catch (error: Exception) {
            android.util.Log.e("JarvisWake", what, error)
            overlay.show(status = "Recording failed: ${error.message?.take(60)}", working = false, hideAfterMs = 6_000)
        } finally {
            micFree()
        }
    }

    /** Runs `record` with the microphone open; false when it couldn't open or the user stopped. */
    private inline fun withRecorder(record: (AudioRecord) -> Boolean): Boolean {
        val minBuffer = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, max(minBuffer, RATE * 2))
        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            overlay.show(status = "The microphone isn't available.", working = false, hideAfterMs = 4_000)
            return false
        }
        recorder.startRecording()
        val done = try { record(recorder) } finally { recorder.stop(); recorder.release() }
        if (!done) overlay.show(status = "Stopped.", working = false, hideAfterMs = 2_000)
        return done
    }

    /** Zip the recordings, send them to the PC, and wait (up to ~15 min) for the trained model. */
    private fun uploadAndWait(folder: File, path: String, timeoutMs: Int, sent: String, ready: String,
                              afterUpload: () -> Unit = {}): Boolean {
        overlay.show(you = "", status = "Sending to your PC…", working = true)
        val key = Jarvis.deviceKey(context) ?: run {
            overlay.show(status = "This phone isn't paired with the PC.", working = false, hideAfterMs = 5_000)
            return false
        }
        val reply = Jarvis.call(path, "POST", zip(folder), "application/zip", deviceKey = key, timeoutMs = timeoutMs)
        if (reply.status != 200) {
            overlay.show(status = "The PC couldn't take them (${reply.status}).", working = false, hideAfterMs = 8_000)
            return false
        }
        afterUpload()
        overlay.show(status = sent, working = true, hideAfterMs = 8_000)
        micFree()  // the listener can use the microphone again while the PC trains
        repeat(45) {
            Thread.sleep(20_000)
            if (stopped()) return false
            if (fetchModel()) {
                overlay.show(you = "", status = ready, working = false, fresh = true, hideAfterMs = 6_000)
                return true
            }
        }
        return false
    }

    companion object {
        const val RATE = 16000

        fun read(recorder: AudioRecord, samples: Int): ShortArray {
            val out = ShortArray(samples)
            var filled = 0
            while (filled < samples) {
                val n = recorder.read(out, filled, minOf(1600, samples - filled))
                if (n <= 0) break
                filled += n
            }
            return out
        }

        /** 16 kHz mono 16-bit PCM as a WAV file. */
        fun wav(pcm: ShortArray, rate: Int = RATE): ByteArray {
            val data = ByteBuffer.allocate(pcm.size * 2).order(ByteOrder.LITTLE_ENDIAN)
            pcm.forEach { data.putShort(it) }
            val header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN).apply {
                put("RIFF".toByteArray()); putInt(36 + pcm.size * 2); put("WAVE".toByteArray())
                put("fmt ".toByteArray()); putInt(16); putShort(1); putShort(1); putInt(rate); putInt(rate * 2)
                putShort(2); putShort(16); put("data".toByteArray()); putInt(pcm.size * 2)
            }
            return header.array() + data.array()
        }

        /** The folder's files (sorted, names only, no subfolders) as one zip. */
        fun zip(folder: File): ByteArray {
            val out = ByteArrayOutputStream()
            ZipOutputStream(out).use { zip ->
                folder.listFiles()?.filter { it.isFile }?.sortedBy { it.name }?.forEach { file ->
                    zip.putNextEntry(ZipEntry(file.name)); zip.write(file.readBytes()); zip.closeEntry()
                }
            }
            return out.toByteArray()
        }
    }
}
