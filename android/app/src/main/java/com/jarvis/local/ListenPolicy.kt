package com.jarvis.local

/**
 * When "Hey Iris" listening pauses (microphone stopped, no wake model) and when the phone may sleep (battery,
 * 2026-12-01). Measured on the owner's phone: the two wake models used 27.6 min of CPU in 2h21m on battery and the
 * listening wake lock kept the phone from sleeping. The owner chose: pause when the screen is off and the phone isn't
 * charging. Never while something is in progress: a Live call (the proximity sensor turns the screen off at the ear),
 * the page using the microphone, a conversation or a reply being spoken.
 */
object ListenPolicy {
    const val NO_WAKE_MODEL = "no wake model"

    /**
     * Why listening is paused, or null to listen. Muting wins, then a build without the Hey Iris model (nothing to
     * listen with: no microphone loop at all, so no battery and no spinning), then Battery Saver, then the screen off.
     */
    fun pauseReason(muted: Boolean, batterySaver: Boolean, asleep: Boolean = false, noWakeModel: Boolean = false): String? = when {
        muted -> "muted"
        noWakeModel -> NO_WAKE_MODEL
        batterySaver -> "battery saver"
        asleep -> "screen off"
        else -> null
    }

    /** A Talk tap still gets its one conversation in these pauses (the microphone is opened for it, then released). */
    fun talkOverridesPause(reason: String?): Boolean = reason == "battery saver" || reason == NO_WAKE_MODEL

    /** The phone may sleep: screen off, not charging, nothing in progress. */
    fun asleep(screenOff: Boolean, charging: Boolean, busy: Boolean): Boolean = screenOff && !charging && !busy

    /** Hold the CPU awake (the listening wake lock) unless the phone may sleep. */
    fun holdAwake(screenOff: Boolean, charging: Boolean, busy: Boolean): Boolean = !asleep(screenOff, charging, busy)
}
