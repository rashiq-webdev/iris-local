package com.jarvis.local

object PcAddress {
    /** The private VPN's name (a duckdns.org host): the only kind of address whose requests are signed by the app
     *  (the PC's VPN listener has no Tailscale identity in front of it). It is accepted only as the address the
     *  owner types in Settings / Setup ("Change PC address"): no link, QR code or server message sets the address. */
    private const val VPN_SUFFIX = ".duckdns.org"

    fun isVpnHost(host: String): Boolean {
        val name = host.lowercase().removeSuffix(".")
        return name.length > VPN_SUFFIX.length && name.endsWith(VPN_SUFFIX)
    }

    /** Whether `url` (the PC address, or a request URL under it) is on the VPN: https/wss and a VPN host. */
    fun isVpnUrl(url: String): Boolean = try {
        val uri = java.net.URI(url)
        uri.scheme in listOf("https", "wss") && uri.host?.let(::isVpnHost) == true
    } catch (_: Exception) { false }

    /** The PC address the PC itself named for its VPN listener (over the authenticated connection), checked like
     *  any address typed by hand; null unless it is a valid VPN address. */
    fun vpnBase(domain: String, port: Int): String? {
        val address = normalize(if (port == 443) domain else "$domain:$port") ?: return null
        return address.takeIf { isVpnUrl(it) }
    }

    /**
     * Whether changing the PC address from `old` to `new` keeps this phone's pairing. It does only between the
     * address the phone is paired through (`from`) and the VPN address that same PC told the phone about over that
     * authenticated connection (`vpn`), in either direction. Any other new address is another PC: the key goes.
     * (Pairing is not possible over the VPN, so without this the phone would lose its key by switching.)
     */
    fun keepsPairing(old: String, new: String, vpn: String, from: String): Boolean =
        vpn.isNotEmpty() && from.isNotEmpty() && vpn != from && isVpnUrl(vpn) &&
            ((old == from && new == vpn) || (old == vpn && new == from))

    private val address = Regex("""(?:https://)?([a-z0-9.-]+)(?::([0-9]+))?/?""")
    private val dnsLabel = Regex("""[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?""")
    private val numericLabel = Regex("""(?:[0-9]+|0x[0-9a-f]+)""")
    private val ipv4Octet = Regex("""(?:0|[1-9][0-9]{0,2})""")

    fun normalize(input: String): String? {
        val value = input.trim()
        if (value.any { it.code > 127 }) return null
        val match = address.matchEntire(value.lowercase()) ?: return null
        val host = match.groupValues[1]
        val dnsName = host.removeSuffix(".")
        val labels = dnsName.split('.')
        if (dnsName.length > 253 || labels.any { !dnsLabel.matches(it) }) return null

        // Browsers interpret hosts ending in a number as IPv4, sometimes using legacy forms.
        if (numericLabel.matches(labels.last())) {
            if (host != dnsName || labels.size != 4 ||
                labels.any { !ipv4Octet.matches(it) || it.toInt() > 255 }
            ) return null
        }

        val portText = match.groups[2]?.value
        val port = portText?.trimStart('0')?.toIntOrNull()
        if (portText != null && (port == null || port !in 1..65535)) return null
        return if (port == null) "https://$host" else "https://$host:$port"
    }
}
