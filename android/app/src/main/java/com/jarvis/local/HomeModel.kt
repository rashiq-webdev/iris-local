package com.jarvis.local

import org.json.JSONObject

internal sealed interface HomeState {
    data object Loading : HomeState
    enum class Failed(val label: String) : HomeState {
        UNREACHABLE("PC unreachable"),
        REJECTED("PC rejected the status request"),
        INVALID_STATUS("PC returned invalid status"),
    }

    data class Ready(
        val busy: Boolean,
        val request: String?,
        val paused: Boolean,
        val permissionMode: String?,
        val cloudOn: Boolean,
        val cloudLabel: String?,
        val pending: HomeApproval?,
        val lastReply: String?,
    ) : HomeState
}

internal data class HomeApproval(val id: String, val summary: String?)

/**
 * Parse the response to `GET /api/v1/status` with no request body.
 * Map transport failures and unsuccessful HTTP responses to [HomeState.Failed].
 * Send approval decisions to `POST /api/v1/approve` with `{"id": id, "allow": allow}`.
 * The host handles Talk, Ask, PC screen and Pause/Resume.
 */
internal fun parseHomeStatus(json: JSONObject): HomeState {
    if (json.has("error")) return HomeState.Failed.REJECTED
    val busy = json.opt("busy") as? Boolean ?: return HomeState.Failed.INVALID_STATUS
    val paused = json.opt("paused") as? Boolean ?: return HomeState.Failed.INVALID_STATUS
    val cloud = json.optJSONObject("cloud")
    val pending = json.optJSONObject("pending")
    val id = pending?.opt("id") as? String
    return HomeState.Ready(
        busy = busy,
        request = if (busy) json.displayText("request") else null,
        paused = paused,
        permissionMode = json.displayText("mode"),
        cloudOn = cloud?.opt("on") == true,
        cloudLabel = cloud?.displayText("label"),
        pending = id?.takeIf { it.isNotBlank() }?.let { HomeApproval(it, pending?.displayText("summary")) },
        lastReply = json.displayText("last_reply"),
    )
}

private fun JSONObject.displayText(name: String): String? =
    (opt(name) as? String)?.let(::redactHomeText)?.trim()?.takeIf { it.isNotEmpty() }

private fun redactHomeText(text: String): String = text
    .replace(homeCredentials, "[redacted credential]")
    .replace(homePaths, "[redacted path]")

private val homePaths = Regex(
    """(?i)(?:file:/+|[a-z]:[\\\/]|\\\\|(?<![\w:/])/(?!/))\S[^\r\n]*""",
)

private val homeCredentials = Regex(
    """(?i)\b(?:bearer\s+|(?:api[ _-]?key|device[ _-]?key|password|secret|token|authorization)\b["']?\s*[:=]\s*|sk-[a-z0-9_-]+|gsk_[a-z0-9_-]+)[^\r\n]*""",
)
