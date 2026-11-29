package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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
}
