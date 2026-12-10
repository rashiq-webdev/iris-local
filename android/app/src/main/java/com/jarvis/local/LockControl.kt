package com.jarvis.local

import org.json.JSONException
import org.json.JSONObject
import java.util.Base64

/**
 * Lock-screen control, the phone's side (docs/connect/LOCK_SCREEN_CONTROL.md). Pure functions: no Android, no network, so the
 * JVM tests can prove the bytes that get signed are exactly what the PC's SYSTEM helper rebuilds and verifies
 * (unlock_agent.control_message / canonical_payload / check_control).
 *
 * Every tap, key and typed text is signed with this phone's Keystore key (DeviceIdentity). The signature covers
 *   jarvis-lock-control-v1 \n device \n nonce \n unix_time \n action \n canonical
 * with click `x=<int>,y=<int>` (0..1000 across the captured frame), key `key=<name>`, text `hex=<lowercase UTF-8 hex>`.
 * Typing is signed here but not offered on screen: the PC refuses it (reason text_off) until text can be encrypted to a helper key.
 * A later version may add a frame sequence number and the PC's id to the canonical payload; this object is the one place to change.
 * The PC relays the signed JSON unchanged and cannot alter it. Typed text is never kept or logged here.
 */
object LockControl {
    const val PREFIX = "jarvis-lock-control-v1"
    const val TEXT_MAX = 64
    const val SCALE = 1000

    /** The keys the helper accepts (unlock_agent.KEYS). */
    val KEYS = listOf("enter", "tab", "esc", "backspace", "left", "up", "right", "down")

    fun canonicalClick(x: Int, y: Int) = "x=$x,y=$y"
    fun canonicalKey(key: String) = "key=$key"
    fun canonicalText(hex: String) = "hex=$hex"

    /** What is signed (unlock_agent.control_message). */
    fun message(device: String, nonce: String, stamp: Long, action: String, canonical: String): ByteArray =
        "$PREFIX\n$device\n$nonce\n$stamp\n$action\n$canonical".toByteArray(Charsets.UTF_8)

    /**
     * The text as the lowercase hex of its UTF-8 bytes, or null when the helper would refuse it: 1..64 characters, none a
     * control character, DEL or outside the basic plane (no emoji).
     */
    fun textHex(text: String): String? {
        if (text.isEmpty() || text.length > TEXT_MAX) return null
        if (text.any { it.code < 0x20 || it.code == 0x7F || Character.isSurrogate(it) }) return null
        return text.toByteArray(Charsets.UTF_8).joinToString("") { "%02x".format(it) }
    }

    /**
     * A touch in the view to a point 0..1000 across the captured frame. The frame is drawn centred, scaled to fit
     * (letterboxed): a touch on the black bars is not a tap on the PC (null).
     */
    fun mapTap(touchX: Float, touchY: Float, viewW: Float, viewH: Float, frameW: Int, frameH: Int): Pair<Int, Int>? {
        if (viewW <= 0f || viewH <= 0f || frameW <= 0 || frameH <= 0) return null
        val scale = minOf(viewW / frameW, viewH / frameH)
        val drawnW = frameW * scale
        val drawnH = frameH * scale
        val left = (viewW - drawnW) / 2f
        val top = (viewH - drawnH) / 2f
        val fx = (touchX - left) / drawnW
        val fy = (touchY - top) / drawnH
        if (fx < 0f || fx > 1f || fy < 0f || fy > 1f) return null
        return Pair(Math.round(fx * SCALE).coerceIn(0, SCALE), Math.round(fy * SCALE).coerceIn(0, SCALE))
    }

    /**
     * Builds and signs the JSON body for POST /api/v1/screen/secure/input. [sign] makes the DER ECDSA SHA-256 signature
     * (DeviceIdentity in the app, a software key in tests); [device] is this key's fingerprint, which is also its id in the
     * PC's trust list.
     */
    class Signer(
        private val device: String,
        private val sign: (ByteArray) -> ByteArray,
        private val clock: () -> Long = { System.currentTimeMillis() / 1000 },
        private val nonce: () -> String = { DeviceIdentity.newNonce() },
    ) {
        fun click(x: Int, y: Int): String {
            require(x in 0..SCALE && y in 0..SCALE) { "a tap is 0..1000" }
            return body("click", canonicalClick(x, y)) { it.put("x", x).put("y", y) }
        }

        fun key(name: String): String {
            require(name in KEYS) { "unknown key" }
            return body("key", canonicalKey(name)) { it.put("key", name) }
        }

        /** Null when the text is not allowed (see [textHex]). */
        fun text(text: String): String? {
            val hex = textHex(text) ?: return null
            return body("text", canonicalText(hex)) { it.put("hex", hex) }
        }

        private fun body(action: String, canonical: String, fields: (JSONObject) -> JSONObject): String {
            val n = nonce()
            val stamp = clock()
            val signature = Base64.getEncoder().encodeToString(sign(message(device, n, stamp, action, canonical)))
            return fields(JSONObject().put("device", device).put("nonce", n).put("time", stamp).put("action", action))
                .put("sig", signature).toString()
        }
    }

    // ------------------------------------------------------------------ what the PC answers

    /** What the PC says about lock-screen viewing and control (the `secure_screen` part of GET /api/v1/status). */
    data class Availability(val viewOn: Boolean, val installed: Boolean, val controlOn: Boolean) {
        companion object {
            /** Null when the PC's answer has no such part (an older PC): treated as "can't tell", never as on. */
            fun parse(live: JSONObject): Availability? {
                val part = live.optJSONObject("secure_screen") ?: return null
                return Availability(part.optBoolean("on"), part.optBoolean("installed"), part.optBoolean("control"))
            }
        }
    }

    /** Why a frame or an input did not happen: one plain sentence each, shown as it is. */
    enum class Problem(val text: String) {
        ViewOff("Viewing the lock screen is off. Turn it on in ${Branding.DESKTOP_APP} > Settings."),
        ControlOff("Controlling the lock screen is off. Turn it on in ${Branding.DESKTOP_APP} > Settings."),
        NotInstalled("The lock screen helper isn't set up on this PC. On the PC open ${Branding.DESKTOP_APP} > Settings > Lock screen and press Set up unlock."),
        NotLocked("The PC isn't locked and no Windows prompt is showing. Use the normal PC screen."),
        NotEnrolled("This phone isn't enrolled for lock screen control. On the PC run trust-phone.ps1 and type the fingerprint shown above."),
        TooFast("Too fast: wait a moment."),
        Busy("The lock screen is busy with another request. Try again in a moment."),
        TextOff("Typing from the phone isn't available yet. Tap the lock screen's own PIN pad instead."),
        Paused("${Branding.ASSISTANT} is paused."),
        Unreachable("Couldn't reach your PC."),
    }

    sealed interface Outcome {
        data class Done(val detail: String = "") : Outcome
        data class Failed(val problem: Problem) : Outcome
        /** Anything else the PC said (a missing permission, a helper error): its own sentence. */
        data class Refused(val message: String) : Outcome
    }

    /**
     * The PC's "paused" sentence (server: "<assistant name> is paused."), matched word for word. A PC that has not been
     * updated yet still says it with the previous name, so that one is accepted too. Pinned by tests/test_branding_prompts.py.
     */
    fun isPausedMessage(error: String): Boolean =
        error == "${Branding.ASSISTANT} is paused." || error == "${Branding.LEGACY_NAME} is paused."

    /** The PC's answer to a frame or an input request, by status and JSON body. */
    fun classify(status: Int, body: String): Outcome {
        val json = try { JSONObject(body) } catch (_: JSONException) { null }
        val reason = json?.optString("reason").orEmpty()
        val error = json?.optString("error").orEmpty()
        if (status in 200..299) return Outcome.Done(json?.optString("detail").orEmpty())
        return when {
            reason == "text_off" -> Outcome.Failed(Problem.TextOff)
            reason == "busy" -> Outcome.Failed(Problem.Busy)
            reason == "too_fast" || status == 429 -> Outcome.Failed(Problem.TooFast)
            reason == "not_locked" || status == 409 && !isPausedMessage(error) -> Outcome.Failed(Problem.NotLocked)
            status == 409 -> Outcome.Failed(Problem.Paused)
            reason == "not_installed" || reason == "unsafe_folder" -> Outcome.Refused(error.ifBlank { Problem.NotInstalled.text })
            status == 403 && reason == "off" -> Outcome.Refused(error.ifBlank { Problem.ViewOff.text })
            status == 403 && error == "not authorised" -> Outcome.Failed(Problem.NotEnrolled)
            status == 503 -> Outcome.Failed(Problem.NotInstalled)
            status == 0 -> Outcome.Failed(Problem.Unreachable)
            else -> Outcome.Refused(error.ifBlank { "Your PC couldn't do that." }.take(160))
        }
    }

    /** The problem, when viewing or control is off for the whole screen (frame/input `off` replies carry the PC's own wording). */
    fun offProblem(control: Boolean, availability: Availability?): Problem? = when {
        availability == null -> null
        !availability.installed -> Problem.NotInstalled
        !availability.viewOn -> Problem.ViewOff
        control && !availability.controlOn -> Problem.ControlOff
        else -> null
    }
}
