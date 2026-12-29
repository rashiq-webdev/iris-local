package com.jarvis.local

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** The two things the PC can send as sound. Each is its own WebSocket route and its own per-phone grant. */
internal enum class PcAudioKind(val path: String, val title: String, val what: String) {
    MIC("api/v1/connect/mic", "PC microphone", "PC microphone"),
    SOUND("api/v1/connect/audio", "PC system sound", "PC sound"),
}

/**
 * Plays the PC's Opus stream (microphone or system sound) on this phone. The PC sends a config, this phone answers "ready", then
 * every binary message (4-byte sequence + Opus packet) is queued for decoding and acknowledged ("ack n"). Signed with this phone's
 * device key like every other call. Call [start]/[stop] on the main thread; [onChange] runs on the main thread.
 */
internal class PcAudioStream(private val context: Context, private val kind: PcAudioKind, private val onChange: () -> Unit) : PcSense {
    private val main = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var generation = 0
    @Volatile private var playback: Playback? = null
    override var running = false; private set
    override var status = "Stopped"; private set
    override var ended: String? = null; private set
    var packets = 0; private set

    private val link = SocketRoutes(context, "the ${kind.what}", client)
    private var tries = 0
    private var worked = false        // it has carried something since the owner pressed Start

    override fun start() {
        tries = 0; worked = false; link.reset()
        connect()
    }

    private fun connect() {
        stop()
        val mine = ++generation
        running = true; ended = null; status = if (worked) "Reconnecting…" else "Connecting…"; packets = 0
        if (Iris.deviceKey(context) == null) { fail(mine, "This phone isn't paired with a PC."); return }
        try {
            socket = link.open("/" + kind.path, object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    if (generation != mine) return
                    if (playback != null || PcAudioCodec.parseConfig(text) == null) { failFrom(webSocket, mine, "The PC sent audio this phone can't play."); return }
                    val made = try { Playback { why -> failFrom(webSocket, mine, why) } } catch (_: Exception) { null }
                    if (made == null) { failFrom(webSocket, mine, "This phone can't decode Opus audio."); return }
                    playback = made
                    if (generation != mine) { made.close(); if (playback === made) playback = null; return }   // stopped while it was being built
                    webSocket.send("ready")
                    main.post { if (generation == mine && running) { status = "Listening · Opus"; onChange() } }
                }

                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    if (generation != mine) return
                    val pb = playback
                    val packet = PcAudioCodec.parsePacket(bytes.toByteArray())
                    if (pb == null || packet == null) { failFrom(webSocket, mine, "The PC sent audio this phone can't play."); return }
                    pb.offer(packet.opus)
                    webSocket.send(PcAudioCodec.ack(packet.seq))   // after queueing: the PC sends the next only when this arrives
                    main.post { if (generation == mine) { packets++; worked = true; tries = 0 } }
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    webSocket.close(1000, null)
                    finish(mine, code, reason)
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    finish(mine, response?.code ?: -1, "")
                }
            })
        } catch (e: Exception) {
            fail(mine, (e as? SocketRoutes.Problem)?.message ?: "Couldn't reach your PC.")
        }
    }

    override fun stop() {
        generation++
        socket?.close(1000, null); socket = null
        playback?.close(); playback = null
        running = false; status = "Stopped"
    }

    private fun failFrom(webSocket: WebSocket, mine: Int, message: String) {
        webSocket.close(1000, null)
        main.post { if (generation == mine) fail(mine, message); onChange() }
    }

    private fun fail(mine: Int, message: String) {
        if (generation != mine) return
        generation++   // ignore whatever the old socket says next
        socket?.cancel(); socket = null
        playback?.close(); playback = null
        running = false; status = "Stopped"; ended = message
        onChange()
    }

    private fun finish(mine: Int, code: Int, reason: String) = main.post {
        if (generation != mine) return@post
        val heard = packets > 0
        generation++
        socket = null
        playback?.close(); playback = null
        if (link.moveOn(code, SenseRetry.leaveHome(code, heard, reason))) { connect(); onChange(); return@post }
        val wait = SenseRetry.waitFor(code, worked, tries)
        if (wait != null) {      // still "running": Stop and leaving the app end the wait too
            tries++; status = "Reconnecting…"
            val waiting = generation
            main.postDelayed({ if (generation == waiting && running) { connect(); onChange() } }, wait)
            onChange()
            return@post
        }
        running = false; status = "Stopped"
        ended = link.problem ?: PcAudioCodec.endMessage(code, reason, kind.what, heard || worked)
        onChange()
    }

    /**
     * Opus decoder (MediaCodec "audio/opus": OpusHead as csd-0, pre-skip and seek pre-roll as csd-1/csd-2) feeding an AudioTrack
     * (PCM 16-bit stereo 48 kHz). A small jitter buffer: playing starts when [PREBUFFER] packets (80 ms) are queued, and again
     * after a run dry. The queue is capped; when it overflows the oldest packet is dropped, so the delay stays bounded.
     */
    private class Playback(private val onError: (String) -> Unit) {
        private val queue = LinkedBlockingQueue<ByteArray>()
        @Volatile private var open = true
        private val codec: MediaCodec
        private val track: AudioTrack
        private val worker: Thread

        init {
            val format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_OPUS, PcAudioCodec.RATE, PcAudioCodec.CHANNELS)
            format.setByteBuffer("csd-0", ByteBuffer.wrap(PcAudioCodec.opusHead()))
            format.setByteBuffer("csd-1", ByteBuffer.wrap(PcAudioCodec.nanos(PcAudioCodec.PRE_SKIP * 1_000_000_000L / PcAudioCodec.RATE)))
            format.setByteBuffer("csd-2", ByteBuffer.wrap(PcAudioCodec.nanos(PcAudioCodec.SEEK_PREROLL_NS)))
            codec = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
            try {
                codec.configure(format, null, null, 0)
                codec.start()
            } catch (e: Exception) { codec.release(); throw e }
            val wanted = PcAudioCodec.RATE   // bytes: 250 ms of 16-bit stereo
            val bytes = maxOf(AudioTrack.getMinBufferSize(PcAudioCodec.RATE, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT), wanted)
            track = try {
                AudioTrack.Builder()
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                    .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(PcAudioCodec.RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build())
                    .setBufferSizeInBytes(bytes).setTransferMode(AudioTrack.MODE_STREAM).build()
            } catch (e: Exception) { codec.stop(); codec.release(); throw e }
            worker = Thread({ run() }, "pc-audio-playback").also { it.isDaemon = true; it.start() }
        }

        fun offer(packet: ByteArray) {
            while (!queue.offer(packet)) { queue.poll() }
            if (queue.size > MAX_QUEUE) queue.poll()
        }

        fun close() {
            open = false
            worker.interrupt()
            try { track.pause(); track.flush() } catch (_: Exception) {}   // lets a blocked write return
        }

        private fun run() {
            val info = MediaCodec.BufferInfo()
            var primed = false
            var started = false
            var float = false
            var pts = 0L
            var framesWritten = 0L
            var scratch = ShortArray(0)
            try {
                while (open) {
                    if (!primed) {
                        if (queue.size < PREBUFFER) { Thread.sleep(5); continue }
                        primed = true
                    }
                    val packet = queue.poll(25, TimeUnit.MILLISECONDS)
                    if (packet == null) {
                        // A late packet is not a dry track: only when everything written has been played is it time to refill.
                        if (started && track.playbackHeadPosition.toLong() and 0xFFFFFFFFL >= framesWritten) { primed = false; track.pause(); started = false }
                        continue
                    }
                    val index = codec.dequeueInputBuffer(10_000)
                    if (index >= 0) {
                        val input = codec.getInputBuffer(index) ?: continue
                        input.clear(); input.put(packet)
                        codec.queueInputBuffer(index, 0, packet.size, pts, 0)
                        pts += 1_000_000L * PcAudioCodec.SAMPLES / PcAudioCodec.RATE
                    }
                    while (open) {
                        val out = codec.dequeueOutputBuffer(info, 0)
                        if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                            // 16-bit PCM unless the decoder says it produces floats: never read one as the other.
                            float = codec.outputFormat.getInteger(MediaFormat.KEY_PCM_ENCODING, AudioFormat.ENCODING_PCM_16BIT) == AudioFormat.ENCODING_PCM_FLOAT
                            continue
                        }
                        if (out < 0) break
                        val buffer = codec.getOutputBuffer(out)
                        if (buffer != null && info.size > 0) {
                            buffer.position(info.offset); buffer.limit(info.offset + info.size)
                            if (!started) { track.play(); started = true }
                            val written = if (float) {
                                val floats = buffer.order(ByteOrder.nativeOrder()).asFloatBuffer()
                                val count = floats.remaining()
                                if (scratch.size < count) scratch = ShortArray(count)
                                for (i in 0 until count) scratch[i] = (floats.get().coerceIn(-1f, 1f) * 32767f).toInt().toShort()
                                track.write(scratch, 0, count)
                            } else track.write(buffer, info.size, AudioTrack.WRITE_BLOCKING)
                            if (written > 0) framesWritten += if (float) written / PcAudioCodec.CHANNELS else written / (2 * PcAudioCodec.CHANNELS)
                            if (written < 0 && open) { onError("This phone could not play the audio."); open = false }
                        }
                        codec.releaseOutputBuffer(out, false)
                    }
                }
            } catch (_: InterruptedException) {
            } catch (_: Exception) {
                if (open) { open = false; onError("This phone could not play the audio.") }
            } finally {
                try { codec.stop() } catch (_: Exception) {}
                try { codec.release() } catch (_: Exception) {}
                try { track.release() } catch (_: Exception) {}
            }
        }

        private companion object {
            const val PREBUFFER = 4
            const val MAX_QUEUE = 25
        }
    }

    private companion object {
        val client: OkHttpClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false).readTimeout(0, TimeUnit.MILLISECONDS).build()
    }
}
