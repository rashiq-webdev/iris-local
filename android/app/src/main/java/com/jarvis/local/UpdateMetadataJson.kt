package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject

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
