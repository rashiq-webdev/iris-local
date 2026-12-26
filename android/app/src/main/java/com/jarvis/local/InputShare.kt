package com.jarvis.local

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject

internal data class InputDisplay(val width: Int, val height: Int, val densityDpi: Int, val rotation: Int) {
    init {
        require(width > 0 && height > 0)
    }

    fun readyBody(session: String): Map<String, Any> =
        mapOf("session" to session, "version" to 1, "width" to width, "height" to height)
}

internal data class InputFrame(val seq: Long, val kind: Int, val a: Int, val b: Int) {
    companion object {
        private val encoding = Regex("[0-9a-fA-F]{18}")
        fun decode(hex: String?): InputFrame? {
            if (hex == null || hex.length != 18 || !encoding.matches(hex)) return null
            val seq = hex.substring(0, 8).toLong(16)
            val kind = hex.substring(8, 10).toInt(16)
            val a = hex.substring(10, 14).toInt(16)
            val b = hex.substring(14, 18).toInt(16)
            val valid = when (kind) {
                1 -> true
                2 -> (a in 4..115 || a in 224..231) && b in 0..1
                3 -> a in 1..3 && b in 0..1
                4 -> a in 1..15 && b in 0..1
                5 -> a == 0 && b == 0
                else -> false
            }
            return if (seq != 0L && valid) InputFrame(seq, kind, a, b) else null
        }
    }
}

/** A minute without input ends sharing (matches jarvis_core/connect_input.py IDLE_MS); a quiet socket ends it after
 *  SOCKET_TIMEOUT_MS regardless. */
internal const val IDLE_MS = 60_000L

/** One ordered stream. A closed receiver can never accept another frame. */
internal class InputReceiver(
    private val width: Int,
    private val height: Int,
    private val releaseAll: () -> Unit
) {
    var closed = false
        private set
    private var sequence = 0L
    private var last = -1L
    private var credit = 32_000L

    fun close() {
        if (closed) return
        closed = true
        releaseAll()
    }

    fun poll(now: Long) {
        if (last >= 0 && (now < last || now - last >= IDLE_MS)) close()
    }

    fun accept(hex: String?, now: Long): InputFrame? {
        poll(now)
        if (closed) return null
        val f = InputFrame.decode(hex)
        val expected = if (f?.kind == 1) maxOf(1L, sequence) else sequence + 1
        if (f == null || f.seq != expected || f.kind == 5) {
            close()
            return null
        }
        if (last >= 0) credit = minOf(32_000L, credit + (now - last).coerceAtMost(267) * 120)
        if (f.seq == 0xffffffffL || credit < 1_000 ||
            (sequence == 0L && f.kind != 1) ||
            (f.kind == 1 && (f.a >= width || f.b >= height))) {
            close()
            return null
        }
        credit -= 1_000
        sequence = f.seq
        last = now
        return f
    }
}

/** The main thread owns socket identity, applied packet count, cursor and Stop action. */
internal class InputShare(private val context: Context, private val running: () -> Boolean) {
    companion object {
        const val STOP = "com.jarvis.local.STOP_INPUT_SHARE"
        private const val CHANNEL = "input_share"
        private const val TAG = "jarvis-shared-input"
        private const val MAX_AGE_MS = 1_000L
        private const val SOCKET_TIMEOUT_MS = 1_500L
        private val client = OkHttpClient.Builder().followRedirects(false)
            .followSslRedirects(false).retryOnConnectionFailure(false).build()
    }

    private val main = Handler(Looper.getMainLooper())
    private val manager = requireNotNull(context.getSystemService(NotificationManager::class.java))
    private val lock = requireNotNull(context.getSystemService(KeyguardManager::class.java))
    private val power = requireNotNull(context.getSystemService(PowerManager::class.java))
    private var owner: PhoneControl? = null
    private var receiver: InputReceiver? = null
    private var session: String? = null
    private var lastStart: String? = null
    private var cursor: Pointer? = null

    /** Jarvis's own cursor overlay (public API only: an accessibility overlay whose content is this app's). */
    private fun ownOverlay(window: AccessibilityWindowInfo, ownPackage: String): Boolean =
        window.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY &&
            window.root?.packageName?.toString() == ownPackage
    private var addedWindowsFlag = false
    private lateinit var screen: InputDisplay
    private var readyRequest: Job? = null
    private var socket: WebSocket? = null
    private var receivedAt = 0L
    private var ackAt = 0L
    private var appliedPackets = 0L
    private var x = 0
    private var y = 0
    private var down: Press? = null
    private val keys = mutableSetOf<Int>()

    private val watch = object : Runnable {
        override fun run() {
            val active = receiver ?: return
            try {
                val now = SystemClock.elapsedRealtime()
                active.poll(now)
                if (!active.closed) {
                    val ws = socket
                    when {
                        !permitted() || !visible() -> stop()
                        ws != null && now - receivedAt >= SOCKET_TIMEOUT_MS -> stop()
                        ws != null && now - ackAt >= 200 -> acknowledge(ws, now)
                        readyRequest == null -> reportReady(requireNotNull(session), active)
                    }
                }
            } catch (_: RuntimeException) { stop() }
            if (receiver != null) main.postDelayed(this, 100)
        }
    }

    suspend fun handle(command: JSONObject, received: Long) {
        val id = (command.opt("session") as? String)?.takeIf { it.isNotBlank() } ?: return
        val op = command.optString("op")
        diag("feed op=$op session=${id.take(6)} age=${SystemClock.elapsedRealtime() - received}ms running=${running()}")
        withContext(Dispatchers.Main.immediate) {
            if (op == "start") {
                if (id == lastStart) return@withContext
                stop()
                lastStart = id
                if (running() && fresh(received)) {
                    try {
                        open(id)
                    } catch (_: RuntimeException) {
                        stop()
                    }
                }
            } else {
                stop(id)
            }
        }
    }

    /** Diagnostics for the first hardware tests (adb logcat -s JarvisInput). No input content is logged. */
    private fun diag(message: String) { android.util.Log.i("JarvisInput", message) }

    private fun fresh(received: Long) = SystemClock.elapsedRealtime() - received in 0 until MAX_AGE_MS

    private fun acknowledge(ws: WebSocket, now: Long) {
        if (ws.send("ack $appliedPackets")) ackAt = now else stop()
    }

    private fun openSocket(id: String, key: String) {
        Jarvis.requireSystemTrust(Jarvis.base)
        val base = Jarvis.base.toHttpUrl()
        require(base.isHttps)
        val url = base.newBuilder().addPathSegments("api/v1/connect/input/ws")
            .addQueryParameter("session", id).build()
        val builder = Request.Builder().url(url).header("X-Jarvis-Device", key)
        // Over the VPN every device request is signed (Jarvis.vpnSignature); nothing on Tailscale / the home network.
        Jarvis.vpnSignature(url.toString(), "GET", url.encodedPath + (url.encodedQuery?.let { "?$it" } ?: ""))
            .forEach { (name, value) -> builder.header(name, value) }
        val request = builder.build()
        receivedAt = SystemClock.elapsedRealtime()
        ackAt = receivedAt
        appliedPackets = 0
        socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                val arrived = SystemClock.elapsedRealtime()
                main.post {
                    if (socket !== webSocket) return@post
                    try {
                        packet(webSocket, text, arrived)
                    } catch (_: RuntimeException) {
                        stop()
                    }
                }
            }

            private fun lost(ws: WebSocket) {
                main.post { if (socket === ws) stop() }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) = lost(webSocket)
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = lost(webSocket)
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = lost(webSocket)
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = lost(webSocket)
        })
    }

    private fun packet(ws: WebSocket, text: String, arrived: Long) {
        val now = SystemClock.elapsedRealtime()
        if (now - receivedAt >= SOCKET_TIMEOUT_MS || !fresh(arrived) || !permitted() || !visible()) {
            stop()
            return
        }
        receivedAt = arrived
        if (text == "ping") return
        if (text.length != 18 && text.length != 36) {
            stop()
            return
        }
        for (frame in text.chunked(18)) {
            if (!fresh(arrived) || !permitted() || !visible()) {
                stop()
                return
            }
            val event = receiver?.accept(frame, SystemClock.elapsedRealtime()) ?: return
            apply(event)
            if (socket !== ws) return
        }
        appliedPackets++
        acknowledge(ws, SystemClock.elapsedRealtime())
    }

    private fun reportReady(id: String, active: InputReceiver) {
        val body = screen.readyBody(id)
        readyRequest = CoroutineScope(Dispatchers.IO).launch {
            val acceptedKey = try {
                val key = requireNotNull(Jarvis.deviceKey(context)?.takeIf { it.isNotBlank() })
                val reply = Jarvis.call("/api/v1/connect/input/ready", "POST",
                    JSONObject(body).toString().toByteArray(Charsets.UTF_8),
                    deviceKey = key, timeoutMs = 5_000)
                key.takeIf { reply.status in 200..299 && JSONObject(reply.body).opt("ok") == true }
            } catch (_: Exception) {
                null
            }
            withContext(Dispatchers.Main.immediate) {
                if (receiver === active) {
                    try {
                        if (acceptedKey != null && permitted() && visible()) openSocket(id, acceptedKey)
                        else stop()
                    } catch (_: RuntimeException) {
                        stop()
                    }
                }
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun geometry(): InputDisplay {
        val phone = requireNotNull(owner)
        val wm = requireNotNull(phone.getSystemService(WindowManager::class.java))
        val display = wm.defaultDisplay
        if (Build.VERSION.SDK_INT >= 30) {
            val bounds = wm.currentWindowMetrics.bounds
            return InputDisplay(bounds.width(), bounds.height(), phone.resources.displayMetrics.densityDpi,
                display.rotation)
        }
        val metrics = android.util.DisplayMetrics().also { display.getRealMetrics(it) }
        return InputDisplay(metrics.widthPixels, metrics.heightPixels, metrics.densityDpi, display.rotation)
    }

    private fun permitted() = running() && owner != null && PhoneControl.instance === owner &&
        MirrorService.controlAllowed(context) && power.isInteractive && !lock.isKeyguardLocked &&
        !lock.isDeviceLocked && geometry() == screen

    private fun channelOn() = manager.areNotificationsEnabled() &&
        (manager.getNotificationChannel(CHANNEL)?.importance ?: 0) >= NotificationManager.IMPORTANCE_LOW

    private fun visible() = cursor?.isShown == true && channelOn() &&
        (SystemClock.elapsedRealtime() - posted < 250 || manager.activeNotifications.any { it.tag == TAG })

    private var posted = 0L
    private var ringUntil = 0L  // the "pointer here" ring: two seconds from the pointer's first move on the phone

    private fun open(id: String) {
        val phone = PhoneControl.instance ?: run {
            diag("open refused: the phone-control accessibility service isn't running (Settings > Accessibility > ${Branding.ASSISTANT})")
            return
        }
        owner = phone
        screen = geometry()
        if (!permitted()) {
            diag("open refused: control=${MirrorService.controlAllowed(context)} interactive=${power.isInteractive} " +
                "keyguard=${lock.isKeyguardLocked} instance=${PhoneControl.instance === owner}")
            stop(); return
        }
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Keyboard and mouse sharing",
            NotificationManager.IMPORTANCE_LOW))
        if (!channelOn()) { diag("open refused: notifications off for the sharing channel"); stop(); return }
        val intent = Intent(context, JarvisService::class.java).setAction(STOP)
            .setData(android.net.Uri.fromParts("jarvis-input", id, null)).putExtra("session", id)
        val stop = PendingIntent.getService(context, 0, intent, PendingIntent.FLAG_IMMUTABLE)
        val notice = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_view)
            .setContentTitle("Your PC is controlling this phone")
            .setOngoing(true).setOnlyAlertOnce(true).setDeleteIntent(stop)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build()).build()
        val info = phone.serviceInfo
        if (info.flags and AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS == 0) {
            info.flags = info.flags or AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
            phone.serviceInfo = info
            addedWindowsFlag = true
        }
        x = screen.width / 2
        y = screen.height / 2
        val pointer = Pointer(phone)
        cursor = pointer
        val layout = WindowManager.LayoutParams(-1, -1, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT).apply {
            gravity = Gravity.TOP or Gravity.LEFT
            if (Build.VERSION.SDK_INT >= 30) layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
        }
        requireNotNull(phone.getSystemService(WindowManager::class.java)).addView(pointer, layout)
        posted = SystemClock.elapsedRealtime()
        manager.notify(TAG, 1, notice)
        session = id
        diag("opened ${screen.width}x${screen.height} pointer shown=${pointer.isShown}")
        receiver = InputReceiver(screen.width, screen.height, ::release)
        main.postDelayed(watch, 100)
    }

    fun stop(id: String? = null) {
        if (id != null && id != session) return
        val active = receiver
        if (active == null) release() else active.close()
    }

    private fun release() {
        diag("released session=${session?.take(6)}")
        readyRequest?.cancel()
        readyRequest = null
        socket?.cancel()
        socket = null
        receiver = null
        session = null
        down = null
        keys.clear()
        main.removeCallbacks(watch)
        val phone = owner
        owner = null
        cursor?.let { view ->
            runCatching { phone?.getSystemService(WindowManager::class.java)?.removeViewImmediate(view) }
        }
        cursor = null
        ringUntil = 0L
        if (addedWindowsFlag && phone != null) runCatching {
            val info = phone.serviceInfo
            info.flags = info.flags and AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS.inv()
            phone.serviceInfo = info
        }
        addedWindowsFlag = false
        manager.cancel(TAG, 1)
    }

    private inner class Pointer(phone: PhoneControl) : View(phone) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val origin = IntArray(2)
        override fun onDraw(canvas: Canvas) {
            getLocationOnScreen(origin)
            val px = (this@InputShare.x - origin[0]).toFloat()
            val py = (this@InputShare.y - origin[1]).toFloat()
            val d = resources.displayMetrics.density
            // Big enough to find at a glance (the first hardware test's 7 dp dot was missed at the screen edge).
            if (SystemClock.elapsedRealtime() < ringUntil) {
                paint.style = Paint.Style.STROKE
                paint.strokeWidth = 4 * d
                paint.color = Color.argb(200, 34, 211, 238)
                canvas.drawCircle(px, py, 40 * d, paint)  // a "pointer here" ring for the first two seconds
                postInvalidateDelayed(100)
                paint.style = Paint.Style.FILL
            }
            paint.color = Color.BLACK
            canvas.drawCircle(px, py, 14 * d, paint)
            paint.color = Color.WHITE
            canvas.drawCircle(px, py, 10 * d, paint)
            paint.color = Color.rgb(34, 211, 238)
            canvas.drawCircle(px, py, 5 * d, paint)
        }
    }

    private fun sensitive(node: AccessibilityNodeInfo) = node.isPassword ||
        (Build.VERSION.SDK_INT >= 34 && node.isAccessibilityDataSensitive)

    /** Coordinate gestures can cross window boundaries. Check their entire enclosing rectangle. */
    private fun target(phone: PhoneControl, area: Rect?): AccessibilityNodeInfo? {
        val root = phone.rootInActiveWindow ?: return null
        val window = root.window ?: return null
        if (!window.isActive || window.type != AccessibilityWindowInfo.TYPE_APPLICATION || sensitive(root)) return null
        val pkg = root.packageName?.toString() ?: return null
        if (pkg == "android" || pkg == "com.android.systemui" || pkg == "com.android.settings" ||
            pkg.endsWith(".permissioncontroller") || pkg.endsWith(".packageinstaller")) return null
        val focus = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        if (focus != null && sensitive(focus)) return null
        if (area != null) {
            val bounds = Rect()
            window.getBoundsInScreen(bounds)
            if (!bounds.contains(area)) return null
            for (over in phone.windows) {
                if (over.layer <= window.layer || ownOverlay(over, phone.packageName)) continue
                over.getBoundsInScreen(bounds)
                if (Rect.intersects(bounds, area)) return null
            }
            var visited = 0
            fun touchesSensitive(node: AccessibilityNodeInfo, depth: Int): Boolean {
                if (++visited > 384 || depth > 32) return true
                node.getBoundsInScreen(bounds)
                if (!node.isVisibleToUser || !Rect.intersects(bounds, area)) return false
                if (sensitive(node)) return true
                for (i in 0 until node.childCount) {
                    val child = node.getChild(i) ?: continue
                    if (touchesSensitive(child, depth + 1)) return true
                }
                return false
            }
            if (touchesSensitive(root, 0)) return null
        }
        return root
    }

    private data class Press(val x: Int, val y: Int, val window: Int)

    private fun apply(f: InputFrame) {
        val phone = owner ?: return
        when (f.kind) {
            1 -> {
                if (ringUntil == 0L) ringUntil = SystemClock.elapsedRealtime() + 2_000
                x = f.a
                y = f.b
                cursor?.invalidate()
            }
            2 -> if (f.b == 0) keys.remove(f.a) else if (keys.add(f.a)) edit(phone, f.a)
            3 -> if (f.a == 1) {
                val press = down
                down = null
                if (f.b == 1) {
                    val root = target(phone, Rect(x, y, x + 1, y + 1)) ?: return
                    down = Press(x, y, root.windowId)
                } else if (press != null) {
                    val area = Rect(minOf(press.x, x), minOf(press.y, y),
                        maxOf(press.x, x) + 1, maxOf(press.y, y) + 1)
                    if (target(phone, area)?.windowId == press.window && permitted()) {
                        // A stationary stroke is a tap. PhoneControl.tapAt waits for a main-thread callback.
                        if (!phone.swipe(press.x.toFloat(), press.y.toFloat(), x.toFloat(), y.toFloat(), 50)) stop()
                    }
                }
            }
            4 -> repeat(f.a) {
                if (!permitted() || target(phone, Rect(x, y, x + 1, y + 1)) == null) return
                if (!phone.scroll(0, down = f.b == 0).startsWith("scrolled")) return
            }
        }
    }

    private fun edit(phone: PhoneControl, usage: Int) {
        // Never log which key: only why a key was skipped (2026-12-01: typing did nothing and left no trace).
        if (keys.any { it in 224..231 && it != 225 && it != 229 }) return diag("key skipped: ctrl/alt/win held")
        val field = target(phone, null)?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: return diag("key skipped: no focused text field (tap a field on the phone first)")
        if (!field.isEditable) return diag("key skipped: the focused item isn't editable")
        if (sensitive(field)) return diag("key skipped: sensitive field")
        if (usage == 40 || usage == 88) {  // Enter / keypad Enter: the field's own action (send, search, next line)
            val done = android.os.Build.VERSION.SDK_INT >= 30 && permitted() &&
                field.performAction(android.R.id.accessibilityActionImeEnter)
            if (!done) diag("key skipped: Enter isn't available in this field")
            return
        }
        val value = if (field.isShowingHintText) "" else field.text?.toString().orEmpty()
        var start = field.textSelectionStart
        var end = field.textSelectionEnd
        // Many apps and web pages don't report the cursor (-1): type at the end of what's there.
        if (start !in 0..value.length || end !in 0..value.length) {
            start = value.length
            end = value.length
        }
        var lo = minOf(start, end)
        var hi = maxOf(start, end)
        val shift = 225 in keys || 229 in keys
        val insert = typed(usage, shift) ?: when (usage) {
            42, 76 -> {
                if (lo == hi && usage == 42 && lo > 0) lo = value.offsetByCodePoints(lo, -1)
                if (lo == hi && usage == 76 && hi < value.length) hi = value.offsetByCodePoints(hi, 1)
                ""
            }
            else -> return diag("key skipped: a key with no text")
        }
        val args = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value.replaceRange(lo, hi, insert))
        }
        if (!permitted()) return
        if (!field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) return diag("key skipped: the field refused the text")
        run {
            val caret = lo + insert.length
            field.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, Bundle().apply {
                putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, caret)
                putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, caret)
            })
        }
    }
}

/** The text a key types on a US keyboard layout (HID usage ids), or null for keys that don't type text. */
internal fun typed(usage: Int, shift: Boolean): String? = when (usage) {
    in 4..29 -> ((if (shift) 'A' else 'a') + (usage - 4)).toString()
    in 30..39 -> (if (shift) "!@#$%^&*()" else "1234567890")[usage - 30].toString()
    43 -> "\t"
    44 -> " "
    in 45..56 -> {
        val plain = "-=[]\\#;'`,./"
        val shifted = "_+{}|~:\"~<>?"
        (if (shift) shifted else plain)[usage - 45].toString()
    }
    in 84..87 -> "/*-+"[usage - 84].toString()
    in 89..98 -> "1234567890"[usage - 89].toString()
    99 -> "."
    else -> null
}
