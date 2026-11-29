package com.jarvis.local

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The app's window gives its JarvisApp / JarvisPhone bridges (ask, keys, contacts, phone control) to every page it
 * shows, so it may only show the PC's pages and its own (Jarvis 2.0 milestone 2.8, finding M20).
 */
class TrustedPageTest {
    private val pc = Jarvis.base

    @Test
    fun thePcAndTheAppsOwnPagesAreTrusted() {
        assertTrue(Jarvis.trustedPage("file:///android_asset/offline.html"))
        if (pc.isNotEmpty()) {
            for (url in listOf(pc, "$pc/", "$pc?app=1", "$pc/?app=1", "$pc/app/login")) {
                assertTrue(url, Jarvis.trustedPage(url))
            }
        } else {
            for (url in listOf("/", "?app=1", "/app/login")) {
                assertFalse(url, Jarvis.trustedPage(url))
            }
        }
    }

    @Test
    fun anythingElseIsNot() {
        val other = if (pc == "https://example.com") "https://example.org" else "https://example.com"
        for (url in listOf(
            null, "", "$other/", "$other/?u=$pc",
            "$pc.evil.example/",                      // a look-alike host that starts with the PC's name
            pc.replace("https://", "http://"),        // not over HTTPS
            "${pc}@evil.example/",                    // user-info trick
            "file:///sdcard/Download/page.html",      // a downloaded file, not the app's own asset
            "javascript:alert(1)", "data:text/html,<script>JarvisPhone.ask('x')</script>",
        )) assertFalse(url.toString(), Jarvis.trustedPage(url))
    }
}
