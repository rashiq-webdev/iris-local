package com.jarvis.local

internal object AndroidUpdates {
    private const val RELEASES = "https://github.com/rashiq-webdev/jarvis/releases"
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
        if (!name.endsWith(".apk") || !url.startsWith("$RELEASES/download/")) return null
        val size = asset["size"]
        if (size !is Int && size !is Long) return null
        val bytes = (size as Number).toLong()
        val digest = asset["digest"] as? String ?: return null
        if (bytes < 0 || !digestPattern.matches(digest)) return null
        return Apk(bytes, digest.removePrefix("sha256:").lowercase())
    }
}
