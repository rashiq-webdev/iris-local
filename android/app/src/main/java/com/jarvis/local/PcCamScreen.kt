package com.jarvis.local

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Handler
import android.os.Looper
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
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
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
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
import java.util.concurrent.TimeUnit

/**
 * Watches the PC's camera: the PC sends a JSON config, then one JPEG per message (about 8 a second). The phone sends nothing.
 * Signed with this phone's device key like every other call. Call [start]/[stop] on the main thread; [onChange] runs on the main thread.
 */
internal class PcCamStream(private val context: Context, private val onChange: () -> Unit) : PcSense {
    private val main = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var generation = 0
    override var running = false; private set
    override var status = "Stopped"; private set
    override var ended: String? = null; private set
    var frames = 0; private set
    var camera = ""; private set
    /** The newest picture, or null. Never kept after Stop. */
    var bitmap: Bitmap? = null; private set
    private var posted = false

    override fun start() {
        stop()
        val mine = ++generation
        running = true; ended = null; status = "Connecting…"; frames = 0; camera = ""; bitmap = null
        val key = Jarvis.deviceKey(context)
        if (key == null) { fail(mine, "This phone isn't paired with a PC."); return }
        try {
            Jarvis.requireSystemTrust(Jarvis.base)
            val base = Jarvis.base.toHttpUrl()
            require(base.isHttps)
            val url = base.newBuilder().addPathSegments("api/v1/connect/camera").build()
            val builder = Request.Builder().url(url).header("X-Jarvis-Device", key)
            Jarvis.vpnSignature(url.toString(), "GET", url.encodedPath + (url.encodedQuery?.let { "?$it" } ?: ""))
                .forEach { (name, value) -> builder.header(name, value) }
            socket = client.newWebSocket(builder.build(), object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    if (generation != mine) return
                    val config = PcCamCodec.parseConfig(text)
                    if (config == null) { failFrom(webSocket, mine, "The PC sent a picture this phone can't show."); return }
                    main.post { if (generation == mine && running) { camera = config.camera; status = "Watching the PC camera"; onChange() } }
                }

                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    if (generation != mine) return
                    val data = bytes.toByteArray()
                    val decoded = if (PcCamCodec.looksLikeJpeg(data)) BitmapFactory.decodeByteArray(data, 0, data.size) else null
                    if (decoded == null) { failFrom(webSocket, mine, "The PC sent a picture this phone can't show."); return }
                    main.post {
                        if (generation != mine) return@post
                        bitmap = decoded; frames++
                        if (!posted) { posted = true; main.post { posted = false; onChange() } }
                    }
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
        running = false; status = "Stopped"; bitmap = null
    }

    private fun failFrom(webSocket: WebSocket, mine: Int, message: String) {
        webSocket.close(1000, null)
        main.post { if (generation == mine) fail(mine, message); onChange() }
    }

    private fun fail(mine: Int, message: String) {
        if (generation != mine) return
        generation++   // ignore whatever the old socket says next
        socket?.cancel(); socket = null
        running = false; status = "Stopped"; ended = message; bitmap = null
        onChange()
    }

    private fun finish(mine: Int, code: Int, reason: String) = main.post {
        if (generation != mine) return@post
        val heard = frames > 0
        generation++
        socket = null
        running = false; status = "Stopped"; bitmap = null
        ended = PcCamCodec.endMessage(code, reason, heard)
        onChange()
    }

    private companion object {
        val client: OkHttpClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false).readTimeout(0, TimeUnit.MILLISECONDS).build()
    }
}

/** Watch the PC's camera live: Start/Stop, what is happening, the picture, and the PC's own words when it says no. */
@Composable
internal fun PcCamScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val senses = rememberPcSenses()
    val stream = senses.sense(PcSenseKind.CAMERA) as PcCamStream
    // The stream belongs to the app, not this screen: it keeps running when you leave; the activity stops everything when the app goes to the background.
    BackHandler { onBack() }
    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column {
                Text("PC camera", style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text("Watch the PC's webcam live on this phone. The PC shows a notice while you watch.", style = JType.BodyMd, color = JColors.TextMuted)
            }
            Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (stream.running) SecondaryButton("Stop", { senses.stop(PcSenseKind.CAMERA) }, Modifier.fillMaxWidth(), danger = true)
                    else PrimaryButton("Start watching", { senses.start(PcSenseKind.CAMERA) }, Modifier.fillMaxWidth())
                    Text(stream.status, style = JType.BodyMd, color = if (stream.running) JColors.Green else JColors.TextMuted,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite })
                    stream.ended?.let { Text(it, style = JType.BodyMd, color = JColors.Amber,
                        modifier = Modifier.semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite }) }
                    stream.bitmap?.let { b ->
                        Image(b.asImageBitmap(), contentDescription = null, contentScale = ContentScale.Fit,
                            modifier = Modifier.fillMaxWidth().aspectRatio(b.width.toFloat() / b.height.toFloat())
                                .semantics { contentDescription = "Live picture from the PC camera" })
                        if (stream.camera.isNotEmpty()) Text(stream.camera, style = JType.BodySm, color = JColors.TextFaint)
                    }
                    Text("Watching ends by itself after 30 minutes.", style = JType.BodySm, color = JColors.TextFaint)
                    Text("Allow PC camera must be switched on at the PC, and this phone needs the PC camera grant.", style = JType.BodySm, color = JColors.TextFaint)
                }
            }
        }
    }
}
