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
    /** The text's UTF-8 bytes under the same rules as [textHex] (1..64 characters, no control characters or emoji), or null. */
    fun textBytes(text: String): ByteArray? {
        if (text.isEmpty() || text.length > TEXT_MAX) return null
        if (text.any { it.code < 0x20 || it.code == 0x7F || Character.isSurrogate(it) }) return null
        return text.toByteArray(Charsets.UTF_8)
    }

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

        /**
         * Typed text, encrypted to the helper's pinned key ([helper] is the 65-byte point) and then signed over the ephemeral key,
         * ciphertext and tag. Null when the text is not allowed or the key is not usable. The text is never kept here.
         */
        fun etext(text: String, helper: ByteArray, ephemeral: () -> HelperKey.Ephemeral? = HelperKey::newEphemeral): String? {
            val bytes = textBytes(text) ?: return null
            val n = nonce()
            val stamp = clock()
            val eph = ephemeral() ?: return null
            val sealed = HelperKey.seal(helper, eph, device, n, stamp, bytes) ?: return null
            val canonical = "eph=${HelperKey.hex(eph.point)},ct=${HelperKey.hex(sealed.ciphertext)},tag=${HelperKey.hex(sealed.tag)}"
            val signature = Base64.getEncoder().encodeToString(sign(message(device, n, stamp, "etext", canonical)))
            return JSONObject().put("device", device).put("nonce", n).put("time", stamp).put("action", "etext")
                .put("eph", HelperKey.hex(eph.point)).put("ct", HelperKey.hex(sealed.ciphertext)).put("tag", HelperKey.hex(sealed.tag))
                .put("sig", signature).toString()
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
        NotEnrolled("This phone isn't enrolled for lock screen control. On the PC open ${Branding.DESKTOP_APP} > Settings > Lock screen > Enrol a phone and type the fingerprint shown above."),
        TooFast("Too fast: wait a moment."),
        Busy("The lock screen is busy with another request. Try again in a moment."),
        TextOff("Typing from the phone isn't available yet. Tap the lock screen's own PIN pad instead."),
        TextUnreadable("The PC couldn't read that. Its lock screen key may have changed: open Lock screen control and check it before typing again."),
        TextNotTrusted("Typing isn't trusted yet. Open Lock screen control, compare the PC's key with the one its enrolment window shows, and trust it."),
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
            reason == "bad_text" -> Outcome.Failed(Problem.TextUnreadable)
            reason == "no_key" -> Outcome.Refused(error.ifBlank { "Typing isn't set up on this PC yet: in Settings > Lock screen press Repair unlock." })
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

    /** What one gesture from the PC live view becomes while the PC shows a protected screen (UAC prompt, lock screen). */
    sealed interface LiveRoute {
        /** Not a protected screen: the ordinary input route. */
        object Normal : LiveRoute
        /** A signed tap, 0..1000 across the picture. */
        data class Click(val x: Int, val y: Int) : LiveRoute
        /** A signed key the PC's helper accepts. */
        data class Key(val name: String) : LiveRoute
        /** Typed text, encrypted to the PC's pinned lock screen key, then signed. */
        data class Text(val text: String) : LiveRoute
        /** Something the helper cannot play; the sentence says what does work. */
        data class Unsupported(val text: String) : LiveRoute
    }

    const val LIVE_UNSUPPORTED = "Windows is showing a protected screen: only taps, typing and the keys Enter, Tab, Esc, Backspace and the arrows work."

    /** Routes a live-view gesture ([action] and [key] as the live view names them, [fx]/[fy] 0..1 across the picture). */
    fun liveRoute(secure: Boolean, action: String, key: String, fx: Double?, fy: Double?, text: String = ""): LiveRoute {
        // The PIN field is ALWAYS encrypted, whatever the PC's frame header claims: a program on the PC controls that header, and
        // must not be able to make a PIN travel as plain text by saying "not a protected screen". The PC refuses it if nothing is protected.
        if (action == "pin") return if (textBytes(text) != null) LiveRoute.Text(text) else LiveRoute.Unsupported("A PIN takes 1 to 64 plain characters.")
        if (!secure) return LiveRoute.Normal
        return when (action) {
            "click" -> if (fx != null && fy != null && fx in 0.0..1.0 && fy in 0.0..1.0)
                LiveRoute.Click(Math.round(fx * SCALE).toInt().coerceIn(0, SCALE), Math.round(fy * SCALE).toInt().coerceIn(0, SCALE))
            else LiveRoute.Unsupported("Switch Control to Touch mode and tap on the prompt itself: Trackpad mode has no position to tap.")
            "type" -> if (textBytes(text) != null) LiveRoute.Text(text) else LiveRoute.Unsupported("Typing here takes 1 to 64 plain characters.")
            "key" -> (if (key == "escape") "esc" else key).let { if (it in KEYS) LiveRoute.Key(it) else LiveRoute.Unsupported(LIVE_UNSUPPORTED) }
            else -> LiveRoute.Unsupported(LIVE_UNSUPPORTED)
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

/**
 * Encrypted typing for the lock screen (a PIN on a UAC prompt), the phone's side. The text is encrypted to the PC's SYSTEM helper's own
 * P-256 key (unlock_agent.py, "encrypted typing"): ECDH with a fresh ephemeral key, HKDF-SHA256, an HMAC-SHA256 keystream and an HMAC
 * tag, padded to [BLOCK] bytes so the length of a PIN does not show. Plain JCA, so the JVM tests can prove these bytes against the
 * helper's (tests/test_lock_text_encryption.py shares the vector). The helper's key is PINNED on this phone ([fingerprint] is what
 * the owner compares with the PC's elevated enrolment window); a key that changes is never used silently.
 */
object HelperKey {
    const val BLOCK = 256
    private const val INFO = "jarvis-lock-text-v1"

    class Ephemeral(val privateKey: java.security.PrivateKey, val point: ByteArray)
    class Sealed(val ciphertext: ByteArray, val tag: ByteArray)

    fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    /** Two fingerprints are the same when every digit matches (dashes, spaces and case ignored); never a prefix match. */
    fun sameFingerprint(typed: String, expected: String): Boolean {
        val a = typed.filter { it.isLetterOrDigit() }.uppercase()
        val b = expected.filter { it.isLetterOrDigit() }.uppercase()
        return a.length == 20 && a == b
    }

    /** The 65-byte uncompressed point from 130 hex digits, or null. */
    fun parse(text: String): ByteArray? {
        val clean = text.trim().lowercase()
        if (!Regex("04[0-9a-f]{128}").matches(clean)) return null
        return ByteArray(65) { clean.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    }

    /** The short fingerprint the PC's enrolment window shows: SHA-256 of the 65 point bytes, first 20 hex digits, groups of four. */
    fun fingerprint(point: ByteArray): String =
        hex(java.security.MessageDigest.getInstance("SHA-256").digest(point)).uppercase().take(20).chunked(4).joinToString("-")

    private fun hmac(key: ByteArray, vararg parts: ByteArray): ByteArray {
        val mac = javax.crypto.Mac.getInstance("HmacSHA256")
        mac.init(javax.crypto.spec.SecretKeySpec(key, "HmacSHA256"))
        parts.forEach { mac.update(it) }
        return mac.doFinal()
    }

    private fun curve(): java.security.spec.ECParameterSpec =
        java.security.AlgorithmParameters.getInstance("EC").apply { init(java.security.spec.ECGenParameterSpec("secp256r1")) }
            .getParameterSpec(java.security.spec.ECParameterSpec::class.java)

    private fun fixed32(value: java.math.BigInteger): ByteArray {
        val raw = value.toByteArray().let { if (it.size > 32) it.copyOfRange(it.size - 32, it.size) else it }
        return ByteArray(32 - raw.size) + raw
    }

    /** A fresh ephemeral key pair; null when this device cannot make one. */
    fun newEphemeral(): Ephemeral? = try {
        val generator = java.security.KeyPairGenerator.getInstance("EC")
        generator.initialize(java.security.spec.ECGenParameterSpec("secp256r1"))
        val pair = generator.generateKeyPair()
        val w = (pair.public as java.security.interfaces.ECPublicKey).w
        Ephemeral(pair.private, byteArrayOf(4) + fixed32(w.affineX) + fixed32(w.affineY))
    } catch (_: Exception) { null }

    /** The shared secret (32 bytes, big-endian X) with the helper's point; null when that point is not a valid P-256 point. */
    private fun secret(mine: java.security.PrivateKey, helper: ByteArray): ByteArray? = try {
        val x = java.math.BigInteger(1, helper.copyOfRange(1, 33)); val y = java.math.BigInteger(1, helper.copyOfRange(33, 65))
        val peer = java.security.KeyFactory.getInstance("EC").generatePublic(java.security.spec.ECPublicKeySpec(java.security.spec.ECPoint(x, y), curve()))
        val agreement = javax.crypto.KeyAgreement.getInstance("ECDH")
        agreement.init(mine); agreement.doPhase(peer, true)
        agreement.generateSecret().let { if (it.size == 32) it else null }
    } catch (_: Exception) { null }

    /** The cipher is bound to device, nonce, time and the ephemeral key (a ciphertext cannot be moved to another request). */
    private fun info(device: String, nonce: String, stamp: Long, eph: ByteArray): ByteArray {
        val zero = byteArrayOf(0)
        return INFO.toByteArray() + zero + device.toByteArray() + zero + nonce.toByteArray() + zero + stamp.toString().toByteArray() + zero + eph
    }

    fun seal(helper: ByteArray, ephemeral: Ephemeral, device: String, nonce: String, stamp: Long, text: ByteArray): Sealed? {
        if (helper.size != 65 || helper[0].toInt() != 4 || text.isEmpty() || text.size > BLOCK - 2) return null
        val shared = secret(ephemeral.privateKey, helper) ?: return null
        val info = info(device, nonce, stamp, ephemeral.point)
        val prk = hmac(ByteArray(32), shared)
        val first = hmac(prk, info, byteArrayOf(1))
        val second = hmac(prk, first, info, byteArrayOf(2))
        val encKey = first; val macKey = second
        val block = byteArrayOf((text.size shr 8).toByte(), text.size.toByte()) + text + ByteArray(BLOCK - 2 - text.size)
        val stream = ByteArray(BLOCK)
        for (n in 0 until BLOCK / 32) hmac(encKey, "ks".toByteArray(), byteArrayOf(0, 0, 0, n.toByte())).copyInto(stream, n * 32)
        val ciphertext = ByteArray(BLOCK) { (block[it].toInt() xor stream[it].toInt()).toByte() }
        return Sealed(ciphertext, hmac(macKey, "tag\u0000".toByteArray(), info, ciphertext))
    }
}
