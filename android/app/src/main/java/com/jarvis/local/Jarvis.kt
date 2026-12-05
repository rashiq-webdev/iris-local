package com.jarvis.local

import android.content.Context
import android.content.SharedPreferences
import android.webkit.CookieManager
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL

/** Shared settings and HTTP calls to the Jarvis server on the PC (over Tailscale, HTTPS). */
object Jarvis {
    private const val PC_ADDRESS = "pc_address"
    private const val DEVICE_KEY = "device"

    val base: String
        get() = appContext?.let { prefs(it).getString(PC_ADDRESS, null) } ?: BuildConfig.JARVIS_URL

    val hasAddress: Boolean
        get() = base.isNotEmpty()

    fun prefs(context: Context): SharedPreferences = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    @Synchronized
    fun setAddress(context: Context, url: String): Boolean {
        val address = requireNotNull(PcAddress.normalize(url))
        appContext = context.applicationContext
        val oldBase = base
        val pairingDropped = if (address != oldBase) {
            val wasPaired = deviceKey(context) != null
            val saved = LanClient.state(context)
            // The same PC under its VPN name (told to this phone by the PC itself) keeps the pairing and the
            // home-network endpoint; any other address is another PC.
            val samePc = oldBase.isNotEmpty() &&
                PcAddress.keepsPairing(oldBase, address, saved.optString("vpn_base"), saved.optString("vpn_from"))
            if (!samePc) {
                saveDeviceKey(context, null)
                // The home-network endpoint belonged to the old PC: forget it, so nothing goes there either.
                LanClient.update(context) { lan ->
                    listOf("lan_host", "lan_port", "lan_fp", "identity", "vpn_base", "vpn_from").forEach(lan::remove)
                }
                LanClient.setVerified(false)
            }
            if (oldBase.isNotEmpty()) {
                // WebView has no origin-scoped deletion API that covers every cookie path and domain.
                val cookies = CookieManager.getInstance()
                @Suppress("DEPRECATION")
                cookies.removeAllCookie()
                cookies.flush()
            }
            wasPaired && !samePc
        } else {
            false
        }
        prefs(context).edit().putString(PC_ADDRESS, address).apply()
        return pairingDropped
    }

    /**
     * The key this phone signs in to the PC with: encrypted with the Android Keystore (Secrets), like the API keys
     * (v2 2.8; it used to be plain text in SharedPreferences). A key saved the old way is moved over once.
     */
    fun deviceKey(context: Context): String? {
        Secrets.get(context, DEVICE_KEY)?.let { return it }
        val old = prefs(context).getString("device_key", null) ?: return null
        Secrets.save(context, DEVICE_KEY, old)
        prefs(context).edit().remove("device_key").apply()
        return old
    }

    fun saveDeviceKey(context: Context, key: String?) {
        if (key == null) Secrets.forget(context, DEVICE_KEY) else Secrets.save(context, DEVICE_KEY, key)
        prefs(context).edit().remove("device_key").apply()
    }

    /** Pages the app's window may show (and give its JarvisApp / JarvisPhone bridges to): the PC, or its own page. */
    fun trustedPage(url: String?): Boolean {
        if (url == null) return false
        val pc = base
        return url.startsWith("file:///android_asset/") || LanWeb.owns(url) ||
            (pc.isNotEmpty() && (url == pc || url.startsWith("$pc/") || url.startsWith("$pc?")))
    }

    class Reply(val status: Int, val body: String, val lanRefused: Boolean = false, val bytes: ByteArray? = null)

    internal class CallTarget(val pc: String, val key: String?, val lan: LanClient.Endpoint?)

    @Synchronized
    internal fun captureCallTarget(
        requestedKey: String?, cookie: String?,
        readPc: () -> String = { base },
        // No context (a process started only for a notification action that didn't set it): nothing to compare.
        readKey: () -> String? = { appContext?.let { deviceKey(it) } ?: requestedKey },
        currentLan: () -> LanClient.Endpoint? = { LanClient.current(appContext) },
    ): CallTarget {
        val pc = readPc()
        val key = if (requestedKey == null) null else readKey()
        if (key != requestedKey) throw java.io.IOException("The PC address changed. Sign in again.")
        if (pc.isEmpty()) throw java.io.IOException("Set the PC address first")
        val lan = if (key != null && cookie == null) currentLan() else null
        return CallTarget(pc, key, lan)
    }

    /** Set by the window and the service: lets calls find the home-network endpoint (LanClient). */
    @Volatile var appContext: Context? = null

    /**
     * One HTTP request. Authenticates with the device key (X-Jarvis-Device) or, before the app has one, with the
     * web sign-in cookie from the app's window. Device-key calls go straight to the PC on the home Wi-Fi when that
     * connection is known (pinned certificate, signed request: Jarvis Connect C2) and fall back to Tailscale.
     */
    fun call(
        path: String,
        method: String = "GET",
        body: ByteArray? = null,
        contentType: String = "application/json",
        deviceKey: String? = null,
        cookie: String? = null,
        timeoutMs: Int = 30_000,
        binary: Boolean = false,  // the body is bytes (a picture): Reply.bytes, not Reply.body
    ): Reply {
        val target = captureCallTarget(deviceKey, cookie)
        val lan = target.lan
        if (lan != null) {
            try {
                val reply = send(lan.base + path, method, body, contentType, target.key, null, timeoutMs, lan, path, binary = binary)
                if (!reply.lanRefused) return reply
                LanClient.markDown(10 * 60_000L)  // the PC's guard said no (nothing ran): Tailscale for now
            } catch (error: java.io.IOException) {
                LanClient.markDown()               // not on the home Wi-Fi, or the PC's connection is off
                // Retry over Tailscale only when nothing reached the PC (or it only read): never run a POST twice.
                if (error !is LanUnreachable && method != "GET") throw error
            }
        }
        return send(target.pc + path, method, body, contentType, target.key, cookie, timeoutMs, null, path, binary = binary)
    }

    /**
     * The X-Jarvis-Sig header for a request to a VPN address, or null for any other address. The PC's VPN listener
     * accepts a device request only with a fresh signature by this phone's Keystore key (like the home network);
     * the app's web view has no such key, so it uses the cookie a signed /app/login gives it.
     */
    fun vpnSignature(url: String, method: String, pathAndQuery: String): String? =
        if (PcAddress.isVpnUrl(url)) DeviceIdentity.signRequest(method, pathAndQuery) else null

    /** The home-network connection didn't open (nothing was sent). */
    class LanUnreachable(cause: Exception) : java.io.IOException(cause)

    internal fun send(url: String, method: String, body: ByteArray?, contentType: String, deviceKey: String?,
                     cookie: String?, timeoutMs: Int, lan: LanClient.Endpoint?, path: String,
                     followRedirects: Boolean = deviceKey == null, binary: Boolean = false): Reply {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            if (!followRedirects) connection.instanceFollowRedirects = false
            if (lan != null && connection is javax.net.ssl.HttpsURLConnection) {
                connection.sslSocketFactory = LanClient.pinnedFactory(lan.fingerprint)
                connection.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }  // the pin decides
                val signature = try { DeviceIdentity.signRequest(method, path) } catch (error: Exception) {
                    throw LanUnreachable(error)  // no Keystore key: nothing was sent, use Tailscale
                }
                connection.setRequestProperty("X-Jarvis-Sig", signature)
            }
            if (lan == null && deviceKey != null) {  // the VPN: every device request is signed (see vpnSignature)
                val signature = try { vpnSignature(url, method, path) } catch (error: Exception) {
                    throw java.io.IOException("This phone's security key isn't available", error)
                }
                if (signature != null) connection.setRequestProperty("X-Jarvis-Sig", signature)
            }
            connection.requestMethod = method
            connection.connectTimeout = if (lan != null) 2_000 else 15_000
            connection.readTimeout = timeoutMs
            if (deviceKey != null) connection.setRequestProperty("X-Jarvis-Device", deviceKey)
            if (cookie != null) connection.setRequestProperty("Cookie", cookie)
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", contentType)
                connection.setFixedLengthStreamingMode(body.size)
            }
            if (lan != null) {
                try { connection.connect() } catch (error: java.io.IOException) { throw LanUnreachable(error) }
            }
            if (body != null) {
                connection.outputStream.use { it.write(body) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val raw = stream?.use { input ->
                val out = ByteArrayOutputStream()
                input.copyTo(out)
                out.toByteArray()
            } ?: ByteArray(0)
            val refused = lan != null && connection.getHeaderField("X-Jarvis-Lan-Refused") == "1"
            // A picture is only kept as bytes when it worked; an error answer is JSON text either way.
            return if (binary && status in 200..299) Reply(status, "", refused, raw)
            else Reply(status, String(raw, Charsets.UTF_8), refused)
        } finally {
            connection.disconnect()
        }
    }
}
