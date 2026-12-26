package com.jarvis.local

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaCodec
import android.media.MediaCodecList
import android.media.MediaFormat
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.core.content.ContextCompat
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import java.util.concurrent.TimeUnit

/**
 * Sends this phone's microphone to the PC's speakers: the phone connects, sends the JSON config, then one binary message per 20 ms
 * Opus packet (4-byte sequence + packet). The PC sends nothing back except its close code and reason. Signed with this phone's
 * device key like every other call. Call [start]/[stop] on the main thread (and only with the microphone permission);
 * [onChange] runs on the main thread.
 */
internal class PcTalkStream(private val context: Context, private val onChange: () -> Unit) : PcSense {
    private val main = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var generation = 0
    @Volatile private var capture: Capture? = null
    override var running = false; private set
    override var status = "Stopped"; private set
    override var ended: String? = null; private set
    var talking = false; private set

    override fun start() {
        stop()
        val mine = ++generation
        running = true; ended = null; talking = false; status = "Connecting…"
        if (!hasOpusEncoder()) { fail(mine, "This phone can't encode Opus audio, so it can't talk through the PC."); return }
        val key = Jarvis.deviceKey(context)
        if (key == null) { fail(mine, "This phone isn't paired with a PC."); return }
        try {
            Jarvis.requireSystemTrust(Jarvis.base)
            val base = Jarvis.base.toHttpUrl()
            require(base.isHttps)
            val url = base.newBuilder().addPathSegments("api/v1/connect/speak").build()
            val builder = Request.Builder().url(url).header("X-Jarvis-Device", key)
            Jarvis.vpnSignature(url.toString(), "GET", url.encodedPath + (url.encodedQuery?.let { "?$it" } ?: ""))
                .forEach { (name, value) -> builder.header(name, value) }
            socket = client.newWebSocket(builder.build(), object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    if (generation != mine) return
                    webSocket.send(PcTalkCodec.configJson())   // the PC wants this first, within 5 seconds
                    val made = try {
                        Capture(
                            send = { packet -> if (PcTalkCodec.mayQueue(webSocket.queueSize())) webSocket.send(packet.toByteString()) },
                            onError = { why -> failFrom(webSocket, mine, why) },
                        )
                    } catch (_: SecurityException) { failFrom(webSocket, mine, "Allow the microphone to talk through the PC."); return }
                    catch (_: Exception) { null }
                    if (made == null) { failFrom(webSocket, mine, "This phone could not start its microphone or Opus encoder."); return }
                    capture = made
                    if (generation != mine) { made.close(); if (capture === made) capture = null; return }   // stopped while it was being built
                    main.post { if (generation == mine && running) { talking = true; status = "Talking through the PC"; onChange() } }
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
        capture?.close(); capture = null
        running = false; talking = false; status = "Stopped"
    }

    private fun failFrom(webSocket: WebSocket, mine: Int, message: String) {
        webSocket.close(1000, null)
        main.post { if (generation == mine) fail(mine, message); onChange() }
    }

    private fun fail(mine: Int, message: String) {
        if (generation != mine) return
        generation++   // ignore whatever the old socket says next
        socket?.cancel(); socket = null
        capture?.close(); capture = null
        running = false; talking = false; status = "Stopped"; ended = message
        onChange()
    }

    private fun finish(mine: Int, code: Int, reason: String) = main.post {
        if (generation != mine) return@post
        val was = talking
        generation++
        socket = null
        capture?.close(); capture = null
        running = false; talking = false; status = "Stopped"
        ended = PcTalkCodec.endMessage(code, reason, was)
        onChange()
    }

    /**
     * AudioRecord (voice-communication source, so the phone's echo cancelling and noise suppression apply; 48 kHz mono 16-bit)
     * into a MediaCodec "audio/opus" encoder (64 kbit/s). One input buffer is exactly one 20 ms packet (960 samples). The codec's
     * own header buffer (flag CODEC_CONFIG) is never sent: the PC decodes plain Opus packets.
     */
    private class Capture(private val send: (ByteArray) -> Unit, private val onError: (String) -> Unit) {
        @Volatile private var open = true
        private val codec: MediaCodec
        private val record: AudioRecord
        private val worker: Thread

        init {
            val format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_OPUS, PcTalkCodec.RATE, PcTalkCodec.CHANNELS)
            format.setInteger(MediaFormat.KEY_BIT_RATE, PcTalkCodec.BITRATE)
            codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_OPUS)
            try {
                codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                codec.start()
            } catch (e: Exception) { codec.release(); throw e }
            val frameBytes = PcTalkCodec.SAMPLES * 2
            val bytes = maxOf(AudioRecord.getMinBufferSize(PcTalkCodec.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT), frameBytes * 8)
            record = try {
                AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, PcTalkCodec.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, bytes)
            } catch (e: Exception) { codec.stop(); codec.release(); throw e }
            if (record.state != AudioRecord.STATE_INITIALIZED) { record.release(); codec.stop(); codec.release(); throw IllegalStateException("no microphone") }
            try { record.startRecording() } catch (e: Exception) { record.release(); codec.stop(); codec.release(); throw e }
            worker = Thread({ run(frameBytes) }, "pc-talk-capture").also { it.isDaemon = true; it.start() }
        }

        fun close() {
            open = false
            worker.interrupt()
        }

        private fun run(frameBytes: Int) {
            val info = MediaCodec.BufferInfo()
            val pcm = ByteArray(frameBytes)
            var seq = 0L
            var samples = 0L
            try {
                while (open) {
                    var filled = 0
                    while (open && filled < frameBytes) {
                        val n = record.read(pcm, filled, frameBytes - filled)
                        if (n < 0) { if (open) { open = false; onError("This phone's microphone stopped.") }; return }
                        filled += n
                    }
                    if (!open) break
                    val index = codec.dequeueInputBuffer(20_000)
                    if (index >= 0) {
                        val input = codec.getInputBuffer(index) ?: continue
                        input.clear(); input.put(pcm, 0, frameBytes)
                        codec.queueInputBuffer(index, 0, frameBytes, samples * 1_000_000L / PcTalkCodec.RATE, 0)
                        samples += PcTalkCodec.SAMPLES
                    }   // (no free input buffer: this 20 ms is dropped rather than building up delay)
                    while (open) {
                        val out = codec.dequeueOutputBuffer(info, 0)
                        if (out < 0) break   // INFO_* changes carry nothing this stream needs
                        val buffer = codec.getOutputBuffer(out)
                        if (buffer != null && info.size > 0 && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0) {
                            buffer.position(info.offset); buffer.limit(info.offset + info.size)
                            val opus = ByteArray(info.size)
                            buffer.get(opus)
                            PcTalkCodec.packet(seq, opus)?.let { send(it); seq++ }
                        }
                        codec.releaseOutputBuffer(out, false)
                    }
                }
            } catch (_: InterruptedException) {
            } catch (_: Exception) {
                if (open) { open = false; onError("This phone could not encode your voice.") }
            } finally {
                try { record.stop() } catch (_: Exception) {}
                try { record.release() } catch (_: Exception) {}
                try { codec.stop() } catch (_: Exception) {}
                try { codec.release() } catch (_: Exception) {}
            }
        }
    }

    private companion object {
        val client: OkHttpClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false).readTimeout(0, TimeUnit.MILLISECONDS).build()

        fun hasOpusEncoder(): Boolean = try {
            val format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_OPUS, PcTalkCodec.RATE, PcTalkCodec.CHANNELS)
            MediaCodecList(MediaCodecList.REGULAR_CODECS).findEncoderForFormat(format) != null
        } catch (_: Exception) { false }
    }
}

/** Talk through the PC: Start/Stop, a plain notice while the PC's speakers are live, and the PC's own words when it says no. */
@Composable
internal fun PcTalkScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val senses = rememberPcSenses()
    val stream = senses.sense(PcSenseKind.TALK) as PcTalkStream
    val begin = rememberTalkStarter(senses)
    BackHandler { onBack() }
    val denied = begin.denied
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column {
                Text("Talk through PC", style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text("Speak into this phone and be heard on the PC's speakers. The PC shows a notice while you talk.", style = JType.BodyMd, color = JColors.TextMuted)
            }
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (stream.running) SecondaryButton("Stop", { senses.stop(PcSenseKind.TALK) }, Modifier.fillMaxWidth(), danger = true)
                    else PrimaryButton("Start talking", { begin.begin() }, Modifier.fillMaxWidth())
                    Text(stream.status, style = JType.BodyMd, color = if (stream.running) JColors.Green else JColors.TextMuted,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite })
                    if (stream.talking) Text("PC speakers are on: everything this phone's microphone hears is playing on the PC.",
                        style = JType.BodyMd, color = JColors.Amber,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite })
                    senses.echoWarning()?.let { Text(it, style = JType.BodyMd, color = JColors.Amber) }
                    if (denied) Text("Allow the microphone for this app (Android settings) to talk through the PC.", style = JType.BodyMd, color = JColors.Amber)
                    stream.ended?.let { Text(it, style = JType.BodyMd, color = JColors.Amber,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite }) }
                    Text("Talking ends by itself after 30 minutes.", style = JType.BodySm, color = JColors.TextFaint)
                    Text("Talk through PC needs this phone's talk grant, and the PC's speakers must not be muted.", style = JType.BodySm, color = JColors.TextFaint)
                }
            }
        }
    }
}

/** Starts Talk through PC once the microphone permission is there (asks for it first when it is not). Shared by the Talk screen and the senses screen. */
internal class TalkStarter(val begin: () -> Unit, val denied: Boolean)

@Composable
internal fun rememberTalkStarter(senses: PcSenseHolder): TalkStarter {
    val context = LocalContext.current
    var denied by remember { mutableStateOf(false) }
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        denied = !granted
        if (granted) senses.start(PcSenseKind.TALK)
    }
    return TalkStarter({
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { denied = false; senses.start(PcSenseKind.TALK) }
        else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }, denied)
}
