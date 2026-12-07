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
    const val LATEST_URL = "https://api.github.com/repos/rashiq-webdev/iris-local/releases/latest"
    private const val MAX_REDIRECTS = 3

    /** A redirect is followed only if it stays on https://api.github.com/ (the rename redirect does). */
    fun isTrustedRedirect(location: String?): Boolean =
        location != null && location.startsWith("https://api.github.com/")

    /**
     * Opens the latest-release endpoint and follows GitHub's rename redirect (301/302/307/308) by hand, because
     * automatic redirects stay off. Returns the final connection; the caller reads and disconnects it.
     */
    fun openLatest(userAgent: String): HttpURLConnection {
        var target = LATEST_URL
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
    private val tagPattern = Regex("v[0-9]+\\.[0-9]+\\.[0-9]+")
    private val versionPattern = Regex("[0-9]+\\.[0-9]+\\.[0-9]+")
    private val digestPattern = Regex("sha256:[0-9a-fA-F]{64}")

    sealed interface Result {
        data object UpToDate : Result
        data object Failed : Result
        data class Available(val version: String, val releaseUrl: String, val apk: Apk?) : Result
    }

    data class Apk(val sizeBytes: Long, val sha256: String)

    fun evaluate(installedVersion: String, status: Int, release: Map<String, Any?>?): Result {
        if (status == 404) return Result.UpToDate
        if (status != 200 || release == null) return Result.Failed
        if (release["draft"] == true || release["prerelease"] == true) return Result.UpToDate

        val tag = release["tag_name"] as? String ?: return Result.Failed
        if (!tagPattern.matches(tag)) return Result.UpToDate
        val latest = tag.removePrefix("v")
        val installed = installedVersion.removePrefix("v")
        if (!versionPattern.matches(installed)) return Result.Failed
        if (compareVersions(latest, installed) <= 0) return Result.UpToDate

        val assets = (release["assets"] ?: emptyList<Any?>()) as? List<*> ?: return Result.Failed
        val apk = assets.firstNotNullOfOrNull(::parseApk)
        return Result.Available(latest, "$RELEASES/tag/$tag", apk)
    }

    private fun compareVersions(left: String, right: String): Int {
        val leftParts = left.split('.')
        val rightParts = right.split('.')
        for (index in leftParts.indices) {
            val a = leftParts[index].trimStart('0')
            val b = rightParts[index].trimStart('0')
            val lengthOrder = a.length.compareTo(b.length)
            if (lengthOrder != 0) return lengthOrder
            val digitOrder = a.compareTo(b)
            if (digitOrder != 0) return digitOrder
        }
        return 0
    }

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
