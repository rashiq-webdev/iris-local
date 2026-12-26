package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject

/** GitHub's answer: one release ("latest") or a list of them. */
internal fun updateReleases(body: String): List<Map<String, Any?>> {
    if (!body.trimStart().startsWith("[")) return listOf(JSONObject(body).toUpdateMetadata())
    val list = JSONArray(body)
    return (0 until list.length()).mapNotNull { list.optJSONObject(it)?.toUpdateMetadata() }
}

internal fun JSONObject.toUpdateMetadata(): Map<String, Any?> {
    val assets = opt("assets")
    return mapOf(
        "tag_name" to opt("tag_name"),
        "draft" to opt("draft"),
        "prerelease" to opt("prerelease"),
        "assets" to if (assets is JSONArray) {
            List(assets.length()) { index ->
                assets.optJSONObject(index)?.let { asset ->
                    mapOf(
                        "name" to asset.opt("name"),
                        "browser_download_url" to asset.opt("browser_download_url"),
                        "size" to asset.opt("size"),
                        "digest" to asset.opt("digest"),
                    )
                }
            }
        } else assets,
    )
}
