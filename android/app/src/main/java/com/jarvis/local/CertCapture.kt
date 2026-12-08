package com.jarvis.local

import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLException
import javax.net.ssl.X509TrustManager

/**
 * Looks at the certificate a server shows WITHOUT trusting it: the handshake is aborted right after the certificate
 * arrives, so no request, code or key is ever sent. The result is only something to compare with what the owner sees on
 * the PC (or with the QR code's fingerprint); the connection that pairs is a second one, pinned to exactly that certificate.
 */
object CertCapture {
    /** SHA-256 (upper-case hex) of the server's leaf certificate, or null when none was shown. Blocking. */
    fun fetch(host: String, port: Int, timeoutMs: Int = 6_000): String? {
        var seen: String? = null
        val trust = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
                throw CertificateException("not a server")

            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                seen = chain?.firstOrNull()?.let {
                    MessageDigest.getInstance("SHA-256").digest(it.encoded).joinToString("") { b -> "%02X".format(b) }
                }
                throw CertificateException("looked at, not trusted")  // abort: nothing is sent
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
        }
        val context = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }
        java.net.Socket().use { socket ->  // a PLAIN socket underneath: the TLS layer goes on top of it once
            socket.soTimeout = timeoutMs
            socket.connect(java.net.InetSocketAddress(host, port), timeoutMs)
            val tls = (context.socketFactory.createSocket(socket, host, port, true)) as javax.net.ssl.SSLSocket
            try {
                tls.startHandshake()
            } catch (_: SSLException) {
                // expected: the trust manager aborts after taking the fingerprint
            }
        }
        return seen
    }
}
