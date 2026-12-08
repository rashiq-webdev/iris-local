package com.jarvis.local

import java.net.URI
import java.net.URLDecoder

/**
 * A pairing link from a QR code Iris Desktop shows: jarvis-connect://pair?v=1&s=<secret>&pc=<name> (Jarvis Connect C2), or
 * the v=2 form that also carries where to pair and which certificate to expect:
 * jarvis-connect://pair?v=2&s=<secret>&pc=<name>&fp=<sha256 of the PC's home-network certificate>&a=<host:port>...
 * (s is missing in the address QR codes of the Phone addresses list, where the 6-digit code is typed afterwards).
 *
 * Anything can open a deep link on the phone, so it is checked strictly here and the owner confirms before anything is
 * paired or any address is used (the dialog shows the PC name, the addresses and the check code). A v=1 link carries no
 * address: its secret is redeemed only at the app's own server (Jarvis.base). A v=2 link names the addresses it can pair at,
 * and the fingerprint scanned from the owner's own screen is what the phone then pins there: the out-of-band anchor.
 * The app learns everything else (other addresses, the VPN name) later over its authenticated connection.
 */
data class PairLink(
    val secret: String,
    val pc: String,
    /** v=2: SHA-256 (upper-case hex) of the certificate at [addresses]; "" for a v=1 link. */
    val fingerprint: String = "",
    /** v=2: "host:port" entries (at most 4); empty for a v=1 link. */
    val addresses: List<String> = emptyList(),
) {
    val isV2 get() = addresses.isNotEmpty()

    companion object {
        private val SECRET = Regex("^[A-Za-z0-9_-]{20,64}$")
        private val FINGERPRINT = Regex("^[0-9A-Fa-f]{64}$")

        fun parse(link: String?): PairLink? {
            if (link == null || link.length > 600) return null
            val uri = try { URI(link) } catch (_: Exception) { return null }
            if (uri.scheme != "jarvis-connect" || uri.host != "pair") return null
            val pairs = (uri.rawQuery ?: return null).split("&").mapNotNull { part ->
                val pieces = part.split("=", limit = 2)
                if (pieces.size != 2) null else try {
                    URLDecoder.decode(pieces[0], "UTF-8") to URLDecoder.decode(pieces[1], "UTF-8")
                } catch (_: Exception) { null }
            }
            val query = pairs.toMap()
            val pc = (query["pc"] ?: "").filter { it.isLetterOrDigit() || it in " -_." }.take(40).ifBlank { "your PC" }
            return when (query["v"]) {
                "1" -> {
                    val secret = query["s"]?.takeIf { SECRET.matches(it) } ?: return null
                    PairLink(secret, pc)  // extra fields (an address, a certificate) are ignored in v=1
                }
                "2" -> {
                    // A field given twice is ambiguous (the first and the last copy could be read differently): refuse.
                    if (listOf("v", "s", "fp", "pc").any { key -> pairs.count { it.first == key } > 1 }) return null
                    val secret = if (query.containsKey("s")) query["s"]?.takeIf { SECRET.matches(it) } ?: return null else ""
                    // No fp: a link for an address with a normal certificate (Tailscale, a custom name). No secret, one host NAME,
                    // port optional; the system store checks the certificate there, as it does for a typed address.
                    val caOnly = !query.containsKey("fp")
                    if (caOnly && (secret.isNotEmpty() || pairs.count { it.first == "a" } != 1)) return null
                    val fingerprint = if (caOnly) "" else query["fp"]?.takeIf { FINGERPRINT.matches(it) }?.uppercase() ?: return null
                    val addresses = pairs.filter { it.first == "a" }.map { entry -> pairAddress(entry.second, caOnly) ?: return null }
                    if (addresses.isEmpty() || addresses.size > 4 || addresses.toSet().size != addresses.size) return null
                    PairLink(secret, pc, fingerprint, addresses)
                }
                else -> null
            }
        }

        /** "host:port" from a QR code, as an https address: a home-network or tunnel IPv4 literal (never loopback, link-local
         *  or a public number) or a plain host name, with a port. Null for anything else. */
        fun pairAddress(text: String, caOnly: Boolean = false): String? {
            val address = PcAddress.normalize(text) ?: return null
            val (host, port) = PcAddress.hostAndPort(address) ?: return null
            if (host.isEmpty() || port !in 1..65535) return null
            if (!caOnly && !text.contains(":")) return null  // a pinned address always spells its port out
            val numbers = host.split(".")
            if (caOnly && numbers.last().toIntOrNull() != null) return null  // a normal certificate is for a name, not a number
            if (numbers.size == 4 && numbers.all { it.toIntOrNull() != null }) {
                val first = numbers[0].toInt(); val second = numbers[1].toInt()
                val cgnat = first == 100 && second in 64..127  // Tailscale / carrier-grade NAT range
                if (!privateIpv4(host) && !cgnat) return null
            }
            return address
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
