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
 * The home-network connection to the PC (Jarvis Connect C2): HTTPS straight to the PC on the same Wi-Fi, with the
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
    @Volatile private var verified = false  // a signed probe over this Wi-Fi worked (ConnectSync.probe)

    fun certFingerprint(der: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(der).joinToString("") { "%02X".format(it) }

    /** The server's certificate must be exactly the pinned one. */
    fun checkPin(chain: Array<out X509Certificate>?, pin: String) {
        val leaf = chain?.firstOrNull() ?: throw CertificateException("no certificate")
        if (pin.length != 64 || certFingerprint(leaf.encoded) != pin) throw CertificateException("not the paired PC")
    }

    /** Trust exactly the pinned certificate (hostname checks are replaced by the pin). */
    fun pinnedFactory(pin: String): SSLSocketFactory {
        val trust = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
                throw CertificateException("not a server")

            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) = checkPin(chain, pin)

            override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
        }
        return SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }.socketFactory
    }

    private fun file(context: Context) = File(context.filesDir, FILE)

    fun state(context: Context): JSONObject = try {
        JSONObject(file(context).readText())
    } catch (_: Exception) { JSONObject() }

    @Synchronized
    fun update(context: Context, change: (JSONObject) -> Unit) {
        val data = state(context)
        change(data)
        val target = file(context)
        val temp = File(target.parentFile, "$FILE.tmp")
        temp.writeText(data.toString())
        temp.renameTo(target)
        load(context)
    }

    /** Re-read the saved endpoint (the other process may have changed it). */
    fun load(context: Context) {
        val data = state(context)
        val host = data.optString("lan_host")
        val port = data.optInt("lan_port")
        val fp = data.optString("lan_fp")
        endpoint = if (PairLink.privateIpv4(host) && port in 1024..65535 && fp.length == 64) Endpoint(host, port, fp) else null
        loadedAt = System.currentTimeMillis()
    }

    /** The endpoint calls may use now: known, checked by a probe on this Wi-Fi, and not failing. Calls never pay a
     *  connection timeout to find out (the probe in the service does that). */
    fun current(context: Context?): Endpoint? {
        if (context != null && System.currentTimeMillis() - loadedAt > 60_000) load(context)
        return if (!verified || System.currentTimeMillis() < downUntil) null else endpoint
    }

    /** The endpoint to probe (known, whatever its state). */
    fun known(): Endpoint? = endpoint

    fun setVerified(ok: Boolean) { verified = ok }

    fun isVerified() = verified

    fun markDown(millis: Long = 120_000) {
        downUntil = System.currentTimeMillis() + millis
        verified = false
    }

    fun isDown() = endpoint != null && System.currentTimeMillis() < downUntil
}
