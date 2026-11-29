package com.jarvis.local

import java.net.URI
import java.net.URLDecoder

/**
 * A pairing link from the QR code Jarvis Desktop shows: jarvis-connect://pair?v=1&s=<secret>&pc=<name>
 * (Jarvis Connect C2).
 *
 * Anything can open a deep link on the phone, so it is checked strictly here, the owner confirms before pairing,
 * and the link carries no address: the secret is redeemed only at the app's own server (Jarvis.base). The app learns
 * the PC's home-network details later, over its authenticated connection (/app/connect-info), never from a link.
 */
data class PairLink(val secret: String, val pc: String) {
    companion object {
        private val SECRET = Regex("^[A-Za-z0-9_-]{20,64}$")

        fun parse(link: String?): PairLink? {
            if (link == null || link.length > 600) return null
            val uri = try { URI(link) } catch (_: Exception) { return null }
            if (uri.scheme != "jarvis-connect" || uri.host != "pair") return null
            val query = (uri.rawQuery ?: return null).split("&").mapNotNull { part ->
                val pieces = part.split("=", limit = 2)
                if (pieces.size != 2) null else try {
                    URLDecoder.decode(pieces[0], "UTF-8") to URLDecoder.decode(pieces[1], "UTF-8")
                } catch (_: Exception) { null }
            }.toMap()
            if (query["v"] != "1") return null
            val secret = query["s"]?.takeIf { SECRET.matches(it) } ?: return null
            val pc = (query["pc"] ?: "").filter { it.isLetterOrDigit() || it in " -_." }.take(40).ifBlank { "your PC" }
            return PairLink(secret, pc)
        }

        /** A home-network IPv4 literal (10/8, 172.16/12, 192.168/16): never a name that DNS could redirect. */
        fun privateIpv4(text: String): Boolean {
            val parts = text.split(".")
            if (parts.size != 4) return false
            val n = parts.map { part -> part.toIntOrNull()?.takeIf { it in 0..255 && part == it.toString() } ?: return false }
            return n[0] == 10 || (n[0] == 172 && n[1] in 16..31) || (n[0] == 192 && n[1] == 168)
        }
    }
}
