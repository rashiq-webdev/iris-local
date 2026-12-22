package com.jarvis.local.companion

/**
 * When the phone must look at its stored updates again by itself: a snooze that runs out, or the end of quiet hours.
 * Without this a snoozed update came back only with the next successful sync, so never while the PC was off.
 * Pure function; [CompanionScheduler.wakeAt] does the (inexact, no exact-alarm permission) scheduling.
 */
object NotifyWake {
    /** Never sooner than this, so a wrong clock or a changed rule can't make a tight loop. */
    const val MIN_DELAY_MS = 60_000L
    private const val DAY_MINUTES = 24 * 60

    /**
     * The next moment (epoch ms) something stored here comes due, or null. Rate-limited, digest, muted, not-permitted
     * and plain Do Not Disturb holds have no known end (or can wait): they go out with the next sync, as before.
     */
    fun next(events: List<StoredEvent>, settings: CompanionSettings, env: PolicyEnv): Long? {
        if (!settings.enabled) return null
        return events.mapNotNull { due(it, settings, env) }.minOrNull()?.coerceAtLeast(env.nowMs + MIN_DELAY_MS)
    }

    private fun due(stored: StoredEvent, settings: CompanionSettings, env: PolicyEnv): Long? {
        if (stored.dismissed || stored.read || stored.notified) return null
        val at = when {
            stored.snoozed(env.nowMs) -> stored.snoozedUntilMs   // also while muted: it returns to the feed and the badge
            else -> when (NotificationPolicy.decide(stored, settings, env).kind) {
                DecisionKind.NOTIFY -> env.nowMs                 // came due between two passes: don't lose it
                DecisionKind.HOLD -> quietEnd(settings, env)
                DecisionKind.SKIP -> null
            }
        } ?: return null
        return at.takeIf { stored.event.expiresMs == null || it < stored.event.expiresMs }
    }

    /** The end of the quiet hours we are in now. Wall-clock minutes: a clock change that night shifts it, and the
     *  pass that then runs too early simply plans again. */
    private fun quietEnd(settings: CompanionSettings, env: PolicyEnv): Long? {
        val window = settings.quietHours.window
        if (settings.muted || !env.notificationsPermitted || !window.contains(env.minuteOfDay)) return null
        val minutes = Math.floorMod(window.endMinute - env.minuteOfDay, DAY_MINUTES)
        return env.nowMs - Math.floorMod(env.nowMs, 60_000L) + minutes * 60_000L
    }
}
