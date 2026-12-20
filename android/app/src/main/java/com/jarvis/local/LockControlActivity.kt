package com.jarvis.local

import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONException
import org.json.JSONObject

/**
 * The PC's lock screen and Windows permission prompts on this phone, with tap, keys and typing (docs/connect/LOCK_SCREEN_CONTROL.md).
 *
 * Frames come from GET /api/v1/screen/secure (view only, one JPEG about every second while this screen is in front); input goes
 * to POST /api/v1/screen/secure/input, every tap/key/text signed by this phone's Keystore key (LockControl.Signer). Both calls use
 * the normal route choice of Jarvis.call: the home Wi-Fi first, the VPN when that doesn't answer. Typing is not offered yet (the PC refuses it). A native screen on purpose: a page served by the PC could be changed
 * to make the phone sign anything.
 */
class LockControlActivity : ComponentActivity() {
    private var ui by mutableStateOf(LockControlUi())
    private val main = Handler(Looper.getMainLooper())
    private var resumed = false
    private var generation = 0  // bumped when the screen leaves the front: an old poll's answer is dropped
    private var signer: LockControl.Signer? = null
    private var frameBusy = false  // one frame request at a time

    private val frameTick = Runnable { pollFrame() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        // What is typed here can be a PIN: keep this window out of screenshots and the recent-apps picture.
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent {
            JarvisTheme {
                LockControlScreen(
                    state = ui,
                    onBack = ::finish,
                    onTap = ::tap,
                    onKey = ::pressKey,
                    onTrustKey = ::trustKey,
                )
            }
        }
        background({ identity() }) { found ->
            signer = found.second
            ui = ui.copy(fingerprint = found.first, fingerprintError = found.first == null)
        }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        generation++
        loadAvailability()
        loadHelperKey()
        pollFrame()
    }

    override fun onPause() {
        super.onPause()
        resumed = false
        generation++
        main.removeCallbacks(frameTick)
    }

    private val alive: Boolean get() = !isDestroyed && !isFinishing

    private fun <T> background(request: () -> T, apply: (T) -> Unit) {
        Thread {
            val result = request()
            runOnUiThread { if (alive) apply(result) }
        }.start()
    }

    /** This phone's fingerprint and a signer over its Keystore key; (null, null) when the key isn't available. */
    private fun identity(): Pair<String?, LockControl.Signer?> = try {
        val fingerprint = DeviceIdentity.myFingerprint()
        Pair(fingerprint, LockControl.Signer(fingerprint, DeviceIdentity::signBytes))
    } catch (_: Exception) {
        Pair(null, null)
    }

    private fun call(path: String, method: String = "GET", body: String? = null, binary: Boolean = false, timeoutMs: Int = 15_000): Jarvis.Reply? =
        try {
            Jarvis.call(
                path, method, body?.toByteArray(Charsets.UTF_8),
                deviceKey = Jarvis.deviceKey(this), timeoutMs = timeoutMs, binary = binary,
            )
        } catch (_: java.io.IOException) {
            null
        } catch (_: RuntimeException) {
            null
        }

    private fun loadAvailability() {
        val at = generation
        background({
            val reply = call("/api/v1/status", timeoutMs = 8_000)
            reply?.takeIf { it.status == 200 }?.let {
                try { LockControl.Availability.parse(JSONObject(it.body)) } catch (_: JSONException) { null }
            }
        }) { availability -> if (at == generation) ui = ui.copy(availability = availability) }
    }

    /** The PC's typing key as it offers it now, next to the one this phone trusts (shown for the owner to compare, never used unasked). */
    private fun loadHelperKey() {
        val at = generation
        background({
            val reply = call("/api/v1/screen/secure/key", timeoutMs = 8_000)
            reply?.takeIf { it.status == 200 }?.let {
                try { JSONObject(it.body).optString("public").takeIf { hex -> HelperKey.parse(hex) != null } } catch (_: JSONException) { null }
            }
        }) { hex -> if (at == generation) ui = ui.copy(helperKey = hex?.let { HelperKey.parse(it) }?.let { HelperKey.hex(it) }, pinnedKey = HelperKeyPin.pinned(this)) }
    }

    /** Pins exactly the key whose fingerprint the owner typed (passed in from the card, not whatever the PC offers by now). */
    private fun trustKey(hex: String) {
        val point = HelperKey.parse(hex) ?: return
        val normal = HelperKey.hex(point)
        HelperKeyPin.pin(this, normal)
        ui = ui.copy(pinnedKey = normal)
    }

    /** One frame, then the next after a pause. The PC allows one about every 0.7 s; asking sooner only earns "too fast". */
    private fun pollFrame() {
        if (!resumed || frameBusy) return
        frameBusy = true
        val at = generation
        background({
            val reply = call("/api/v1/screen/secure", binary = true, timeoutMs = 12_000)
            val bytes = reply?.bytes
            when {
                reply == null -> Frame.Problem(LockControl.Outcome.Failed(LockControl.Problem.Unreachable))
                bytes != null -> BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.let { Frame.Picture(it) }
                    ?: Frame.Problem(LockControl.Outcome.Refused("The PC sent a picture that couldn't be read."))
                else -> Frame.Problem(LockControl.classify(reply.status, reply.body))
            }
        }) { frame ->
            frameBusy = false
            if (at != generation) {  // left the front meanwhile: drop this answer; start again if we're back
                if (resumed) pollFrame()
                return@background
            }
            ui = when (frame) {
                is Frame.Picture -> ui.copy(frame = frame.bitmap, frameProblem = null)
                is Frame.Problem -> ui.copy(
                    // A picture of the lock screen that is no longer there must not stay on screen.
                    frame = if (frame.outcome is LockControl.Outcome.Failed && frame.outcome.problem == LockControl.Problem.TooFast) ui.frame else null,
                    frameProblem = frame.outcome,
                )
            }
            main.postDelayed(frameTick, if (frame is Frame.Picture) FRAME_MS else RETRY_MS)
        }
    }

    private sealed interface Frame {
        class Picture(val bitmap: android.graphics.Bitmap) : Frame
        class Problem(val outcome: LockControl.Outcome) : Frame
    }

    // ------------------------------------------------------------------ input (one at a time, each signed)

    private fun tap(x: Int, y: Int) = send { it.click(x, y) }

    private fun pressKey(name: String) = send { it.key(name) }

    private fun send(build: (LockControl.Signer) -> String?) {
        val signer = signer
        if (signer == null) {
            ui = ui.copy(note = "This phone's security key isn't available.")
            return
        }
        if (ui.sending) return  // one at a time: the PC takes one input about every 0.1 s
        ui = ui.copy(sending = true, note = null)
        val at = generation
        background({
            // Signed at the moment of sending: the PC accepts a signature for 10 seconds only.
            val body = build(signer)
            if (body == null) LockControl.Outcome.Refused("That can't be sent.")
            else {
                val reply = call("/api/v1/screen/secure/input", "POST", body, timeoutMs = 30_000)
                if (reply == null) LockControl.Outcome.Failed(LockControl.Problem.Unreachable) else LockControl.classify(reply.status, reply.body)
            }
        }) { outcome ->
            val done = outcome is LockControl.Outcome.Done
            ui = ui.copy(
                sending = false,
                note = when (outcome) {
                    is LockControl.Outcome.Done -> null
                    is LockControl.Outcome.Failed -> outcome.problem.text
                    is LockControl.Outcome.Refused -> outcome.message
                },
            )
            if (done && at == generation && resumed) {  // show what the tap did without waiting for the next tick
                main.removeCallbacks(frameTick)
                main.postDelayed(frameTick, 250)
            }
        }
    }

    private companion object {
        const val FRAME_MS = 800L
        const val RETRY_MS = 2_000L
    }
}
