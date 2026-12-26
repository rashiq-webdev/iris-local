package com.jarvis.local

import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL

internal object AndroidUpdates {
    private const val RELEASES = "https://github.com/rashiq-webdev/iris-local/releases"

    // The repository was renamed from rashiq-webdev/jarvis; GitHub redirects the old name, and releases published
    // before the rename can still carry old-name URLs. Both prefixes are trusted, nothing else.
    private const val LEGACY_RELEASES = "https://github.com/rashiq-webdev/jarvis/releases"
    private val trustedReleases = listOf(RELEASES, LEGACY_RELEASES)
    private const val API = "https://api.github.com/repos/rashiq-webdev/iris-local/releases"
    const val LATEST_URL = "$API/latest"
    private const val ALL_URL = "$API?per_page=30"  // "latest" never names a beta

    /** Where to ask: a beta needs the list, a finished release only the latest finished one. */
    fun urlFor(installedVersion: String) = if ("-beta." in installedVersion) ALL_URL else LATEST_URL
    private const val MAX_REDIRECTS = 3

    /** A redirect is followed only if it stays on https://api.github.com/ (the rename redirect does). */
    fun isTrustedRedirect(location: String?): Boolean =
        location != null && location.startsWith("https://api.github.com/")

    /**
     * Opens the release endpoint for this version and follows GitHub's rename redirect (301/302/307/308) by hand, because
     * automatic redirects stay off. Returns the final connection; the caller reads and disconnects it.
     */
    fun openLatest(userAgent: String, installedVersion: String): HttpURLConnection {
        var target = urlFor(installedVersion)
        var hops = 0
        while (true) {
            val connection = URL(target).openConnection(Proxy.NO_PROXY) as HttpURLConnection
            connection.requestMethod = "GET"
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = 5_000
            connection.readTimeout = 5_000
            connection.setRequestProperty("User-Agent", userAgent)
            val status = connection.responseCode
            if (status !in listOf(301, 302, 307, 308)) return connection
            val location = connection.getHeaderField("Location")
            connection.disconnect()
            if (hops++ >= MAX_REDIRECTS || !isTrustedRedirect(location)) throw java.io.IOException("Untrusted redirect")
            target = location!!
        }
    }

    internal fun isTrustedReleaseUrl(url: String, section: String): Boolean =
        trustedReleases.any { url.startsWith("$it$section") }
    private const val FINISHED = Int.MAX_VALUE
    private val versionPattern = Regex("([0-9]{1,6})\\.([0-9]{1,6})\\.([0-9]{1,6})(?:-beta\\.([0-9]{1,6})(?:\\.([0-9]{1,6}))?)?")
    private val digestPattern = Regex("sha256:[0-9a-fA-F]{64}")

    sealed interface Result {
        data object UpToDate : Result
        data object Failed : Result
        data class Available(val version: String, val releaseUrl: String, val apk: Apk) : Result
    }

    data class Apk(val sizeBytes: Long, val sha256: String)

    /** [releases]: what GitHub listed. A beta is offered newer betas and finished releases, a finished release only finished
     *  ones. Drafts and releases without this app's APK are never offered. */
    fun evaluate(installedVersion: String, status: Int, releases: List<Map<String, Any?>>?): Result {
        if (status == 404) return Result.UpToDate
        if (status != 200 || releases == null) return Result.Failed
        val installed = parseVersion(installedVersion.removePrefix("v")) ?: return Result.Failed
        val newest = releases.mapNotNull { offered(it, installed) }.maxWithOrNull { a, b -> compare(a.first, b.first) }
            ?: return Result.UpToDate
        return newest.second
    }

    private fun offered(release: Map<String, Any?>, installed: List<Int>): Pair<List<Int>, Result.Available>? {
        val tag = release["tag_name"] as? String ?: return null
        val version = tag.takeIf { it.startsWith("v") }?.let { parseVersion(it.substring(1)) } ?: return null
        // The shared rule and its cases: tests/fixtures/update_rule.json. A plain number marked as a pre-release is nobody's update.
        if (release["draft"] == true || (release["prerelease"] == true && !isBeta(version))) return null
        if ((isBeta(version) && !isBeta(installed)) || compare(version, installed) <= 0) return null
        val apk = (release["assets"] as? List<*>)?.firstNotNullOfOrNull(::parseApk) ?: return null
        return version to Result.Available(tag.substring(1), "$RELEASES/tag/$tag", apk)
    }

    /** 2.0.0-beta.4.1 is [2, 0, 0, 4, 1]; a finished 2.0.0 is [2, 0, 0, FINISHED, 0], above each of its betas. */
    private fun parseVersion(text: String): List<Int>? {
        val parts = versionPattern.matchEntire(text)?.groupValues?.drop(1) ?: return null
        return parts.take(3).map { it.toInt() } + (parts[3].toIntOrNull() ?: FINISHED) + (parts[4].toIntOrNull() ?: 0)
    }

    private fun isBeta(version: List<Int>) = version[3] != FINISHED

    private fun compare(left: List<Int>, right: List<Int>): Int =
        left.zip(right).map { (a, b) -> a.compareTo(b) }.firstOrNull { it != 0 } ?: 0

    private fun parseApk(value: Any?): Apk? {
        val asset = value as? Map<*, *> ?: return null
        val name = asset["name"] as? String ?: return null
        val url = asset["browser_download_url"] as? String ?: return null
        if (!name.endsWith(".apk") || !isTrustedReleaseUrl(url, "/download/")) return null
        val size = asset["size"]
        if (size !is Int && size !is Long) return null
        val bytes = (size as Number).toLong()
        val digest = asset["digest"] as? String ?: return null
        if (bytes < 0 || !digestPattern.matches(digest)) return null
        return Apk(bytes, digest.removePrefix("sha256:").lowercase())
    }
}
