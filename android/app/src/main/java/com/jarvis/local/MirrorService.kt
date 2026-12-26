package com.jarvis.local

import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import androidx.core.app.ServiceCompat
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * Mirrors this phone's screen to Jarvis Desktop (Jarvis Connect C8), in the listener process (with the phone-control
 * accessibility service). Started by the app's window after Android's screen-capture consent, which is asked for
 * every session and passed here in the start intent; the projection is created only after this service is in the
 * foreground. Android stops it when the screen locks or from the status-bar chip (onStop).
 *
 * Hardware H.264 (MediaCodec) at most LONGEST pixels on the long side; frames go over a WebSocket to the PC, which
 * only relays them to Jarvis Desktop. When the link can't keep up (OkHttp's queue grows), frames are dropped until
 * a keyframe and the bitrate is lowered. The PC can tap, swipe and press Back/Home/Recents only when the owner's
 * control switch on this phone is on (default off), the PC grant allows it, the phone isn't locked and the whole
 * screen is shared (not a single app).
 */
class MirrorService : Service() {
    companion object {
        const val START = "com.jarvis.local.MIRROR_START"
        const val STOP = "com.jarvis.local.MIRROR_STOP"
        const val EXTRA_RESULT = "result"
        const val EXTRA_DATA = "data"
        private const val CONTROL_FLAG = "mirror-control"
        private const val LONGEST = 1280
        private const val NOTIFICATION_ID = 7401
        private const val QUEUE_LIMIT = 2L * 1024 * 1024
        /** Frames sent that the PC hasn't acknowledged yet, at most (~0.7 s at 30 fps). Without this, over a slow
         *  link the network's buffers filled, the keep-alive ping waited behind them and the socket died (2026-11-28). */
        private const val IN_FLIGHT = 20
        @Volatile var running = false

        fun controlAllowed(context: Context) = File(context.filesDir, CONTROL_FLAG).exists()

        fun setControlAllowed(context: Context, on: Boolean) {
            val flag = File(context.filesDir, CONTROL_FLAG)
            if (on) flag.writeText("1") else flag.delete()
        }
    }

    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var codec: MediaCodec? = null
    private var socket: WebSocket? = null
    private var thread: HandlerThread? = null
    @Volatile private var stopping = false
    @Volatile private var dropUntilKey = false
    @Volatile private var bitrate = 2_500_000
    @Volatile private var sentFrames = 0
    @Volatile private var ackedFrames = -1   // -1: the PC hasn't sent an ack yet (an older PC never does)
    @Volatile private var wholeScreen = true
    private var config = ByteArray(0)
    private var size = 0 to 0
    private var screen = 0 to 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) { stop(); return START_NOT_STICKY }
        val result = intent?.getIntExtra(EXTRA_RESULT, 0) ?: 0
        @Suppress("DEPRECATION")
        val data: Intent? = if (Build.VERSION.SDK_INT >= 33) intent?.getParcelableExtra(EXTRA_DATA, Intent::class.java)
            else intent?.getParcelableExtra(EXTRA_DATA)
        if (data == null || running) return START_NOT_STICKY
        // In the foreground (type mediaProjection) before the projection is created: Android 14+ requires it.
        ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(),
            if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION else 0)
        running = true
        Jarvis.appContext = applicationContext
        try {
            begin(result, data)
        } catch (error: Exception) {
            android.util.Log.w("Iris", "mirroring failed to start", error)
            stop()
        }
        return START_NOT_STICKY
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("mirror", "Phone screen on the PC", NotificationManager.IMPORTANCE_LOW))
        val stop = android.app.PendingIntent.getService(this, 1, Intent(this, MirrorService::class.java).setAction(STOP),
            android.app.PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, "mirror").setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("Showing this phone's screen on your PC")
            .setContentText("Tap Stop to end it.").setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build()).build()
    }

    private fun begin(result: Int, data: Intent) {
        val metrics = resources.displayMetrics
        screen = metrics.widthPixels to metrics.heightPixels
        size = MirrorCodec.scaledSize(screen.first, screen.second, LONGEST)
        val handlerThread = HandlerThread("jarvis-mirror").apply { start() }
        thread = handlerThread
        val handler = Handler(handlerThread.looper)
        val manager = getSystemService(MediaProjectionManager::class.java)
        val mp = manager.getMediaProjection(result, data) ?: throw IllegalStateException("no projection")
        projection = mp
        mp.registerCallback(object : MediaProjection.Callback() {  // before createVirtualDisplay (Android 14+)
            override fun onStop() { stop() }  // the screen locked, the status-bar chip, another projection
            override fun onCapturedContentResize(width: Int, height: Int) {
                wholeScreen = width == screen.first && height == screen.second  // one app shared: no control
            }
        }, handler)
        openSocket()
        val encoder = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, size.first, size.second).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            setInteger(MediaFormat.KEY_BIT_RATE, bitrate)
            setInteger(MediaFormat.KEY_FRAME_RATE, 30)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 10)
            setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 500_000)  // a still screen still sends a frame
        }
        encoder.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        val surface = encoder.createInputSurface()
        encoder.start()
        codec = encoder
        display = mp.createVirtualDisplay("${Branding.ASSISTANT} mirror", size.first, size.second, metrics.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, surface, null, handler)
        Thread({ drain(encoder) }, "jarvis-mirror-encoder").start()
        Thread({ watchSwitch() }, "jarvis-mirror-switch").apply { isDaemon = true; start() }
    }

    private fun openSocket() {
        val key = Jarvis.deviceKey(this) ?: throw IllegalStateException("not paired")
        val url = Jarvis.base.replaceFirst("https://", "wss://") + "/app/mirror"
        Jarvis.requireSystemTrust(Jarvis.base)
        val client = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS).build()
        val request = Request.Builder().url(url).header("X-Jarvis-Device", key)
        Jarvis.vpnSignature(url, "GET", "/app/mirror").forEach { (name, value) -> request.header(name, value) }  // VPN only
        val ws = client.newWebSocket(request.build(),
            object : WebSocketListener() {

                override fun onMessage(webSocket: WebSocket, text: String) = command(JSONObject(text))
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    android.util.Log.w("Iris", "mirror socket closed by the PC: $code $reason")
                    stop()
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    android.util.Log.w("Iris", "mirror socket failed: http=${response?.code} ${response?.message}", t)
                    stop()
                }
            })
        // The hello goes first, queued before any frame (OkHttp sends in order): sent from onOpen, a frame from the
        // encoder could get there first and the PC would take it for the hello (found on the phone, 2026-11-28).
        ws.send(JSONObject().put("control", controlAllowed(this)).toString())
        socket = ws
    }

    private fun requestKey() {
        try { codec?.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) }) } catch (_: Exception) { }
    }

    private fun command(message: JSONObject) {
        when (val type = message.optString("type")) {
            "key" -> requestKey()
            "ack" -> ackedFrames = message.optInt("frames")
            "stop" -> stop()
            "tap", "swipe", "back", "home", "recents" -> control(type, message)
        }
    }

    /** Input from the PC: only with the owner's switch on, the phone unlocked and the whole screen shared. */
    private fun control(type: String, message: JSONObject) {
        val locked = getSystemService(KeyguardManager::class.java).isKeyguardLocked
        val phone = PhoneControl.instance
        if (!controlAllowed(this) || locked || !wholeScreen || phone == null) return
        val (w, h) = screen
        when (type) {
            "tap" -> phone.tapAt(message.optDouble("x").toFloat() * w, message.optDouble("y").toFloat() * h)
            "swipe" -> phone.swipe(message.optDouble("x1").toFloat() * w, message.optDouble("y1").toFloat() * h,
                message.optDouble("x2").toFloat() * w, message.optDouble("y2").toFloat() * h, message.optLong("ms", 300))
            else -> phone.press(type)
        }
    }

    /** Tell the PC when the owner turns control on or off on the phone. */
    private fun watchSwitch() {
        var last = controlAllowed(this)
        while (running) {
            Thread.sleep(2000)
            val now = controlAllowed(this)
            if (now != last) {
                last = now
                socket?.send(JSONObject().put("control", now).toString())
            }
        }
    }

    private fun drain(encoder: MediaCodec) {
        val info = MediaCodec.BufferInfo()
        while (running) {
            val index = try { encoder.dequeueOutputBuffer(info, 100_000) } catch (_: Exception) { break }
            if (index < 0) continue
            val buffer = encoder.getOutputBuffer(index)
            val bytes = ByteArray(info.size)
            buffer?.position(info.offset)
            buffer?.get(bytes)
            encoder.releaseOutputBuffer(index, false)
            if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0) { config = bytes; continue }
            val key = info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME != 0
            val ws = socket ?: continue
            val behind = ackedFrames >= 0 && sentFrames - ackedFrames > IN_FLIGHT
            if (ws.queueSize() > QUEUE_LIMIT || behind) {  // the link can't keep up: skip to the next keyframe, lower the bitrate
                if (!dropUntilKey) {
                    dropUntilKey = true
                    bitrate = maxOf(500_000, bitrate * 2 / 3)
                    try { encoder.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, bitrate) }) } catch (_: Exception) { }
                    requestKey()
                }
                continue
            }
            if (dropUntilKey && !key) continue
            dropUntilKey = false
            val header = JSONObject().put("key", key).put("w", size.first).put("h", size.second)
            val payload = if (key) config + bytes else bytes
            if (key) header.put("codec", MirrorCodec.codecString(config))
            if (ws.send(MirrorCodec.pack(header, payload).toByteString())) sentFrames++
        }
    }

    private fun stop() {
        if (!stopping) android.util.Log.i("Iris", "mirroring stops", Throwable("who stopped it"))
        if (stopping) return
        stopping = true
        running = false
        try { socket?.close(1000, "stopped") } catch (_: Exception) { }
        try { display?.release() } catch (_: Exception) { }
        try { codec?.stop(); codec?.release() } catch (_: Exception) { }
        try { projection?.stop() } catch (_: Exception) { }
        thread?.quitSafely()
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        stop()
        super.onDestroy()
    }
}
