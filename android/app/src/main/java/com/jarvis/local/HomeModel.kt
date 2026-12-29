package com.jarvis.local

import org.json.JSONObject

internal sealed interface HomeState {
    data object Loading : HomeState
    /** [title] says what is wrong in a few words; [label] says what to do about it. Plain words: no "status request". */
    enum class Failed(val title: String, val label: String) : HomeState {
        UNREACHABLE("Can't reach your PC right now.",
            "Check that your PC is on and awake, and that this phone has internet. This phone keeps trying."),
        REJECTED("Your PC had a problem answering.",
            "Tap Retry now. If it keeps happening, restart Iris on your PC."),
        NOT_ACCEPTED("Your PC no longer accepts this phone.",
            "Your PC doesn't accept this phone any more. Pair it again: Devices, then Add PC."),
        INVALID_STATUS("Your PC sent an answer this app can't read.",
            "The phone app and Iris on your PC may be different versions. Update both, then tap Retry now."),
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

/** [summary]: the whole text of what Iris wants to do, never shortened: the owner decides on exactly this. */
internal data class HomeApproval(val id: String, val summary: String?) {
    val title: String get() = summary?.lineSequence()?.first()?.trim() ?: "Iris needs your permission to continue."
    val details: String? get() = summary?.lineSequence()?.drop(1)?.joinToString("\n")?.trim()?.takeIf { it.isNotEmpty() }
}

/** The one thing Home offers when the PC is not answering, so no state is a dead end. */
internal enum class HomeNext(val button: String?) {
    NONE(null),
    PAIR("Pair with your PC"),
    PAIR_AGAIN("Open Devices to pair again"),
    RETRY("Retry now"),
}

/** [paired]: this phone holds a key for a PC. Not paired always offers pairing; Loading and Ready need no button; every failure gets one. */
internal fun homeNext(state: HomeState, paired: Boolean): HomeNext = when {
    !paired -> HomeNext.PAIR
    state is HomeState.Ready || state == HomeState.Loading -> HomeNext.NONE
    state == HomeState.Failed.NOT_ACCEPTED -> HomeNext.PAIR_AGAIN
    else -> HomeNext.RETRY
}

/**
 * The line under the Approve and Deny buttons. [sentAllow] is the answer just tapped (null: none yet); [timedOut] is true
 * when the request is still on screen well after the tap, so the answer may not have arrived. It never claims the PC got it.
 */
internal fun approvalNote(sentAllow: Boolean?, timedOut: Boolean): String? = when {
    timedOut -> "This request is still waiting. Your answer may not have reached your PC. Tap Approve or Deny again."
    sentAllow == true -> "Sending your approval to your PC…"
    sentAllow == false -> "Sending your answer to your PC…"
    else -> null
}

/** Shown when the PC did not confirm an Approve or Deny (no reply, or an error reply: it claims neither). */
internal const val APPROVAL_NOT_SENT = "Your PC didn't confirm your answer. If the request is still shown, tap Approve or Deny again."

/**
 * What "Retry now" reports a few seconds later. The route alone is not enough: a remembered route can be fine while the
 * PC still fails to answer, and the message must not say "Connected" next to a card that says it is not.
 */
internal fun retryResult(home: HomeState, route: RoutePlan.Status?): String = when {
    route == null -> "Could not check the connection."
    !route.ok -> "Still can't reach your PC. ${route.detail}"
    home is HomeState.Failed -> home.title
    home == HomeState.Loading -> "Still checking your PC\u2026"
    else -> "Connected: ${route.label}."
}

/** What an unsuccessful answer to the status request means. 401: the phone was removed on the PC, its key expired, or its
 *  Tailscale account changed; pairing again says which. */
internal fun homeFailure(status: Int): HomeState.Failed =
    if (status == 401) HomeState.Failed.NOT_ACCEPTED else HomeState.Failed.REJECTED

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
        pending = id?.takeIf { it.isNotBlank() }?.let { HomeApproval(it, pending?.approvalText("summary")) },
        lastReply = json.displayText("last_reply"),
    )
}

private fun JSONObject.displayText(name: String): String? =
    (opt(name) as? String)?.let(::redactHomeText)?.trim()?.takeIf { it.isNotEmpty() }

/** A file's place stays readable here ("Delete [redacted path]" can't be decided on); only passwords and keys are hidden. */
private fun JSONObject.approvalText(name: String): String? =
    (opt(name) as? String)?.replace(homeCredentials, "[redacted credential]")?.trim()?.takeIf { it.isNotEmpty() }

private fun redactHomeText(text: String): String = text
    .replace(homeCredentials, "[redacted credential]")
    .replace(homePaths, "[redacted path]")

private val homePaths = Regex(
    """(?i)(?:file:/+|[a-z]:[\\\/]|\\\\|(?<![\w:/])/(?!/))\S[^\r\n]*""",
)

private val homeCredentials = Regex(
    """(?i)\b(?:bearer\s+|(?:api[ _-]?key|device[ _-]?key|password|secret|token|authorization)\b["']?\s*[:=]\s*|sk-[a-z0-9_-]+|gsk_[a-z0-9_-]+)[^\r\n]*""",
)
