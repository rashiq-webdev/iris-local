package com.jarvis.local.companion.access

import com.jarvis.local.Branding

/**
 * Pure models for the outside-the-app entry points: targets, shortcut plan, Quick Settings tile state, widget view.
 * Android types stay out of this file so the logic runs on the JVM.
 */
enum class AccessTarget(val id: String, val label: String, val tab: String?, val needsPc: Boolean = false) {
    ASK("ask", "Ask ${Branding.ASSISTANT}", null),
    VOICE("voice", "Voice", "live"),
    REMOTE("remote", "Remote desktop", "screen"),
    APPROVALS("approvals", "Approvals", null),
    PAUSE("pause", "Pause ${Branding.ASSISTANT} (emergency stop)", null, needsPc = true),  // only ever lowers: stops the PC's work
    PANEL("panel", "Open ${Branding.ASSISTANT} panel", null),
    ENABLE("enable", "Turn on ${Branding.ASSISTANT} Companion", null);

    companion object {
        /** The allowlist: an unknown id is rejected, never interpreted. */
        fun fromId(id: String?): AccessTarget? = values().firstOrNull { it.id == id }
        val STATIC = listOf(ASK, VOICE, REMOTE, APPROVALS, PAUSE)
        /** Targets a user may pin as favorites (Pause stays a separate, clearly labelled static shortcut). */
        val FAVORITABLE = listOf(ASK, VOICE, REMOTE, APPROVALS)
    }
}

object ShortcutPlan {
    const val MAX_DYNAMIC = 4
    const val MIN_PUSH_INTERVAL_MS = 10_000L

    /** Dynamic shortcuts mirroring favorites: none while the companion is off, deduped, known ids only, capped. */
    fun dynamic(enabled: Boolean, favoriteIds: List<String>, platformMax: Int, staticCount: Int = AccessTarget.STATIC.size): List<AccessTarget> {
        if (!enabled) return emptyList()
        val room = (platformMax - staticCount).coerceAtLeast(0)
        return favoriteIds.mapNotNull { AccessTarget.fromId(it) }.filter { it in AccessTarget.FAVORITABLE }
            .distinct().take(minOf(MAX_DYNAMIC, room))
    }

    /** At most one publish per interval; a changed list after the interval goes out on the next change. */
    fun shouldPush(nowMs: Long, lastPushMs: Long, changed: Boolean): Boolean =
        changed && (lastPushMs <= 0L || nowMs - lastPushMs >= MIN_PUSH_INTERVAL_MS || nowMs < lastPushMs)
}

object TileModel {
    enum class State { ACTIVE, INACTIVE }
    enum class Click { OPEN_ENABLE_SCREEN, TOGGLE_ORB }

    data class View(val state: State, val label: String, val subtitle: String, val click: Click)

    /**
     * Companion off -> inactive, tap opens the enable explanation. Overlay permission missing -> inactive, tap opens
     * the same explanation (which asks for the permission). Otherwise the tile mirrors whether the orb is showing.
     */
    fun view(enabled: Boolean, overlayGranted: Boolean, orbVisible: Boolean): View = when {
        !enabled -> View(State.INACTIVE, "${Branding.ASSISTANT} orb", "Tap to set up", Click.OPEN_ENABLE_SCREEN)
        !overlayGranted -> View(State.INACTIVE, "${Branding.ASSISTANT} orb", "Needs permission", Click.OPEN_ENABLE_SCREEN)
        orbVisible -> View(State.ACTIVE, "${Branding.ASSISTANT} orb", "Showing", Click.TOGGLE_ORB)
        else -> View(State.INACTIVE, "${Branding.ASSISTANT} orb", "Hidden", Click.TOGGLE_ORB)
    }
}

object WidgetModel {
    enum class Size(val buttons: Int) { SMALL(3), WIDE(4) }
    data class Button(val target: AccessTarget, val label: String)
    data class View(val enabled: Boolean, val unreadText: String, val caption: String, val buttons: List<Button>)

    fun unreadText(unread: Int): String = when {
        unread <= 0 -> "0"
        unread > 99 -> "99+"
        else -> unread.toString()
    }

    /** Favorites first, then defaults, deduped, up to the size's button count. Off: no buttons, one enable tap. */
    fun view(enabled: Boolean, unread: Int, favoriteIds: List<String>, size: Size): View {
        if (!enabled) return View(false, "", "${Branding.ASSISTANT} Companion is off. Tap to set up.", emptyList())
        val chosen = (favoriteIds.mapNotNull { AccessTarget.fromId(it) }.filter { it in AccessTarget.FAVORITABLE } +
            AccessTarget.FAVORITABLE).distinct().take(size.buttons)
        return View(true, unreadText(unread), if (unread <= 0) "All caught up" else if (unread == 1) "1 unread" else "$unread unread",
            chosen.map { Button(it, it.label) })
    }

    /** Only redraw when something the widget shows has changed (event-driven, no polling). */
    fun changed(old: View?, new: View) = old != new
}
