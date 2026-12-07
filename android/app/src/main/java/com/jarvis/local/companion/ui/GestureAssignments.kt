package com.jarvis.local.companion.ui

import com.jarvis.local.Branding

/** The gestures a user can assign. Drag, snap and drag-to-dismiss are fixed (movement), not assignable. */
enum class OrbGesture(val label: String) {
    TAP("Tap"), DOUBLE_TAP("Double tap"), LONG_PRESS("Long press"), SWIPE_MINIMIZE("Swipe toward edge"), BADGE_TAP("Tap the badge")
}

/** What a gesture does. Every action is also a button in the panel and an accessibility action on the orb. */
enum class OrbAction(val label: String) {
    OPEN_PANEL("Open shortcuts"), VOICE("Talk to ${Branding.ASSISTANT}"), CUSTOMIZE("Customize"), OPEN_CHAT("Open chat"),
    OPEN_UPDATES("Open updates"), MINIMIZE("Minimize"), NONE("Nothing")
}

/**
 * Which action each gesture triggers. Always valid: at least one gesture opens the shortcut panel (so the orb can never
 * become unusable by configuration), and a long press or tap can always reach customization.
 */
class GestureAssignments private constructor(private val map: Map<OrbGesture, OrbAction>) {
    fun action(gesture: OrbGesture): OrbAction = map[gesture] ?: OrbAction.NONE

    fun with(gesture: OrbGesture, action: OrbAction): GestureAssignments =
        GestureAssignments(map + (gesture to action)).normalized()

    val doubleTapUsed get() = action(OrbGesture.DOUBLE_TAP) != OrbAction.NONE

    fun toStrings(): Map<String, String> = map.entries.associate { it.key.name to it.value.name }

    override fun equals(other: Any?) = other is GestureAssignments && other.map == map
    override fun hashCode() = map.hashCode()

    private fun normalized(): GestureAssignments {
        val m = map.toMutableMap()
        if (m.values.none { it == OrbAction.OPEN_PANEL }) m[OrbGesture.TAP] = OrbAction.OPEN_PANEL
        return GestureAssignments(m)
    }

    companion object {
        val DEFAULT = GestureAssignments(mapOf(
            OrbGesture.TAP to OrbAction.OPEN_PANEL,
            OrbGesture.DOUBLE_TAP to OrbAction.VOICE,
            OrbGesture.LONG_PRESS to OrbAction.CUSTOMIZE,
            OrbGesture.SWIPE_MINIMIZE to OrbAction.MINIMIZE,
            OrbGesture.BADGE_TAP to OrbAction.OPEN_UPDATES,
        ))

        /** Saved values -> assignments; anything unknown or missing falls back to the default for that gesture. */
        fun fromStrings(saved: Map<String, String>?): GestureAssignments {
            if (saved == null) return DEFAULT
            val m = OrbGesture.values().associateWith { g ->
                saved[g.name]?.let { v -> OrbAction.values().firstOrNull { it.name == v } } ?: DEFAULT.action(g)
            }
            return GestureAssignments(m).normalized()
        }
    }
}
