package com.jarvis.local

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Handler
import android.os.Looper
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** The two things the PC can send as sound. Each is its own WebSocket route and its own per-phone grant. */
internal enum class PcAudioKind(val path: String, val title: String, val what: String, val intro: String, val cap: String, val idleHint: String) {
    MIC("api/v1/connect/mic", "PC microphone", "PC microphone",
        "Hear what the PC's microphone picks up, live on this phone. The PC shows a notice while you listen.",
        "Listening ends by itself after 30 minutes.",
        "Allow PC microphone must be switched on at the PC, and this phone needs the microphone grant."),
    SOUND("api/v1/connect/audio", "PC system sound", "PC sound",
        "Hear what the PC is playing, live on this phone.",
        "Listening ends by itself after 15 minutes.",
        "Allow PC sound must be switched on at the PC, and this phone needs the PC sound grant."),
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

    override fun start() {
        stop()
        val mine = ++generation
        running = true; ended = null; status = "Connecting…"; packets = 0
        val key = Jarvis.deviceKey(context)
        if (key == null) { fail(mine, "This phone isn't paired with a PC."); return }
        try {
            Jarvis.requireSystemTrust(Jarvis.base)
            val base = Jarvis.base.toHttpUrl()
            require(base.isHttps)
            val url = base.newBuilder().addPathSegments(kind.path).build()
            val builder = Request.Builder().url(url).header("X-Jarvis-Device", key)
            Jarvis.vpnSignature(url.toString(), "GET", url.encodedPath + (url.encodedQuery?.let { "?$it" } ?: ""))
                .forEach { (name, value) -> builder.header(name, value) }
            socket = client.newWebSocket(builder.build(), object : WebSocketListener() {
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
                    main.post { if (generation == mine) packets++ }
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    webSocket.close(1000, null)
                    finish(mine, code, reason)
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    finish(mine, response?.code ?: -1, "")
                }
            })
        } catch (_: Exception) {
            fail(mine, "Couldn't reach your PC.")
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
        running = false; status = "Stopped"
        ended = PcAudioCodec.endMessage(code, reason, kind.what, heard)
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

/** Listen to the PC's microphone or system sound: Start/Stop, what is happening, and the PC's own words when it says no. */
@Composable
internal fun PcAudioScreen(kind: PcAudioKind, onBack: () -> Unit, modifier: Modifier = Modifier) {
    val senses = rememberPcSenses()
    val sense = if (kind == PcAudioKind.MIC) PcSenseKind.MIC else PcSenseKind.SOUND
    val stream = senses.sense(sense)
    // The stream belongs to the app, not this screen: it keeps running when you leave; the activity stops everything when the app goes to the background.
    BackHandler { onBack() }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column {
                Text(kind.title, style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text(kind.intro, style = JType.BodyMd, color = JColors.TextMuted)
            }
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (stream.running) SecondaryButton("Stop", { senses.stop(sense) }, Modifier.fillMaxWidth(), danger = true)
                    else PrimaryButton("Start listening", { senses.start(sense) }, Modifier.fillMaxWidth())
                    Text(stream.status, style = JType.BodyMd, color = if (stream.running) JColors.Green else JColors.TextMuted,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite })
                    stream.ended?.let { Text(it, style = JType.BodyMd, color = JColors.Amber,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite }) }
                    if (kind == PcAudioKind.SOUND) senses.echoWarning()?.let { Text(it, style = JType.BodyMd, color = JColors.Amber) }
                    Text(kind.cap, style = JType.BodySm, color = JColors.TextFaint)
                    Text(kind.idleHint, style = JType.BodySm, color = JColors.TextFaint)
                }
            }
        }
    }
}
