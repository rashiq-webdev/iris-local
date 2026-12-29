package com.jarvis.local

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/**
 * The home-network connection to the PC (Iris Connect C2): HTTPS straight to the PC on the same Wi-Fi, with the
 * PC's certificate pinned (its SHA-256 came over the authenticated Tailscale connection,
 * from /app/connect-info). No certificate authority is trusted: only that exact certificate. Every request is also
 * signed with this phone's Keystore key (DeviceIdentity). When it doesn't answer, calls fall back to Tailscale.
 *
 * Kept in a small file, not SharedPreferences: the window and the listener service run in separate processes.
 */
object LanClient {
    data class Endpoint(val host: String, val port: Int, val fingerprint: String) {
        val base get() = "https://$host:$port"
    }

    private const val FILE = "connect.json"
    @Volatile private var endpoint: Endpoint? = null
    @Volatile private var downUntil = 0L
    @Volatile private var loadedAt = 0L
    @Volatile private var loadedStamp = Pair(-1L, -1L)

    private fun stamp(context: Context) = file(context).let { Pair(it.lastModified(), it.length()) }
    @Volatile private var homeAllowed = true  // the phone's own choice (Devices > Connection route): false = private link only
    @Volatile private var verified = false  // a signed probe over this Wi-Fi worked (ConnectSync.probe)

    fun certFingerprint(der: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(der).joinToString("") { "%02X".format(it) }

    /** The server's certificate must be exactly the pinned one. */
    fun checkPin(chain: Array<out X509Certificate>?, pin: String) {
        val leaf = chain?.firstOrNull() ?: throw CertificateException("no certificate")
        if (pin.length != 64 || certFingerprint(leaf.encoded) != pin) throw CertificateException("not the paired PC")
    }

    /** Trust exactly the pinned certificate (hostname checks are replaced by the pin). */
    // One factory per pin: a new SSLContext for every request meant a new TLS handshake for every request (a tap on the live PC
    // screen took a full handshake each time) because connections and TLS sessions are only reused per factory.
    private val factories = java.util.concurrent.ConcurrentHashMap<String, SSLSocketFactory>()

    fun pinnedFactory(pin: String): SSLSocketFactory = factories.getOrPut(pin) { buildPinnedFactory(pin) }

    private fun buildPinnedFactory(pin: String): SSLSocketFactory =
        SSLContext.getInstance("TLS").apply { init(null, arrayOf(pinnedTrust(pin)), null) }.socketFactory

    /** Trusts exactly the certificate with this fingerprint, and nothing else. */
    fun pinnedTrust(pin: String): X509TrustManager = object : X509TrustManager {
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
            throw CertificateException("not a server")

        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) = checkPin(chain, pin)

        override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
    }

    private fun file(context: Context) = File(context.filesDir, FILE)

    // --- pinned addresses (pairing at any address) ----------------------------------------------------------------
    // An address whose certificate is not from a certificate authority (the home-network listener's own) is trusted ONLY by
    // its fingerprint, which the phone learned out of band (the QR code, or the owner comparing check codes) or from the PC
    // over the authenticated connection. Once an address has a pin, no request to it ever uses the system store again:
    // a different certificate fails closed (Iris.PinMismatch), it never falls back. Kept in connect.json ("pins":
    // {"192.168.1.20:8766": "<64 hex>"}) because the window and the service run in separate processes.
    @Volatile private var pinsStamp = Pair(-1L, -1L)
    @Volatile private var pinsCache: Map<String, String> = emptyMap()

    /** "host:port" (lower case; port 443 when none) of an https/wss URL, or null for anything else. */
    fun authorityOf(url: String): String? = try {
        val uri = java.net.URI(url)
        val host = uri.host?.lowercase()
        if (host == null || uri.scheme !in listOf("https", "wss")) null else "$host:${if (uri.port == -1) 443 else uri.port}"
    } catch (_: Exception) { null }

    private fun isFingerprint(text: String) = text.length == 64 && text.all { it in "0123456789ABCDEFabcdef" }

    /** The pins in a connect.json document: only well-formed authority / SHA-256 pairs. */
    fun pinsFrom(data: JSONObject): Map<String, String> {
        val pins = data.optJSONObject("pins") ?: return emptyMap()
        return pins.keys().asSequence().mapNotNull { key ->
            val value = pins.optString(key)
            if (isFingerprint(value)) key.lowercase() to value.uppercase() else null
        }.toMap()
    }

    /** The certificate fingerprint this URL's address is pinned to, or null (the system store applies). Cheap: re-reads the
     *  file only when it changed. */
    fun pinFor(url: String): String? {
        val authority = authorityOf(url) ?: return null
        val context = Iris.appContext ?: return null
        val target = file(context)
        val stamp = Pair(target.lastModified(), target.length())
        if (stamp != pinsStamp) {
            pinsCache = pinsFrom(state(context))
            pinsStamp = stamp
        }
        return pinsCache[authority]
    }

    fun pins(context: Context): Map<String, String> = pinsFrom(state(context))

    /** Forget one address's pin (an unpaired phone, after the owner chose to; a paired phone never does this by itself). */
    fun clearPin(context: Context, authority: String) {
        update(context) { data -> data.optJSONObject("pins")?.remove(authority.lowercase()) }
    }

    /** Pin an address to a fingerprint (only from: a scanned QR code, a pairing the owner confirmed, or the PC's own
     *  connect-info over an authenticated connection). */
    fun setPin(context: Context, authority: String, fingerprint: String) {
        if (!isFingerprint(fingerprint)) return
        update(context) { data ->
            val pins = data.optJSONObject("pins") ?: JSONObject().also { data.put("pins", it) }
            pins.put(authority.lowercase(), fingerprint.uppercase())
        }
    }

    fun state(context: Context): JSONObject = try {
        JSONObject(file(context).readText())
    } catch (_: Exception) { JSONObject() }

    /** `turn`: what PcBook.turn said when the PC was asked; the change is dropped when another PC is in use by now. */
    @Synchronized
    fun update(context: Context, turn: Long? = null, change: (JSONObject) -> Unit) = Iris.book(context).locked {
        if (turn == null || (turn >= 0 && Iris.book(context).turn() == turn)) write(context, change)
    }

    private fun write(context: Context, change: (JSONObject) -> Unit) {
        val data = state(context)
        change(data)
        val target = file(context)
        val temp = File(target.parentFile, "$FILE.tmp")
        temp.writeText(data.toString())
        temp.renameTo(target)
        pinsStamp = Pair(-1L, -1L)
        load(context)
    }

    /** Re-read the saved endpoint (the other process may have changed it). */
    fun load(context: Context) {
        loadedStamp = stamp(context)
        val data = state(context)
        val host = data.optString("lan_host")
        val port = data.optInt("lan_port")
        val fp = data.optString("lan_fp")
        if (endpoint?.fingerprint.orEmpty() != fp) { verified = false; downUntil = 0L }  // another PC: what was proved isn't about it
        endpoint = if (PairLink.privateIpv4(host) && port in 1024..65535 && fp.length == 64) Endpoint(host, port, fp) else null
        homeAllowed = data.optString("route_pref", "home") != "private"
        loadedAt = System.currentTimeMillis()
    }

    /** Whether this phone may use the home Wi-Fi when the PC offers it (the phone's choice; the PC's own switch stays on the PC). */
    fun homeAllowed(context: Context): Boolean = state(context).optString("route_pref", "home") != "private"

    fun setHomeAllowed(context: Context, allowed: Boolean) {
        update(context) { it.put("route_pref", if (allowed) "home" else "private") }
    }

    /** The endpoint calls may use now: known, checked by a probe on this Wi-Fi, and not failing. Calls never pay a
     *  connection timeout to find out (the probe in the service does that). */
    fun current(context: Context?): Endpoint? {
        if (context != null && (System.currentTimeMillis() - loadedAt > 60_000 || stamp(context) != loadedStamp)) load(context)
        return if (!homeAllowed || !verified || System.currentTimeMillis() < downUntil) null else endpoint
    }

    /** The endpoint to probe (known, whatever its state). */
    fun known(): Endpoint? {
        Iris.appContext?.let { if (stamp(it) != loadedStamp) load(it) }  // the other process may have switched to another PC
        return endpoint
    }

    /** A signed probe's result. A probe that worked also ends any earlier "down" mark: before, a failure seen a moment ago
     *  (the Wi-Fi was still joining, a refused call) kept the home route off for minutes after the PC answered again. */
    fun setVerified(ok: Boolean, why: String = "") {
        if (ok != verified) note(if (ok) "home Wi-Fi works" else "home Wi-Fi off: $why")
        verified = ok
        if (ok) { downUntil = 0L; refusals = 0; refusedAt = 0L }
    }

    @Volatile private var refusals = 0
    @Volatile private var refusedAt = 0L

    /** The PC answered on the home Wi-Fi but its guard said no (nothing ran). Often this passes by itself: Windows had not said
     *  yet that the network is Private. Off for a short time that grows while the PC keeps saying no; returns that time. */
    @Synchronized fun markRefused(now: Long = System.currentTimeMillis()): Long {
        if (refusals == 0 || now - refusedAt > 10_000L) refusals++  // several calls refused together count once
        refusedAt = now
        val wait = RecoveryPolicy.refusedWait(refusals)
        markDown(wait, "the PC refused it")
        return wait
    }

    /** Test seam: the saved endpoint without a context (the real one is read from connect.json by [load]). */
    internal fun useEndpointForTest(value: Endpoint?) { endpoint = value; loadedAt = System.currentTimeMillis() }

    fun isVerified() = verified

    /** Which way the phone goes and why, in the phone's own log (tag IrisRoute). Never an address, a key or a path. */
    internal fun note(text: String) { try { android.util.Log.i("IrisRoute", text) } catch (_: RuntimeException) { } }

    fun markDown(millis: Long = 120_000, why: String = "") {
        if (millis > 0) note("home Wi-Fi rests ${millis / 1000} s: $why")
        downUntil = System.currentTimeMillis() + millis
        verified = false
    }

    fun isDown() = endpoint != null && System.currentTimeMillis() < downUntil
}
