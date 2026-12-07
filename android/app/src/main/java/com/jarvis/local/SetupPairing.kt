package com.jarvis.local

import android.content.Context
import android.os.Build
import org.json.JSONObject

/**
 * Pairing from the setup screen with the 6-digit code shown in Iris Desktop. Same rules as MainActivity.redeem
 * (which handles the QR link): the code goes only to the address configured now ([Jarvis.base], typed by the owner,
 * never taken from anything else), a key that arrives after the address changed is dropped, and nothing is paired
 * without the owner entering the code. Blocking: call it from a background thread.
 */
internal object SetupPairing {
    enum class Result { PAIRED, WRONG_CODE, ADDRESS_CHANGED, UNREACHABLE, REFUSED }

    fun looksLikeCode(text: String) = text.length == 6 && text.all { it in '0'..'9' }

    fun redeemCode(context: Context, pc: String, code: String): Result {
        if (!looksLikeCode(code)) return Result.WRONG_CODE
        if (pc.isEmpty() || pc != Jarvis.base) return Result.ADDRESS_CHANGED
        return try {
            val tablet = context.resources.configuration.smallestScreenWidthDp >= 600
            val body = JSONObject().put("code", code).put("secret", "")
                .put("name", "${Build.MANUFACTURER} ${Build.MODEL}").put("type", if (tablet) "tablet" else "phone")
                .put("public_key", DeviceIdentity.publicKey()).toString().toByteArray()
            val path = "/connect/pair"
            val reply = Jarvis.send("$pc$path", "POST", body, "application/json",
                null, null, 30_000, null, path, followRedirects = false)
            val answer = try { JSONObject(reply.body) } catch (_: Exception) { JSONObject() }
            when {
                reply.status == 200 -> {
                    // Same lock as Jarvis.setAddress, so an address change cannot slip in between the check and the save.
                    val kept = Jarvis.let { lock -> synchronized(lock) {
                        if (pc != Jarvis.base) false else {
                            Jarvis.saveDeviceKey(context, answer.getString("device_key"))
                            LanClient.update(context) { data ->
                                data.put("identity", "pinned")
                                data.remove("lan_host"); data.remove("lan_port"); data.remove("lan_fp")
                            }
                            true
                        }
                    } }
                    if (kept) Result.PAIRED else Result.ADDRESS_CHANGED
                }
                reply.status == 400 || reply.status == 401 || reply.status == 403 || reply.status == 404 -> Result.WRONG_CODE
                else -> Result.REFUSED
            }
        } catch (_: Exception) {
            Result.UNREACHABLE
        }
    }

    /** Whether the paired PC answers right now: a signed status call, for the "Your connection" step. */
    fun pcAnswers(context: Context): Boolean {
        val key = Jarvis.deviceKey(context) ?: return false
        return try {
            Jarvis.call("/api/v1/status", deviceKey = key, timeoutMs = 8_000).status == 200
        } catch (_: Exception) {
            false
        }
    }
}
