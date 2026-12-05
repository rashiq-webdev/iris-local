package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class LanWebTest {
    private val origin = "http://127.0.0.1:41234"

    @Test fun theWindowTrustsExactlyTheProxysOrigin() {
        for (url in listOf(origin, "$origin/", "$origin/screen?x=1", "$origin?a=1", "$origin/__start/abc")) {
            assertTrue(url, LanWeb.owns(origin, url))
        }
    }

    @Test fun noOtherLoopbackNameOrPortIsTrusted() {
        val others = listOf(
            "http://127.0.0.1:41235/", "http://127.0.0.1:4123/", "http://127.0.0.1:412345/", "$origin.evil.com/",
            "http://127.0.0.1:41234@evil.com/", "http://localhost:41234/", "http://[::1]:41234/", "https://127.0.0.1:41234/",
            "http://127.0.0.1/", "http://evil.com/http://127.0.0.1:41234/", "", "file:///android_asset/offline.html",
            "javascript:alert(1)", "$origin\\evil", "${origin}x",
        )
        for (url in others) assertFalse(url, LanWeb.owns(origin, url))
        assertFalse(LanWeb.owns(null, origin))
        assertFalse(LanWeb.owns(origin, null))
    }

    @Test fun onlyALoopbackOriginCanEverBeTheProxys() {
        assertFalse(LanWeb.owns("https://192.168.1.6:8766", "https://192.168.1.6:8766/"))
        assertFalse(LanWeb.owns("http://evil.com:80", "http://evil.com:80/"))
    }

    @Test fun nothingIsTrustedWhileNoProxyRuns() {
        assertFalse(LanWeb.owns(origin))
    }

    @Test fun afterAFailureTheHomeRouteStaysOffForAWhileThenComesBack() {
        assertFalse(LanWeb.disabled(0L))
        LanWeb.disableFor(60_000)
        try {
            assertTrue(LanWeb.disabled())
            assertFalse(LanWeb.disabled(System.currentTimeMillis() + 120_000))  // and comes back later
        } finally {
            LanWeb.disableFor(-1_000_000)
        }
    }

    @Test fun spoofedSpellingsOfLoopbackAreNotTheProxy() {
        val spoofs = listOf(
            "HTTP://127.0.0.1:41234/", "http://127.1:41234/", "http://127.0.0.1.:41234/", "http://0.0.0.0:41234/",
            "http://2130706433:41234/", "http://0x7f000001:41234/", "http://127.0.0.1:41234%2f@evil.com/",
            "http://127.0.0.1:%34%31234/", "http://[::ffff:127.0.0.1]:41234/",
            "http://localhost.:41234/", "http://127.0.0.1:41234\\@evil.com/", "http://127.0.0.1:41234 /",
            "data:text/html,x", "about:blank", "blob:http://127.0.0.1:41234/x", "view-source:http://127.0.0.1:41234/",
        )
        for (url in spoofs) assertFalse(url, LanWeb.owns(origin, url))
    }

    // The only cleartext the app allows is the window's own loopback proxy.
    private fun source(path: String): String {
        var folder: File? = File("").absoluteFile
        while (folder != null) {
            val file = File(folder, path)
            if (file.isFile) return file.readText()
            folder = folder.parentFile
        }
        error("$path not found")
    }

    @Test fun cleartextIsAllowedOnlyForLoopbackAndIsNotForTheRestOfTheApp() {
        val config = source("src/main/res/xml/network_security_config.xml")
        assertTrue(Regex("""<base-config\s+cleartextTrafficPermitted="false"""").containsMatchIn(config))
        val domains = Regex("""<domain[^>]*>([^<]+)</domain>""").findAll(config).map { it.groupValues[1].trim() }.toList()
        assertEquals(listOf("127.0.0.1"), domains)
        assertTrue("""includeSubdomains="false"""" in config)
        val manifest = source("src/main/AndroidManifest.xml")
        assertTrue("""android:networkSecurityConfig="@xml/network_security_config"""" in manifest)
        assertTrue("""android:usesCleartextTraffic="false"""" in manifest)
    }
}
