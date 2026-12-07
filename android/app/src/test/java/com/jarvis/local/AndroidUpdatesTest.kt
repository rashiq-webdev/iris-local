package com.jarvis.local

import com.jarvis.local.AndroidUpdates.Result
import org.junit.Assert.assertEquals
import org.junit.Test

class AndroidUpdatesTest {
    private val releases = "https://github.com/rashiq-webdev/iris-local/releases"
    private val legacyReleases = "https://github.com/rashiq-webdev/jarvis/releases"
    private val hex = "AB".repeat(32)

    @Test
    fun newerReleaseUsesNumericVersionAndReportsApkMetadata() {
        assertEquals(
            Result.Available(
                "2.10.0",
                "$releases/tag/v2.10.0",
                AndroidUpdates.Apk(5_000_000_000L, hex.lowercase()),
            ),
            AndroidUpdates.evaluate("2.9.0", 200, release("v2.10.0")),
        )
    }

    @Test
    fun sameAndOlderReleasesAreUpToDate() {
        for (tag in listOf("v2.9.0", "v2.8.99")) {
            assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 200, release(tag)))
        }
    }

    @Test
    fun noPublishedReleaseIsUpToDate() {
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 404, null))
    }

    @Test
    fun foreignApkAndForeignReleasePageAreIgnored() {
        val metadata = release("v2.10.0", "https://example.org/jarvis.apk") +
            ("html_url" to "https://example.org/release")
        assertEquals(
            Result.Available("2.10.0", "$releases/tag/v2.10.0", null),
            AndroidUpdates.evaluate("2.9.0", 200, metadata),
        )
    }

    @Test
    fun apkUrlFromTheLegacyRepositoryNameIsStillTrusted() {
        val metadata = release("v2.10.0", "$legacyReleases/download/v2.10.0/jarvis.apk")
        assertEquals(
            Result.Available("2.10.0", "$releases/tag/v2.10.0", AndroidUpdates.Apk(5_000_000_000L, hex.lowercase())),
            AndroidUpdates.evaluate("2.9.0", 200, metadata),
        )
    }

    @Test
    fun onlyApiGithubRedirectsAreFollowed() {
        assertEquals(true, AndroidUpdates.isTrustedRedirect("https://api.github.com/repositories/1/releases/latest"))
        assertEquals(false, AndroidUpdates.isTrustedRedirect("http://api.github.com/repositories/1"))
        assertEquals(false, AndroidUpdates.isTrustedRedirect("https://example.org/releases/latest"))
        assertEquals(false, AndroidUpdates.isTrustedRedirect("https://api.github.com.evil.example/x"))
        assertEquals(false, AndroidUpdates.isTrustedRedirect(null))
    }

    @Test
    fun prereleaseTagAndFlagAreIgnored() {
        assertEquals(
            Result.UpToDate,
            AndroidUpdates.evaluate("2.9.0", 200, release("v3.0.0-rc.1")),
        )
        val flagged = release("v3.0.0") + ("prerelease" to true)
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 200, flagged))
    }

    private fun release(tag: String, url: String = "$releases/download/$tag/jarvis.apk") = mapOf(
        "tag_name" to tag,
        "assets" to listOf(
            mapOf(
                "name" to "jarvis.apk",
                "browser_download_url" to url,
                "size" to 5_000_000_000L,
                "digest" to "sha256:$hex",
            ),
        ),
    )
}
