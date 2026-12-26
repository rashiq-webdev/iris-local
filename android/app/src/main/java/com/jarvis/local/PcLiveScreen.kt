package com.jarvis.local

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Handler
import android.os.Looper
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.displayCutout
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.height
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.geometry.isSpecified
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject
import java.nio.ByteBuffer
import java.util.concurrent.TimeUnit

/**
 * One live view of the PC's screen over the PC's own picture stream (`/screen/ws`): changed tiles as JPEGs, each message
 * acknowledged so a slow link never builds a backlog. View only. The PC ends it on pause, on lock (or when viewing is switched off) and
 * says why (close code 4000). Signed with this phone's device key like every other call. Call [start]/[stop] on the main thread.
 */
internal class PcLiveStream(private val context: Context, private val onChange: () -> Unit) {
    private val main = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var generation = 0
    var bitmap: Bitmap? = null; private set
    var info = "Connecting…"; private set
    var ended: String? = null; private set
    var frames = 0; private set
    /** True while the pictures are the PC's protected screen (UAC prompt, lock screen): taps must then be signed. */
    @Volatile var secure = false; private set
    /** H.264 video instead of pictures (the PC's /screen/video); falls back to pictures by itself when this phone can't decode it. */
    var video = false; private set
    var monitors: List<String> = emptyList(); private set
    var monitor = 0; private set
    private var lastQuality = ""
    private var codec: MediaCodec? = null
    private var shape = ""
    private var waitKey = true
    private var stamp = 0L
    private var spare: Bitmap? = null
    private var posted = false
    private var prefix = ""
    private var fpsCount = 0
    private var fpsSince = 0L
    @Volatile private var fps = 0
    @Volatile private var convertMs = 0L

    // Which way the pictures come: straight over the home Wi-Fi when a signed probe proved it (LanClient.current), else the
    // saved address. Before, they always took the saved address: with a tunnel saved, every picture went out to the internet
    // and back while the phone sat next to the PC.
    private var viaHome: LanClient.Endpoint? = null
    private var homeFailures = 0

    /** While the saved address is in use: move to the home Wi-Fi once it is proven (it may be a few seconds late). */
    private fun watchForHome(mine: Int) {
        main.postDelayed({
            if (generation != mine || ended != null) return@postDelayed
            if (LiveRoute.moveHome(viaHome != null, LanClient.current(context) != null, homeFailures)) start(lastQuality, video, monitor)
            else {
                // Nothing else in this window checks the home Wi-Fi again while it stays open (paced by RecoveryPolicy).
                if (homeFailures < LiveRoute.MAX_HOME_FAILURES) SelfHeal.request(context, "the live view is on the saved address")
                watchForHome(mine)
            }
        }, 5_000L)
    }

    fun restart() { reconnects = 0; homeFailures = 0; start(lastQuality, video, monitor) }

    /** Automatic reconnects since the last good frame: a dropped connection (network change, brief Wi-Fi/VPN loss, PC send
     *  timeout) after the view was working comes back by itself, up to [MAX_RECONNECTS] times, before it says it ended. */
    private var reconnects = 0
    private val MAX_RECONNECTS = 3

    fun start(quality: String, useVideo: Boolean = false, monitorIndex: Int = 0) {
        stop()
        val mine = ++generation
        lastQuality = quality; video = useVideo; monitor = monitorIndex; monitors = emptyList()
        if (!useVideo) prefix = ""
        ended = null; info = "Connecting…"; frames = 0; waitKey = true; shape = ""
        val key = Jarvis.deviceKey(context)
        if (key == null) { ended = "This phone isn't paired with a PC."; onChange(); return }
        try {
            val home = if (homeFailures < LiveRoute.MAX_HOME_FAILURES) LanClient.current(context) else null
            viaHome = home
            android.util.Log.i("IrisRoute", "live view over ${if (home != null) "the home Wi-Fi" else "the saved address"}")
            if (home == null) Jarvis.requireSystemTrust(Jarvis.base)
            val base = (home?.base ?: Jarvis.base).toHttpUrl()
            require(base.isHttps)
            val url = base.newBuilder().addPathSegments(if (useVideo) "screen/video" else "screen/ws").addQueryParameter("q", quality)
                .also { if (useVideo) it.addQueryParameter("m", monitorIndex.toString()) }.build()
            val builder = Request.Builder().url(url).header("X-Jarvis-Device", key)
            val path = url.encodedPath + (url.encodedQuery?.let { "?$it" } ?: "")
            (if (home != null) DeviceIdentity.signRequest("GET", path) else Jarvis.vpnSignature(url.toString(), "GET", path))
                .forEach { (name, value) -> builder.header(name, value) }
            if (home == null) watchForHome(mine)
            socket = (if (home != null) LiveRoute.homeClient(client, home) else client).newWebSocket(builder.build(), object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    if (useVideo) { onVideo(webSocket, bytes.toByteArray(), mine); return }
                    // Decode on this network thread; hand only the result to the main thread.
                    val ok = try { paint(bytes.toByteArray()) } catch (_: Exception) { false }
                    if (!ok) { webSocket.send("full") } else webSocket.send("ack")
                    main.post { if (generation == mine) { frames++; reconnects = 0; onChange() } }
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
            ended = "Couldn't reach your PC."
            onChange()
        }
    }

    private fun finish(mine: Int, code: Int, reason: String) = main.post {
        if (generation != mine) return@post
        val home = viaHome
        if (home != null && LiveRoute.leaveHome(code, frames)) {
            // The home Wi-Fi didn't carry it: the saved address, at once. It also gives the real answer to "not allowed".
            homeFailures++
            android.util.Log.i("IrisRoute", "live view left the home Wi-Fi: code $code after $frames pictures")
            if (code == 403 || code == 4403) SelfHeal.noteRefused(context)
            else { LanClient.markDown(); SelfHeal.noteFailure(context) }
            start(lastQuality, video, monitor)
            return@post
        }
        val final = code == 4000 || code == 4401 || code == 4403 || code == 401 || code == 403 || code == 4010
        if (!final && (frames > 0 || reconnects > 0) && reconnects < MAX_RECONNECTS) {
            reconnects++
            info = "Reconnecting… ($reconnects of $MAX_RECONNECTS)"
            onChange()
            val again = generation
            main.postDelayed({ if (generation == again && ended == null) start(lastQuality, video, monitor) }, 1_500L * reconnects)
            return@post
        }
        // No video from the PC (older PC, 4010, never got a frame): use pictures instead.
        if (video && (code == 4010 || (frames == 0 && code != 4000 && code != 4401 && code != 4403))) { fallBack("The PC can't send video; showing pictures."); return@post }
        ended = when {
            code == 4000 -> reason.ifBlank { "Live view stopped." }
            code == 4401 -> "Sign in again to watch live."
            code == 4403 -> reason.ifBlank { "This phone isn't allowed to see the PC screen." }
            code == 401 || code == 403 -> "This phone isn't allowed to see the PC screen."
            frames > 0 -> "The live view ended."
            else -> "Couldn't reach your PC."
        }
        onChange()
    }

    /** One message: 4-byte length, JSON header with the tiles' boxes and sizes, then the JPEG bytes in order. */
    private fun paint(data: ByteArray): Boolean {
        val size = ByteBuffer.wrap(data, 0, 4).int
        val head = JSONObject(String(data, 4, size, Charsets.UTF_8))
        val tiles = head.getJSONArray("tiles")
        if (tiles.length() > 0) secure = head.optBoolean("secure")  // an "alive" message has no tiles and says nothing
        var offset = 4 + size
        var target = bitmap
        val w = head.optInt("w"); val h = head.optInt("h")
        if (w > 0 && h > 0 && (target == null || target.width != w || target.height != h)) {
            target = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888); bitmap = target
        }
        if (target == null) return false
        val canvas = Canvas(target)
        for (i in 0 until tiles.length()) {
            val tile = tiles.getJSONArray(i)
            val length = tile.getInt(4)
            val piece = BitmapFactory.decodeByteArray(data, offset, length) ?: return false
            canvas.drawBitmap(piece, tile.getInt(0).toFloat(), tile.getInt(1).toFloat(), null)
            piece.recycle()
            offset += length
        }
        info = "Live · ${head.optInt("lag")} ms"
        return true
    }

    fun stop() {
        generation++
        socket?.cancel()
        socket = null
        releaseCodec()
    }

    private fun fallBack(why: String) {
        prefix = "$why "
        start(lastQuality, false, 0)
    }

    private fun releaseCodec() {
        val c = codec; codec = null; shape = ""
        if (c != null) Thread { try { c.stop() } catch (_: Exception) { }; try { c.release() } catch (_: Exception) { } }.start()
    }

    /** One video message: 4-byte length, JSON header ("hello" with the monitors, or a "frame"), then the H.264 bytes. */
    private fun onVideo(webSocket: WebSocket, data: ByteArray, mine: Int) {
        try {
            val size = ByteBuffer.wrap(data, 0, 4).int
            val head = JSONObject(String(data, 4, size, Charsets.UTF_8))
            val offset = 4 + size
            when (head.optString("type")) {
                "hello" -> {
                    val list = head.optJSONArray("monitors")
                    val names = (0 until (list?.length() ?: 0)).map { i ->
                        val m = list!!.getJSONObject(i)
                        "Monitor ${m.optInt("index") + 1}${if (m.optBoolean("primary")) " (main)" else ""} \u00b7 ${m.optInt("w")}\u00d7${m.optInt("h")}"
                    }
                    main.post { if (generation == mine) { monitors = names; monitor = head.optInt("monitor"); onChange() } }
                }
                "frame" -> {
                    val w = head.optInt("w"); val h = head.optInt("h")
                    if (head.optBoolean("key")) {
                        val wanted = "${w}x$h"
                        if (codec == null || wanted != shape) { releaseCodec(); codec = newCodec(w, h, mine); shape = wanted }
                        waitKey = false
                    }
                    val c = codec
                    if (!waitKey && c != null) {
                        val index = c.dequeueInputBuffer(30_000)
                        if (index >= 0) {
                            val buffer = c.getInputBuffer(index)!!
                            buffer.clear(); buffer.put(data, offset, data.size - offset)
                            stamp += 33_333
                            c.queueInputBuffer(index, 0, data.size - offset, stamp, 0)
                        } else { waitKey = true; webSocket.send("key") }  // the decoder is behind: skip to the next key frame
                    }
                    webSocket.send("ack")
                    val enc = head.optString("encoder").let { if (it.contains("nvenc")) "NVENC" else if (it.contains("qsv")) "Quick Sync" else if (it.isNotEmpty()) "x264" else "" }
                    main.post { if (generation == mine) info = prefix + "Video \u00b7 H.264" + (if (enc.isNotEmpty()) " \u00b7 $enc" else "") + " \u00b7 ${head.optString("profile")} \u00b7 $fps fps \u00b7 ${convertMs} ms/frame" }
                }
            }
        } catch (e: Exception) {
            main.post { if (generation == mine) fallBack("This phone can't play the video; showing pictures.") }
        }
    }

    private fun newCodec(w: Int, h: Int, mine: Int): MediaCodec {
        val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h)
        if (android.os.Build.VERSION.SDK_INT >= 30) format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
        val c = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        c.configure(format, null, null, 0)
        c.start()
        Thread({
            val info = MediaCodec.BufferInfo()
            try {
                while (generation == mine && codec === c) {
                    val index = c.dequeueOutputBuffer(info, 50_000)
                    if (index < 0) continue
                    val image = c.getOutputImage(index)
                    if (image != null) { try { show(image) } finally { image.close() } }
                    c.releaseOutputBuffer(index, false)
                }
            } catch (e: Exception) {
                main.post { if (generation == mine && codec === c) fallBack("This phone's video decoder stopped; showing pictures.") }
            }
        }, "iris-video-decode").apply { isDaemon = true }.start()
        return c
    }

    /** The decoded picture (YUV) into the bitmap the screen draws, alternating two bitmaps so drawing never sees a half-written one. */
    private fun show(image: android.media.Image) {
        val began = android.os.SystemClock.elapsedRealtime()
        val crop = image.cropRect
        val w = crop.width() and 1.inv(); val h = crop.height() and 1.inv()
        if (w <= 0 || h <= 0) return
        val nv21 = ByteArray(w * h * 3 / 2)
        val yPlane = image.planes[0]; val uPlane = image.planes[1]; val vPlane = image.planes[2]
        val yBuf = yPlane.buffer; val uBuf = uPlane.buffer; val vBuf = vPlane.buffer
        var pos = 0
        for (row in 0 until h) {
            yBuf.position((crop.top + row) * yPlane.rowStride + crop.left)
            yBuf.get(nv21, pos, w); pos += w
        }
        val semiPlanar = uPlane.pixelStride == 2 && vPlane.pixelStride == 2 && crop.left == 0
        for (row in 0 until h / 2) {
            val base = (crop.top / 2 + row)
            if (semiPlanar) {
                // The usual layout (NV12 from the decoder): the V plane already reads V,U,V,U..., which is exactly NV21's chroma row.
                vBuf.position(base * vPlane.rowStride)
                vBuf.get(nv21, pos, minOf(w, vBuf.remaining())); pos += w
                continue
            }
            for (col in 0 until w / 2) {
                val c = crop.left / 2 + col
                nv21[pos++] = vBuf.get(base * vPlane.rowStride + c * vPlane.pixelStride)
                nv21[pos++] = uBuf.get(base * uPlane.rowStride + c * uPlane.pixelStride)
            }
        }
        val jpeg = java.io.ByteArrayOutputStream(w * h / 4)
        android.graphics.YuvImage(nv21, android.graphics.ImageFormat.NV21, w, h, null).compressToJpeg(android.graphics.Rect(0, 0, w, h), 85, jpeg)
        val bytes = jpeg.toByteArray()
        val options = BitmapFactory.Options().apply {
            inMutable = true
            val reuse = spare
            if (reuse != null && reuse.width == w && reuse.height == h && reuse !== bitmap) inBitmap = reuse
        }
        val decoded = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options) ?: return
        spare = bitmap
        bitmap = decoded
        frames++; reconnects = 0
        val now = android.os.SystemClock.elapsedRealtime()
        convertMs = now - began
        fpsCount++
        if (now - fpsSince >= 1000) { fps = (fpsCount * 1000L / (now - fpsSince)).toInt(); fpsCount = 0; fpsSince = now }
        if (!posted) { posted = true; main.post { posted = false; onChange() } }
    }

    private companion object {
        val client: OkHttpClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false).readTimeout(0, TimeUnit.MILLISECONDS).build()
    }
}

/** When the live view uses the home Wi-Fi and when it leaves it (plain rules, tested on the JVM). */
internal object LiveRoute {
    /** The client for the home Wi-Fi: it trusts exactly the paired PC's certificate, and gives up quickly. */
    fun homeClient(client: OkHttpClient, home: LanClient.Endpoint): OkHttpClient = client.newBuilder()
        .connectTimeout(3, TimeUnit.SECONDS)
        .sslSocketFactory(LanClient.pinnedFactory(home.fingerprint), LanClient.pinnedTrust(home.fingerprint))
        .hostnameVerifier { _, _ -> true }  // the pin decides, as in Jarvis.send
        .build()

    const val MAX_HOME_FAILURES = 2  // in one view: a Wi-Fi that keeps failing must not keep interrupting the picture

    fun moveHome(onHome: Boolean, homeProven: Boolean, failures: Int): Boolean =
        !onHome && homeProven && failures < MAX_HOME_FAILURES

    /** Leave for the saved address: it never showed a picture, or the PC's guard closed it. Not when the owner stopped the
     *  view (4000) or this PC sends no video (4010): the other way round would say the same. */
    fun leaveHome(code: Int, frames: Int): Boolean = when (code) {
        4000, 4010 -> false
        401, 403, 4401, 4403 -> true
        else -> frames == 0
    }
}

/**
 * The PC's screen as a native screen (it used to be a canvas in the PC's web page), with the old page's controls:
 * Control on/off (off = only watch, pinch and pan), touch mode (tap click, double-tap, hold = right click, Drag toggle),
 * trackpad mode (slide to move, tap to click, scroll strip), scroll, zoom, the PC keyboard (text, arrows, Ctrl + letter,
 * shortcuts), picture quality, Privacy mode and full screen.
 */
@Composable
internal fun PcLiveScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    var tick by remember { mutableStateOf(0) }
    var quality by rememberSaveable { mutableStateOf("") }
    var videoOn by rememberSaveable { mutableStateOf(false) }
    var monitorIndex by rememberSaveable { mutableStateOf(0) }
    val stream = remember { PcLiveStream(context) { tick++ } }
    DisposableEffect(quality, videoOn, monitorIndex) {
        stream.start(quality, videoOn, monitorIndex)
        onDispose { stream.stop() }
    }
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var note by remember { mutableStateOf<String?>(null) }
    var typed by remember { mutableStateOf("") }  // not rememberSaveable: what is typed here may be a PIN
    // Which side is slow: re-checked every 8 seconds while the view is open (phone internet, PC internet, phone-to-PC).
    var netText by remember { mutableStateOf<String?>(null) }
    // Where the finger just tapped: a ring drawn at once, so a tap feels answered before the PC's screen has changed.
    var tapMark by remember { mutableStateOf<Pair<androidx.compose.ui.geometry.Offset, Long>?>(null) }
    androidx.compose.runtime.LaunchedEffect(tapMark) { if (tapMark != null) { kotlinx.coroutines.delay(450); tapMark = null } }
    androidx.compose.runtime.LaunchedEffect(Unit) {
        while (true) {
            val reading = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { LiveNetCheck.measure(context) }
            netText = LiveNetCheck.verdict(reading)
            kotlinx.coroutines.delay(8_000)
        }
    }
    var control by rememberSaveable { mutableStateOf(false) }
    var trackpad by rememberSaveable { mutableStateOf(false) }
    var drag by remember { mutableStateOf(false) }
    var showKeys by rememberSaveable { mutableStateOf(false) }
    var ctrlRow by remember { mutableStateOf(false) }
    var zoom by rememberSaveable { mutableStateOf(1f) }
    var pan by remember { mutableStateOf(androidx.compose.ui.geometry.Offset.Zero) }
    var viewSize by remember { mutableStateOf(androidx.compose.ui.unit.IntSize.Zero) }  // the picture area, for keeping the zoomed picture inside it
    fun keepInside(p: androidx.compose.ui.geometry.Offset, z: Float): androidx.compose.ui.geometry.Offset {
        val b = stream.bitmap ?: return p
        val (x, y) = PcPan.clamp(p.x, p.y, viewSize.width.toFloat(), viewSize.height.toFloat(), b.width, b.height, z)
        return androidx.compose.ui.geometry.Offset(x, y)
    }
    var full by rememberSaveable { mutableStateOf(false) }
    var panelDp by rememberSaveable { mutableStateOf(300f) }  // width of the full-screen control column; drag the divider to change it
    var privacy by remember { mutableStateOf<Pair<Boolean, Boolean>?>(null) }  // (supported, on)
    var confirmPrivacy by remember { mutableStateOf(false) }

    fun play(vararg fields: Pair<String, Any>) {
        val map = fields.toMap()
        val route = LockControl.liveRoute(stream.secure, map["action"]?.toString().orEmpty(), map["key"]?.toString().orEmpty(),
            (map["x"] as? Number)?.toDouble(), (map["y"] as? Number)?.toDouble(), map["text"]?.toString().orEmpty())
        if (route !is LockControl.LiveRoute.Normal) {  // a UAC prompt or the lock screen: only signed taps and keys get through
            if (route is LockControl.LiveRoute.Unsupported) { note = route.text; return }
            scope.launch(kotlinx.coroutines.Dispatchers.IO) {
                val problem = PcInput.sendSecure(context, route)
                kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) { note = problem }
            }
            return
        }
        val body = JSONObject().also { o -> fields.forEach { (k, v) -> o.put(k, v) }; if (stream.video) o.put("monitor", stream.monitor) }
        scope.launch(kotlinx.coroutines.Dispatchers.IO) {
            val problem = PcInput.send(context, body)
            kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) { note = problem }
        }
    }
    // Windows is showing a permission prompt (UAC) or the lock screen: No = Esc; Yes = asks for the PIN, types it encrypted, presses Enter.
    @androidx.compose.runtime.Composable
    fun uacCard(landscape: Boolean) {
        if (!stream.secure) return
        var yes by remember { mutableStateOf(false) }
        var code by remember { mutableStateOf("") }
        var cardNote by remember { mutableStateOf<String?>(null) }
        var busy by remember { mutableStateOf(false) }
        val trusted = HelperKeyPin.pinned(context) != null
        Column(Modifier.fillMaxWidth().padding(horizontal = if (landscape) 8.dp else 16.dp, vertical = 6.dp)
            .background(JColors.Card, androidx.compose.foundation.shape.RoundedCornerShape(12.dp)).padding(12.dp)) {
            Text("Windows is asking for permission", style = JType.Section, color = JColors.Amber)
            if (!trusted) {
                Text("Typing a PIN isn't set up on this phone yet: open Lock screen control, type the fingerprint the PC's window prints and trust the key. Taps and No work without it.",
                    style = JType.BodySm, color = JColors.TextMuted, modifier = Modifier.padding(vertical = 4.dp))
                TextButton({ context.startActivity(android.content.Intent(context, LockControlActivity::class.java)) }) { Text("Open Lock screen control", color = JColors.Cyan) }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton({ yes = false; code = ""; cardNote = null; play("action" to "key", "key" to "escape") }) { Text("No", color = JColors.Amber) }
                TextButton({ yes = true; cardNote = null }, enabled = trusted) { Text("Yes", color = if (trusted) JColors.Cyan else JColors.TextFaint) }
            }
            if (yes && trusted) {
                Text("If Windows asks for an account PIN: tap the account, then tap the PIN box on the picture, then type the PIN here.",
                    style = JType.BodySm, color = JColors.TextMuted, modifier = Modifier.padding(bottom = 4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    androidx.compose.foundation.text.BasicTextField(
                        code, { code = it }, Modifier.weight(1f).background(JColors.Ground, androidx.compose.foundation.shape.RoundedCornerShape(8.dp)).padding(12.dp),
                        textStyle = JType.BodyMd.copy(color = JColors.Text), singleLine = true,
                        cursorBrush = androidx.compose.ui.graphics.SolidColor(JColors.Cyan),
                        visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
                        keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Password, autoCorrectEnabled = false),
                        decorationBox = { inner -> androidx.compose.foundation.layout.Box { if (code.isEmpty()) Text("PIN (sent encrypted)", style = JType.BodyMd, color = JColors.TextFaint); inner() } },
                    )
                    TextButton({
                        val entered = code
                        if (entered.isEmpty() || busy) return@TextButton
                        if (LockControl.textBytes(entered) == null) { cardNote = "A PIN takes 1 to 64 plain characters."; return@TextButton }
                        busy = true; cardNote = null; code = ""
                        scope.launch(kotlinx.coroutines.Dispatchers.IO) {
                            var problem = PcInput.sendSecure(context, LockControl.LiveRoute.Text(entered))
                            if (problem == null) {
                                kotlinx.coroutines.delay(400)
                                problem = PcInput.sendSecure(context, LockControl.LiveRoute.Key("enter"))
                            }
                            kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) {
                                busy = false
                                cardNote = problem ?: "Sent. Check the picture."
                                if (problem == null) yes = false
                            }
                        }
                    }, enabled = !busy) { Text(if (busy) "Sending\u2026" else "Approve", color = JColors.Cyan) }
                }
            }
            cardNote?.let { Text(it, style = JType.BodySm, color = JColors.Amber, modifier = Modifier.padding(top = 4.dp)) }
        }
    }
    fun refreshPrivacy() = scope.launch(kotlinx.coroutines.Dispatchers.IO) {
        val reply = try { Jarvis.call("/api/v1/connect/privacy", deviceKey = Jarvis.deviceKey(context), timeoutMs = 10_000) } catch (_: java.io.IOException) { null }
        val json = try { if (reply != null && reply.status == 200) JSONObject(reply.body) else null } catch (_: Exception) { null }
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) {
            privacy = json?.let { (it.optBoolean("supported") || it.optBoolean("on")) to it.optBoolean("on") }
        }
    }
    androidx.compose.runtime.LaunchedEffect(Unit) { refreshPrivacy() }
    fun setPrivacy(on: Boolean) = scope.launch(kotlinx.coroutines.Dispatchers.IO) {
        val reply = try {
            Jarvis.call("/api/v1/connect/privacy", "POST", JSONObject().put("on", on).put("confirmed", on).toString().toByteArray(),
                deviceKey = Jarvis.deviceKey(context), timeoutMs = 20_000)
        } catch (_: java.io.IOException) { null }
        val error = try { reply?.let { JSONObject(it.body).optString("error") } } catch (_: Exception) { null }
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) {
            note = when {
                reply == null -> "Couldn't reach your PC."
                reply.status !in 200..299 -> "Privacy Mode: " + error.orEmpty().ifBlank { "the PC said ${reply.status}." }
                on -> "Privacy Mode on: the PC's screen is dark."
                else -> "Privacy Mode off: the PC's screen is back and locked."
            }
        }
        refreshPrivacy()
        if (on) kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Main) { stream.restart() }
    }

    // Full screen: hide the phone's bars and let it turn sideways, like the old page's full-screen button.
    DisposableEffect(full) {
        val enteredFull = full  // read now: when onDispose runs, `full` is already the new value
        val activity = context as? android.app.Activity
        val bars = activity?.let { androidx.core.view.WindowCompat.getInsetsController(it.window, it.window.decorView) }
        if (enteredFull) {
            bars?.hide(androidx.core.view.WindowInsetsCompat.Type.systemBars())
            bars?.systemBarsBehavior = androidx.core.view.WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            activity?.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        }
        onDispose {
            if (enteredFull) {
                bars?.show(androidx.core.view.WindowInsetsCompat.Type.systemBars())
                if (activity != null) {
                    // Releasing the lock alone leaves a phone sideways until its sensor next changes (found 2026-12-09):
                    // go back to portrait first, then hand the orientation back to the sensor a moment later.
                    val phone = activity.resources.configuration.smallestScreenWidthDp < 600
                    if (phone) {
                        activity.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
                        android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({
                            activity.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                        }, 800)
                    } else activity.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                }
            }
        }
    }
    BackHandler { if (full) full = false else onBack() }
    val frameNumber = tick  // read here so the text and the picture update on every frame
    val pictureBox: @Composable (Modifier) -> Unit = { boxModifier ->
        Box(boxModifier.padding(horizontal = 4.dp), contentAlignment = Alignment.Center) {
            val bitmap = stream.bitmap
            if (bitmap != null && stream.ended == null) {
                androidx.compose.foundation.Canvas(Modifier.fillMaxSize()
                    // Without this the zoomed picture was drawn over the tool rows above and below it, and a tap on what looked like the PC
                    // screen hit a tool button instead.
                    .clipToBounds().onSizeChanged { viewSize = it; pan = keepInside(pan, zoom) }
                    .pointerInput(control, trackpad, drag) {
                    // Where the picture is drawn now (fit, then zoom and pan), so a touch lands on the right PC pixel.
                    fun at(o: androidx.compose.ui.geometry.Offset): Pair<Double, Double>? {
                        val b = stream.bitmap ?: return null
                        val fit = minOf(size.width.toFloat() / b.width, size.height.toFloat() / b.height)
                        val w = b.width * fit * zoom; val h = b.height * fit * zoom
                        val left = size.width / 2f + pan.x - w / 2f; val top = size.height / 2f + pan.y - h / 2f
                        val fx = (o.x - left) / w; val fy = (o.y - top) / h
                        return if (fx < 0f || fx > 1f || fy < 0f || fy > 1f) null else fx.toDouble() to fy.toDouble()
                    }
                    if (control && !trackpad) {
                        // No onDoubleTap: with it, Compose holds every tap back (about 0.3 s) to see whether a second one follows. Each tap is
                        // sent at once; two quick taps are two clicks, which Windows itself counts as a double-click.
                        detectTapGestures(
                            onTap = { o -> tapMark = o to android.os.SystemClock.elapsedRealtime(); at(o)?.let { if (drag) play("action" to "move", "x" to it.first, "y" to it.second) else play("action" to "click", "x" to it.first, "y" to it.second) } },
                            onLongPress = { o -> at(o)?.let { play("action" to "right", "x" to it.first, "y" to it.second) } },
                        )
                    }
                }.pointerInput(control, trackpad, drag) {
                    // Two fingers always zoom and pan (in every mode, around the pinch point). One finger, in every mode except Drag:
                    // zoomed in, it pans the picture (sideways and up/down); at normal size with Control on, an up/down slide scrolls the PC.
                    // Nothing is taken until the finger has moved past the touch slop, so a plain tap still clicks.
                    val slop = viewConfiguration.touchSlop
                    awaitEachGesture {
                        awaitFirstDown(requireUnconsumed = false)
                        var travelled = androidx.compose.ui.geometry.Offset.Zero
                        var moved = false
                        var lastScroll = 0L
                        do {
                            val event = awaitPointerEvent()
                            val pressed = event.changes.count { it.pressed }
                            if (pressed >= 2) {
                                moved = true
                                val z = event.calculateZoom()
                                val panChange = event.calculatePan()
                                val centroid = event.calculateCentroid(useCurrent = false)
                                val centre = androidx.compose.ui.geometry.Offset(size.width / 2f, size.height / 2f)
                                val newZoom = (zoom * z).coerceIn(1f, 5f)
                                val ratio = newZoom / zoom
                                val next = if (centroid.isSpecified) (centroid - centre) - ((centroid - centre) - pan) * ratio + panChange else pan + panChange
                                zoom = newZoom
                                pan = if (zoom == 1f) androidx.compose.ui.geometry.Offset.Zero else keepInside(next, zoom)
                                event.changes.forEach { it.consume() }
                            } else if (pressed == 1 && !drag) {
                                val delta = event.calculatePan()
                                travelled += delta
                                if (!moved && travelled.getDistance() > slop) moved = true
                                if (moved) {
                                    if (zoom > 1f) {
                                        pan = keepInside(pan + delta, zoom)
                                        event.changes.forEach { it.consume() }
                                    } else if (control) {
                                        val now = android.os.SystemClock.uptimeMillis()
                                        if (now - lastScroll > 60 && delta.y != 0f) {
                                            lastScroll = now
                                            play("action" to "scroll", "amount" to (-delta.y / 4f).toInt().coerceIn(-15, 15))
                                        }
                                        event.changes.forEach { it.consume() }
                                    }
                                }
                            }
                        } while (event.changes.any { it.pressed })
                    }
                }) {
                    frameNumber  // the bitmap is painted in place: reading this redraws on every frame
                    val fit = minOf(size.width / bitmap.width, size.height / bitmap.height)
                    val w = bitmap.width * fit * zoom; val h = bitmap.height * fit * zoom
                    val left = size.width / 2f + pan.x - w / 2f; val top = size.height / 2f + pan.y - h / 2f
                    drawIntoCanvas { it.nativeCanvas.drawBitmap(bitmap, null, android.graphics.RectF(left, top, left + w, top + h), null) }
                    tapMark?.let { (point, _) ->
                        drawCircle(androidx.compose.ui.graphics.Color(0xFF22D3EE), radius = 26.dp.toPx(), center = point, style = androidx.compose.ui.graphics.drawscope.Stroke(width = 3.dp.toPx()))
                    }
                }
            } else if (stream.ended != null) {
                Text(stream.ended!!, style = JType.BodyMd, color = JColors.TextMuted, modifier = Modifier.padding(24.dp))
            }
        }
    }
    val topBar: @Composable (Boolean) -> Unit = { wrap ->
        ToolRow(wrap, Modifier.padding(horizontal = 8.dp)) {
            TextButton({ control = !control }) { Text(if (control) "Control: on" else "Control: off", color = if (control) JColors.Cyan else JColors.TextMuted) }
            if (control) TextButton({ trackpad = !trackpad }) { Text(if (trackpad) "Mode: Trackpad" else "Mode: Touch", color = JColors.Text) }
            TextButton({ showKeys = !showKeys }) { Text("Keyboard", color = if (showKeys) JColors.Cyan else JColors.Text) }
            TextButton({ zoom = (zoom * 1.5f).coerceAtMost(5f); pan = keepInside(pan, zoom) }) { Text("+", color = JColors.Text) }
            TextButton({ zoom = (zoom / 1.5f).coerceAtLeast(1f); pan = if (zoom == 1f) androidx.compose.ui.geometry.Offset.Zero else keepInside(pan, zoom) }) { Text("\u2212", color = JColors.Text) }
            TextButton({ zoom = 1f; pan = androidx.compose.ui.geometry.Offset.Zero }) { Text("Fit", color = JColors.Text) }
            TextButton({ full = !full }) { Text(if (full) "Exit full screen" else "Full screen", color = JColors.Text) }
            privacy?.let { (supported, on) ->
                if (supported || on) TextButton({ if (on) setPrivacy(false) else confirmPrivacy = true }) {
                    Text(if (on) "Privacy: ON" else "Privacy: off", color = if (on) JColors.Cyan else JColors.Text)
                }
            }
        }
    }
    val bottomBar: @Composable (Boolean) -> Unit = { wrap ->
        if (control && trackpad) {
            var lastMove by remember { mutableStateOf(0L) }
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Box(Modifier.weight(1f).height(110.dp).background(JColors.Card, androidx.compose.foundation.shape.RoundedCornerShape(12.dp))
                    .pointerInput(Unit) {
                        // Slide to move the pointer (as a fraction of the whole desktop), tap to click.
                        detectTapGestures(onTap = { play("action" to "click") }, onDoubleTap = { play("action" to "double") })
                    }.pointerInput(Unit) {
                        detectDragGestures { change, delta ->
                            change.consume()
                            val now = android.os.SystemClock.uptimeMillis()
                            if (now - lastMove > 40) {
                                lastMove = now
                                play("action" to "move_by", "dx" to (delta.x / size.width * 0.25), "dy" to (delta.y / size.height * 0.25))
                            }
                        }
                    }, contentAlignment = Alignment.Center) {
                    Text("Slide to move \u00b7 tap to click", style = JType.BodySm, color = JColors.TextFaint)
                }
                Box(Modifier.width(56.dp).height(110.dp).background(JColors.Card, androidx.compose.foundation.shape.RoundedCornerShape(12.dp))
                    .pointerInput(Unit) {
                        detectVerticalDragGestures { change, dy ->
                            change.consume()
                            val now = android.os.SystemClock.uptimeMillis()
                            if (now - lastMove > 60) { lastMove = now; play("action" to "scroll", "amount" to (-dy / 6f).toInt().coerceIn(-15, 15)) }
                        }
                    }, contentAlignment = Alignment.Center) {
                    Text("Scroll", style = JType.BodySm, color = JColors.TextFaint)
                }
            }
        }
        if (control) ToolRow(wrap, Modifier.padding(horizontal = 8.dp)) {
            if (trackpad) {
                TextButton({ play("action" to "click") }) { Text("Left click", color = JColors.Text) }
                TextButton({ play("action" to "right") }) { Text("Right click", color = JColors.Text) }
            }
            TextButton({ drag = !drag; play("action" to if (drag) "down" else "up") }) {
                Text(if (drag) "Drag: on" else "Drag: off", color = if (drag) JColors.Cyan else JColors.Text)
            }
            TextButton({ play("action" to "scroll", "amount" to 5) }) { Text("Scroll \u2191", color = JColors.Text) }
            TextButton({ play("action" to "scroll", "amount" to -5) }) { Text("Scroll \u2193", color = JColors.Text) }
            if (!trackpad) Text("Tap click \u00b7 double-tap \u00b7 hold = right click", style = JType.BodySm, color = JColors.TextFaint,
                modifier = Modifier.padding(horizontal = 8.dp, vertical = 12.dp))
        }
        if (showKeys) Column(Modifier.fillMaxWidth().padding(horizontal = 8.dp)) {
            // ONE field to type on the PC. On a normal desktop it types the text as before; while Windows shows a protected screen (a UAC
            // prompt, the lock screen) it is masked and goes ONLY through the encrypted route to the trusted key, never as plain text.
            Row(verticalAlignment = Alignment.CenterVertically) {
              androidx.compose.runtime.key(stream.secure) {  // a new field when the PC starts or stops showing a protected screen, so the keyboard settings really change
                androidx.compose.foundation.text.BasicTextField(
                    typed, { typed = it }, Modifier.weight(1f).background(JColors.Card, androidx.compose.foundation.shape.RoundedCornerShape(8.dp)).padding(12.dp),
                    textStyle = JType.BodyMd.copy(color = JColors.Text), singleLine = true,
                    cursorBrush = androidx.compose.ui.graphics.SolidColor(JColors.Cyan),
                    visualTransformation = if (stream.secure) androidx.compose.ui.text.input.PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None,
                    keyboardOptions = if (stream.secure) androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Password, autoCorrectEnabled = false)
                        else androidx.compose.foundation.text.KeyboardOptions.Default,
                    decorationBox = { inner -> androidx.compose.foundation.layout.Box { if (typed.isEmpty()) Text(if (stream.secure) "Type (sent encrypted)" else "Type on the PC", style = JType.BodyMd, color = JColors.TextFaint); inner() } },
                )
              }
                TextButton({ if (typed.isNotEmpty()) { play("action" to (if (stream.secure) "pin" else "type"), "text" to typed); typed = "" } }) { Text("Type", color = JColors.Cyan) }
            }
            ToolRow(wrap) {
                for ((id, label) in listOf("enter" to "Enter \u23CE", "backspace" to "\u232B", "delete" to "Del", "escape" to "Esc", "tab" to "Tab",
                    "up" to "\u2191", "down" to "\u2193", "left" to "\u2190", "right" to "\u2192", "home" to "Home", "end" to "End",
                    "pageup" to "PgUp", "pagedown" to "PgDn", "win" to "Win", "alt_tab" to "Alt+Tab", "copy" to "Copy", "paste" to "Paste",
                    "undo" to "Undo", "select_all" to "Select all", "show_desktop" to "Desktop")) {
                    TextButton({ play("action" to "key", "key" to id) }) { Text(label, color = JColors.Text) }
                }
                TextButton({ ctrlRow = !ctrlRow }) { Text("Ctrl +\u2026", color = if (ctrlRow) JColors.Cyan else JColors.Text) }
            }
            if (ctrlRow) ToolRow(wrap) {
                for (c in "abcdefghijklmnopqrstuvwxyz0123456789") {
                    TextButton({ play("action" to "key", "key" to "ctrl_$c"); ctrlRow = false }) { Text("Ctrl+${c.uppercaseChar()}", color = JColors.Text) }
                }
            }
        }
        ToolRow(wrap, Modifier.padding(8.dp)) {
            val choices = if (videoOn) listOf("" to "Auto", "saver" to "Saver", "low" to "Low", "balanced" to "Balanced", "high" to "Sharp", "smooth" to "Smooth 720p60")
                else listOf("" to "Auto", "low" to "Data saver", "high" to "Sharp")
            for ((id, label) in choices) {
                TextButton({ quality = id }) { Text(label, color = if (quality == id) JColors.Cyan else JColors.TextMuted) }
            }
            TextButton({ quality = ""; monitorIndex = 0; videoOn = !videoOn }) { Text(if (videoOn) "Video: on" else "Video: off", color = if (videoOn) JColors.Cyan else JColors.TextMuted) }
            TextButton({
                val shot = stream.bitmap
                note = if (shot == null) "Nothing to save yet." else PcSnapshot.save(context, shot)
            }) { Text("Snapshot", color = JColors.Text) }
            if (stream.ended != null) TextButton({ stream.restart() }) { Text("Watch again", color = JColors.Cyan) }
        }
        if (videoOn && stream.monitors.size > 1) ToolRow(wrap, Modifier.padding(horizontal = 8.dp)) {
            stream.monitors.forEachIndexed { i, label ->
                TextButton({ monitorIndex = i }) { Text(label, color = if (stream.monitor == i) JColors.Cyan else JColors.TextMuted) }
            }
        }
    }
    // Full screen (landscape): the PC picture on the left, every control in a column on the right.
    if (full) Row(modifier.fillMaxSize().background(JColors.Ground).windowInsetsPadding(WindowInsets.displayCutout)) {
        pictureBox(Modifier.weight(1f).fillMaxHeight())
        // The divider: drag it left for a wider control column, right for a narrower one (double-tap resets it).
        val density = androidx.compose.ui.platform.LocalDensity.current.density
        val maxPanel = (androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp * 0.65f).coerceAtLeast(200f)
        Box(
            Modifier.width(14.dp).fillMaxHeight()
                .draggable(orientation = androidx.compose.foundation.gestures.Orientation.Horizontal,
                    state = androidx.compose.foundation.gestures.rememberDraggableState { delta ->
                        panelDp = (panelDp - delta / density).coerceIn(160f, maxPanel)
                    })
                .pointerInput(Unit) { detectTapGestures(onDoubleTap = { panelDp = 300f }) },
            contentAlignment = Alignment.Center,
        ) {
            Box(Modifier.width(4.dp).height(48.dp).background(JColors.Line, androidx.compose.foundation.shape.RoundedCornerShape(2.dp)))
        }
        Column(Modifier.width(panelDp.coerceAtMost(maxPanel).dp).fillMaxHeight().verticalScroll(rememberScrollState()).padding(vertical = 8.dp)) {
            Text(stream.ended ?: note ?: stream.info, style = JType.BodySm, color = JColors.TextMuted, modifier = Modifier.padding(horizontal = 16.dp))
            netText?.let { Text(it, style = JType.BodySm, color = JColors.TextMuted, modifier = Modifier.padding(horizontal = 16.dp)) }
            uacCard(true)
            topBar(true)
            bottomBar(true)
        }
    } else Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = onBack)
        Column(Modifier.padding(horizontal = 16.dp, vertical = 2.dp)) {
            Text("PC live screen", style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.semantics { heading() })
            Text(stream.ended ?: note ?: stream.info, style = JType.BodySm, color = JColors.TextMuted)
            netText?.let { Text(it, style = JType.BodySm, color = JColors.TextMuted) }
        }
        uacCard(false)
        topBar(false)
        pictureBox(Modifier.weight(1f).fillMaxWidth())
        bottomBar(false)
    }
    if (confirmPrivacy) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirmPrivacy = false },
        title = { Text("Turn on Privacy Mode?") },
        text = { Text("The PC's own screen goes dark while you control it from here. When you turn it off (or stop watching for 30 seconds), the screen comes back and the PC locks.") },
        confirmButton = { TextButton({ confirmPrivacy = false; setPrivacy(true) }) { Text("Turn on") } },
        dismissButton = { TextButton({ confirmPrivacy = false }) { Text("Cancel") } },
        containerColor = JColors.Card, titleContentColor = JColors.Text, textContentColor = JColors.TextMuted,
    )
}

/** Phone gestures played on the PC (POST /screen/input; the PC checks the grant, the lock and pause again). */
internal object PcInput {
    /** Returns null when it worked, else one sentence for the owner. Call off the main thread. */
    fun send(context: Context, body: JSONObject): String? {
        val key = Jarvis.deviceKey(context) ?: return "This phone isn't paired with a PC."
        val began = android.os.SystemClock.elapsedRealtime()
        val reply = try {
            Jarvis.call("/screen/input", "POST", body.toString().toByteArray(Charsets.UTF_8), deviceKey = key, timeoutMs = 15_000)
        } catch (_: java.io.IOException) { return "Couldn't reach your PC." }
        // Round trip of one gesture (action name and milliseconds only), so a slow tap can be told apart from a slow stream.
        android.util.Log.i("PcInput", "${body.optString("action")} ${android.os.SystemClock.elapsedRealtime() - began} ms (PC ${reply.handledMs ?: -1} ms) status=${reply.status}")
        if (reply.status in 200..299) return null
        val error = try { JSONObject(reply.body).optString("error") } catch (_: Exception) { "" }
        return when {
            reply.status == 403 && error.isBlank() -> "This phone isn't allowed to control the PC. Allow it in the desktop app: Devices."
            reply.status == 423 -> "The PC is locked."
            else -> error.ifBlank { "The PC said ${reply.status}." }.take(160)
        }
    }

    /** One signed tap or key for the PC's protected screen (POST /api/v1/screen/secure/input); null when it worked, else a sentence. */
    fun sendSecure(context: Context, route: LockControl.LiveRoute): String? {
        val key = Jarvis.deviceKey(context) ?: return "This phone isn't paired with a PC."
        val body = try {
            val fingerprint = DeviceIdentity.myFingerprint()
            val signer = LockControl.Signer(fingerprint, DeviceIdentity::signBytes)  // signed now: the PC accepts a signature for 10 seconds
            when (route) {
                is LockControl.LiveRoute.Click -> signer.click(route.x, route.y)
                is LockControl.LiveRoute.Key -> signer.key(route.name)
                is LockControl.LiveRoute.Text -> {
                    // Encrypted to the PC's lock screen key that THIS phone pinned after the owner compared its fingerprint (Lock screen
                    // control). Never to whatever key the PC offers now, and the text is not logged or kept.
                    val pinned = HelperKeyPin.pinned(context)?.let { HelperKey.parse(it) }
                        ?: run { android.util.Log.i("PcInput", "secure text blocked: typing key not trusted"); return LockControl.Problem.TextNotTrusted.text }
                    signer.etext(route.text, pinned) ?: run { android.util.Log.i("PcInput", "secure text blocked: cannot be encrypted"); return "That can't be typed here." }
                }
                else -> return null
            }
        } catch (_: Exception) { return "This phone's security key isn't available." }
        val reply = try {
            Jarvis.call("/api/v1/screen/secure/input", "POST", body.toByteArray(Charsets.UTF_8), deviceKey = key, timeoutMs = 30_000)
        } catch (_: java.io.IOException) { return LockControl.Problem.Unreachable.text }
        // Kind and status only: never what was typed.
        android.util.Log.i("PcInput", "secure ${route::class.java.simpleName.lowercase()} status=${reply.status}")
        return when (val outcome = LockControl.classify(reply.status, reply.body)) {
            is LockControl.Outcome.Done -> null
            is LockControl.Outcome.Failed -> outcome.problem.text
            is LockControl.Outcome.Refused -> outcome.message
        }
    }

    /** A touch on the drawn picture to 0..1 across the whole frame, or null on the letterbox bars. */
    fun map(x: Float, y: Float, viewW: Float, viewH: Float, frameW: Int, frameH: Int): Pair<Double, Double>? {
        if (viewW <= 0f || viewH <= 0f || frameW <= 0 || frameH <= 0) return null
        val scale = minOf(viewW / frameW, viewH / frameH)
        val w = frameW * scale; val h = frameH * scale
        val fx = (x - (viewW - w) / 2f) / w
        val fy = (y - (viewH - h) / 2f) / h
        return if (fx < 0f || fx > 1f || fy < 0f || fy > 1f) null else fx.toDouble() to fy.toDouble()
    }
}


/** Keeps a zoomed picture covering the view: it can be panned to its edges and no further. */
internal object PcPan {
    fun clamp(panX: Float, panY: Float, viewW: Float, viewH: Float, frameW: Int, frameH: Int, zoom: Float): Pair<Float, Float> {
        if (viewW <= 0f || viewH <= 0f || frameW <= 0 || frameH <= 0 || zoom <= 1f) return 0f to 0f
        val fit = minOf(viewW / frameW, viewH / frameH)
        val maxX = maxOf(0f, (frameW * fit * zoom - viewW) / 2f)
        val maxY = maxOf(0f, (frameH * fit * zoom - viewH) / 2f)
        return panX.coerceIn(-maxX, maxX) to panY.coerceIn(-maxY, maxY)
    }
}

/** A row of tool buttons: one scrolling line on the phone's portrait screen, wrapping lines in the full-screen side panel. */
@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun ToolRow(wrap: Boolean, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    if (wrap) androidx.compose.foundation.layout.FlowRow(modifier.fillMaxWidth()) { content() }
    else Row(modifier.fillMaxWidth().horizontalScroll(androidx.compose.foundation.rememberScrollState()), verticalAlignment = Alignment.CenterVertically) { content() }
}

/** Saves the picture on screen to this phone's Pictures/IRIS folder (the old page's "Screen snapshot"). Returns a message for the note. */
internal object PcSnapshot {
    fun save(context: Context, bitmap: Bitmap): String {
        return try {
            val name = "PC-" + java.text.SimpleDateFormat("yyyyMMdd-HHmmss", java.util.Locale.US).format(java.util.Date()) + ".jpg"
            val values = android.content.ContentValues().apply {
                put(android.provider.MediaStore.Images.Media.DISPLAY_NAME, name)
                put(android.provider.MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
                if (android.os.Build.VERSION.SDK_INT >= 29) put(android.provider.MediaStore.Images.Media.RELATIVE_PATH, "Pictures/IRIS")
            }
            val uri = context.contentResolver.insert(android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                ?: return "Couldn't save the snapshot."
            context.contentResolver.openOutputStream(uri)?.use { bitmap.compress(Bitmap.CompressFormat.JPEG, 92, it) } ?: return "Couldn't save the snapshot."
            "Snapshot saved to Pictures/IRIS."
        } catch (e: Exception) { "Couldn't save the snapshot." }
    }
}


/** The PC's lock screen typing key this phone trusts (its 130-hex-digit point), set by the owner in Lock screen control. */
internal object HelperKeyPin {
    private fun prefs(context: Context) = context.getSharedPreferences("lock_control", Context.MODE_PRIVATE)
    fun pinned(context: Context): String? = try { prefs(context).getString("helper_key", null) } catch (_: Exception) { null }
    fun pin(context: Context, pointHex: String) { try { prefs(context).edit().putString("helper_key", pointHex.trim().lowercase()).apply() } catch (_: Exception) {} }
}
