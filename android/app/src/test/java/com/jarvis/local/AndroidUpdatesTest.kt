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
            AndroidUpdates.evaluate("2.9.0", 200, listOf(release("v2.10.0"))),
        )
    }

    @Test
    fun sameAndOlderReleasesAreUpToDate() {
        for (tag in listOf("v2.9.0", "v2.8.99")) {
            assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 200, listOf(release(tag))))
        }
    }

    @Test
    fun noPublishedReleaseIsUpToDate() {
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 404, null))
    }

    @Test
    fun aBetaIsOfferedNewerBetasAndTheFinishedRelease() {
        val order = listOf("2.0.0-beta.4", "2.0.0-beta.4.1", "2.0.0-beta.5", "2.0.0-beta.10", "2.0.0", "2.0.1-beta.1", "2.0.1")
        val listed = order.map { release("v$it") + ("prerelease" to ("beta" in it)) }.shuffled(java.util.Random(1))
        for ((index, installed) in order.withIndex()) {
            for ((other, version) in order.withIndex()) {
                val offered = AndroidUpdates.evaluate(installed, 200, listOf(release("v$version") + ("prerelease" to ("beta" in version))))
                val expected = other > index && ("beta" in installed || "beta" !in version)
                assertEquals("$installed offered $version", expected, offered is Result.Available)
            }
        }
        assertEquals("2.0.1", (AndroidUpdates.evaluate("2.0.0-beta.4", 200, listed) as Result.Available).version)
        assertEquals("2.0.0-beta.5",
            (AndroidUpdates.evaluate("2.0.0-beta.4", 200, listed.filter { it["tag_name"] in setOf("v2.0.0-beta.4.1", "v2.0.0-beta.5") }) as Result.Available).version)
    }

    @Test
    fun aPlainNumberMarkedAsAPreReleaseIsNotOffered() {
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.0.0-beta.5", 200, listOf(release("v2.1.0") + ("prerelease" to true))))
    }

    @Test
    fun aReleaseWithoutTheAppOrADraftIsNotOffered() {
        val windowsOnly = release("v2.0.0-beta.4.1") + ("assets" to emptyList<Any?>())
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.0.0-beta.4", 200, listOf(windowsOnly)))
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.0.0-beta.4", 200, listOf(release("v2.0.0-beta.5") + ("draft" to true))))
        assertEquals("2.0.0-beta.4.1",
            (AndroidUpdates.evaluate("2.0.0-beta.4", 200, listOf(release("v2.0.0-beta.5") + ("draft" to true), release("v2.0.0-beta.4.1"))) as Result.Available).version)
    }

    @Test
    fun aBetaReadsTheListAndAFinishedReleaseTheLatest() {
        assertEquals(AndroidUpdates.LATEST_URL, AndroidUpdates.urlFor("2.0.0"))
        assertEquals("https://api.github.com/repos/rashiq-webdev/iris-local/releases?per_page=30", AndroidUpdates.urlFor("2.0.0-beta.4"))
        assertEquals(listOf("v2.0.0-beta.5", "v2.0.0-beta.4"),
            updateReleases("""[{"tag_name":"v2.0.0-beta.5","prerelease":true,"assets":[]},{"tag_name":"v2.0.0-beta.4"}]""").map { it["tag_name"] })
        assertEquals("v2.0.0", updateReleases("""{"tag_name":"v2.0.0"}""").single()["tag_name"])
    }

    @Test
    fun foreignApkAndForeignReleasePageAreIgnored() {
        val metadata = release("v2.10.0", "https://example.org/jarvis.apk") +
            ("html_url" to "https://example.org/release")
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 200, listOf(metadata)))
        val foreignPage = release("v2.10.0") + ("html_url" to "https://example.org/release")
        assertEquals("$releases/tag/v2.10.0", (AndroidUpdates.evaluate("2.9.0", 200, listOf(foreignPage)) as Result.Available).releaseUrl)
    }

    @Test
    fun apkUrlFromTheLegacyRepositoryNameIsStillTrusted() {
        val metadata = release("v2.10.0", "$legacyReleases/download/v2.10.0/jarvis.apk")
        assertEquals(
            Result.Available("2.10.0", "$releases/tag/v2.10.0", AndroidUpdates.Apk(5_000_000_000L, hex.lowercase())),
            AndroidUpdates.evaluate("2.9.0", 200, listOf(metadata)),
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
            AndroidUpdates.evaluate("2.9.0", 200, listOf(release("v3.0.0-rc.1"))),
        )
        val flagged = release("v3.0.0") + ("prerelease" to true)
        assertEquals(Result.UpToDate, AndroidUpdates.evaluate("2.9.0", 200, listOf(flagged)))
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
