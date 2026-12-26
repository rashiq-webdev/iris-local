package com.jarvis.local

/**
 * When the phone may re-check its route to the PC (pure logic). Triggers (a network change, the app opening, a failed
 * request) arrive in bursts; this keeps the work to one run at a time, spaced out, and backs off while nothing works, so a
 * dead PC costs a few short requests every few minutes at most, never a loop and never a wake-up of its own.
 */
object RecoveryPolicy {
    const val MIN_GAP_MS = 15_000L          // between two runs, after a success
    const val MAX_GAP_MS = 5 * 60_000L      // the longest wait while it keeps failing
    const val FORCED_GAP_MS = 3_000L        // the owner's "Retry now": never faster than this

    /** How long the home route rests after the PC's guard refused it `times` times in a row: 30 s, then 1, 2, 4 and 5 minutes. */
    fun refusedWait(times: Int): Long = minOf(30_000L shl (times - 1).coerceIn(0, 5), MAX_GAP_MS)

    sealed interface Decision {
        data object RunNow : Decision
        data class WaitMs(val ms: Long) : Decision
    }

    fun gap(failures: Int): Long = if (failures <= 0) MIN_GAP_MS else minOf(MIN_GAP_MS shl minOf(failures, 5), MAX_GAP_MS)

    fun decide(now: Long, lastStart: Long, failures: Int, force: Boolean): Decision {
        val wait = (if (force) FORCED_GAP_MS else gap(failures)) - (now - lastStart)
        return if (lastStart == 0L || wait <= 0) Decision.RunNow else Decision.WaitMs(wait)
    }

    /** The PC reported a different network generation than this phone last saw (its address or listener changed). */
    fun generationChanged(saved: String, told: String): Boolean = told.isNotEmpty() && saved.isNotEmpty() && saved != told
}
