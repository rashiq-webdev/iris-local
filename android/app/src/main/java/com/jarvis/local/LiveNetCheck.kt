package com.jarvis.local

import android.content.Context
import org.json.JSONObject

/**
 * Tells a laggy live PC screen's causes apart: this phone's internet, the PC's internet, the link between them, or the PC itself.
 * Phone: a time to open a connection to a public connectivity-check address (no personal data is sent). PC: the same, run by the
 * PC (GET /api/v1/net/check, which also gives the phone-to-PC round trip). All times are milliseconds; null means "no answer".
 */
internal object LiveNetCheck {
    const val SLOW_MS = 400
    const val PROBE = "https://connectivitycheck.gstatic.com/generate_204"

    data class Reading(val phoneMs: Int?, val pcInternetMs: Int?, val linkMs: Int?, val pcReached: Boolean)

    /** One sentence for the screen. [streamLagMs]: the live view's own delay (the PC's frame-to-phone time), when known. */
    fun verdict(r: Reading, streamLagMs: Int? = null): String {
        val phone = when { r.phoneMs == null -> "no internet"; r.phoneMs > SLOW_MS -> "slow (${r.phoneMs} ms)"; else -> "good (${r.phoneMs} ms)" }
        val pc = when { !r.pcReached -> "not checked"; r.pcInternetMs == null -> "no internet"; r.pcInternetMs > SLOW_MS -> "slow (${r.pcInternetMs} ms)"; else -> "good (${r.pcInternetMs} ms)" }
        val link = if (r.linkMs == null) "no answer" else "${r.linkMs} ms"
        val cause = when {
            r.phoneMs == null || r.phoneMs > SLOW_MS -> "The lag is from this phone's internet."
            r.pcReached && (r.pcInternetMs == null || r.pcInternetMs > SLOW_MS) -> "The lag is from the PC's internet."
            r.linkMs != null && r.linkMs > SLOW_MS -> "The link between the phone and the PC is slow."
            streamLagMs != null && streamLagMs > 1_000 -> "Both connections look fine, so the PC is probably busy."
            else -> "Connections look fine."
        }
        return "Phone internet: $phone · PC internet: $pc · Phone to PC: $link. $cause"
    }

    /** Off the main thread. */
    fun measure(context: Context): Reading {
        val phone = probePhone()
        val key = Jarvis.deviceKey(context) ?: return Reading(phone, null, null, false)
        val began = android.os.SystemClock.elapsedRealtime()
        val reply = try { Jarvis.call("/api/v1/net/check", deviceKey = key, timeoutMs = 8_000) } catch (_: java.io.IOException) { null }
        val round = (android.os.SystemClock.elapsedRealtime() - began).toInt()
        if (reply == null || reply.status !in 200..299) return Reading(phone, null, null, false)
        val json = try { JSONObject(reply.body) } catch (_: Exception) { null }
        val pcMs = json?.opt("internet_ms").let { (it as? Number)?.toInt() }
        // The link is the round trip minus the PC's own time (which includes its internet probe, run before it answered).
        val link = (round - (json?.optInt("handled_ms", 0) ?: 0)).coerceAtLeast(0)
        return Reading(phone, pcMs, link, true)
    }

    private fun probePhone(): Int? = try {
        val began = android.os.SystemClock.elapsedRealtime()
        val c = java.net.URL(PROBE).openConnection() as java.net.HttpURLConnection
        c.connectTimeout = 4_000; c.readTimeout = 4_000; c.instanceFollowRedirects = false
        try { c.responseCode } finally { c.disconnect() }
        (android.os.SystemClock.elapsedRealtime() - began).toInt()
    } catch (_: Exception) { null }
}
