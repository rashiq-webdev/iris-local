package com.jarvis.local

object PcAddress {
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
