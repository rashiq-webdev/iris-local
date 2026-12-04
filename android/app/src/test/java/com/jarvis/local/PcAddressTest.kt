package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PcAddressTest {
    @Test
    fun normalizesHttpsAddresses() {
        val examples = mapOf(
            "pc" to "https://pc",
            "  My-PC.Your-Tailnet.TS.NET  " to "https://my-pc.your-tailnet.ts.net",
            "pc:1" to "https://pc:1",
            "pc:65535" to "https://pc:65535",
            "https://PC" to "https://pc",
            "https://PC/" to "https://pc",
            "HTTPS://PC:00443/" to "https://pc:443",
            "192.168.0.255" to "https://192.168.0.255",
            "https://127.0.0.1:8443/" to "https://127.0.0.1:8443",
        )
        for ((input, expected) in examples) {
            assertEquals(input, expected, PcAddress.normalize(input))
        }
    }

    @Test
    fun refusesAddressesOutsideTheSupportedFormat() {
        val examples = listOf(
            "", "  ", "https://", "https:/// ", ":443", "https://:443/",
            "http://pc", "ftp://pc", "wss://pc", "file:///android_asset/page.html",
            "user@pc", "https://user:pass@pc", "pc/path", "https://pc//",
            "https://pc/?q=1", "pc?", "https://pc/#fragment", "pc#",
            "my pc", "https://pc :443", "https://pc\t/",
            "pc:0", "pc:-1", "pc:65536", "pc:999999999999", "pc:", "pc:https",
            "pc:+443", "[::1]", "https://[::1]:443", "bad..host", "-bad.host",
            "256.0.0.1", "127.1", "127.0.0.01", "0x7f000001", "pc%2fexample",
            "https://pc\\evil.example",
        )
        for (input in examples) assertNull(input, PcAddress.normalize(input))
    }

    @Test
    fun acceptsTheVpnNameTypedInSettings() {
        val examples = mapOf(
            "rashiq-jarvis.duckdns.org" to "https://rashiq-jarvis.duckdns.org",
            "  Rashiq-Jarvis.DuckDNS.org  " to "https://rashiq-jarvis.duckdns.org",
            "https://my-pc.duckdns.org/" to "https://my-pc.duckdns.org",
            "my-pc.duckdns.org:8443" to "https://my-pc.duckdns.org:8443",
        )
        for ((input, expected) in examples) assertEquals(input, expected, PcAddress.normalize(input))
    }

    @Test
    fun theVpnNameKeepsEveryOtherRule() {
        val examples = listOf(
            "http://my-pc.duckdns.org", "https://user:pass@my-pc.duckdns.org", "my-pc.duckdns.org/path",
            "my-pc.duckdns.org?x=1", "https://my-pc.duckdns.org/#f", "my-pc.duckdns.org:0", "my-pc.duckdns.org:65536",
            "bad..duckdns.org", "-bad.duckdns.org", "my pc.duckdns.org", "my-pc.duckdns.org\\evil", "wss://my-pc.duckdns.org",
            "my-pc.duckdns.org.evil.example\u0000", "my-pc.d\u00fckdns.org",
        )
        for (input in examples) assertNull(input, PcAddress.normalize(input))
    }

    @Test
    fun onlyDuckdnsHostsAreSignedAsTheVpn() {
        for (url in listOf("https://my-pc.duckdns.org", "https://my-pc.duckdns.org/app/login?x=1",
            "https://a.b.duckdns.org:8443/x", "wss://my-pc.duckdns.org/app/mirror", "https://MY-PC.DUCKDNS.ORG")) {
            assertTrue(url, PcAddress.isVpnUrl(url))
        }
        for (url in listOf("https://duckdns.org", "https://my-pc.your-tailnet.ts.net", "https://pc", "https://192.168.1.5:8766",
            "http://my-pc.duckdns.org", "https://my-pc.duckdns.org.evil.example", "https://evil.example/my-pc.duckdns.org",
            "https://evil.example?x=.duckdns.org", "https://notduckdns.org", "https://my-pc.duckdns.org@evil.example",
            "", "not a url")) {
            assertFalse(url, PcAddress.isVpnUrl(url))
        }
    }

    @Test
    fun theVpnAddressTheServerNamesIsCheckedLikeOneTypedByHand() {
        assertEquals("https://my-pc.duckdns.org", PcAddress.vpnBase("my-pc.duckdns.org", 443))
        assertEquals("https://my-pc.duckdns.org:8443", PcAddress.vpnBase("My-PC.duckdns.org", 8443))
        for ((domain, port) in listOf("evil.example" to 443, "my-pc.duckdns.org/x" to 443, 
            "user@my-pc.duckdns.org" to 443, "my-pc.duckdns.org" to 0, "my-pc.duckdns.org" to 70000, "10.77.0.2" to 443, "" to 443)) {
            assertNull("$domain:$port", PcAddress.vpnBase(domain, port))
        }
    }

    @Test
    fun pairingSurvivesOnlyTheSwitchBetweenThePcAndItsOwnVpnName() {
        val tailnet = "https://pc.tail1234.ts.net"
        val vpn = "https://my-pc.duckdns.org"
        assertTrue(PcAddress.keepsPairing(tailnet, vpn, vpn, tailnet))
        assertTrue(PcAddress.keepsPairing(vpn, tailnet, vpn, tailnet))
        // another PC, a different VPN name, or nothing learned from the PC: the key goes
        assertFalse(PcAddress.keepsPairing(tailnet, "https://other.duckdns.org", vpn, tailnet))
        assertFalse(PcAddress.keepsPairing(tailnet, "https://evil.example", vpn, tailnet))
        assertFalse(PcAddress.keepsPairing("https://another.ts.net", vpn, vpn, tailnet))
        assertFalse(PcAddress.keepsPairing(tailnet, vpn, "", ""))
        assertFalse(PcAddress.keepsPairing(tailnet, vpn, vpn, ""))
        assertFalse(PcAddress.keepsPairing(tailnet, vpn, "", tailnet))
        assertFalse(PcAddress.keepsPairing(tailnet, tailnet, tailnet, tailnet))
        assertFalse(PcAddress.keepsPairing("", vpn, vpn, tailnet))
        assertFalse(PcAddress.keepsPairing(tailnet, "https://evil.example", "https://evil.example", tailnet))
    }
}
