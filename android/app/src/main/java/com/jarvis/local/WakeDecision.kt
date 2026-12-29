package com.jarvis.local

/**
 * Whether "Hey Iris" was heard, from the wake models' scores every 100 ms (Iris 2.0 milestone 3.8: split out
 * of JarvisService's microphone loop unchanged, so it can be tested on recorded scores).
 *
 *  Since 2026-12-08 the phone has one check, the Hey Iris model (WakeDetector passes hasPersonal = false, hasConfirm =
 *  true), so it decides alone: its score over the last 2 s at CONFIRM_ALONE (= HeyIrisModel.THRESHOLD) or more. The rules
 *  for a first check (a personal model, or openWakeWord) stay below, tested, but nothing in the app feeds them now:
 *  - The first check must be at or above its threshold for two 100 ms moments in a row (the false wakes of 2026-11-26
 *    were single spikes).
 *  - The second check must agree within 600 ms of that, at CONFIRM_WAKE or more.
 *  - Or the second check is clearly sure (CONFIRM_ALONE or more) and the first check reached FIRST_SOFT once within 600 ms.
 *  - With no personal model, the second check decides alone at CONFIRM_ALONE. Without a second check, the first decides.
 *  - Nothing wakes during the cooldown after a conversation (HeyIrisModel.COOLDOWN_MS).
 */
class WakeDecision {
    /** woke: open the conversation; quiet: listen first and show the card only when speech is heard;
     *  vetoed: the first check fired but the second didn't agree (logged, to tune the thresholds). */
    data class Result(val woke: Boolean, val quiet: Boolean = false, val vetoed: Boolean = false)

    private var highRun = 0
    private var candidateUntil = 0L
    private var softUntil = 0L

    fun step(score: Float, second: Float, now: Long, threshold: Float, hasPersonal: Boolean, hasConfirm: Boolean,
             cooldownUntil: Long): Result {
        highRun = if (score >= threshold) highRun + 1 else 0
        if (highRun >= 2) candidateUntil = now + CANDIDATE_MS
        if (score >= FIRST_SOFT) softUntil = now + CANDIDATE_MS
        val heard = when {
            !hasConfirm -> highRun >= 2
            hasPersonal -> (now <= candidateUntil && second >= CONFIRM_WAKE) ||
                (now <= softUntil && second >= CONFIRM_ALONE)
            else -> second >= CONFIRM_ALONE
        }
        if (!heard || now <= cooldownUntil) return Result(false, vetoed = highRun >= 2 && !heard)
        highRun = 0
        candidateUntil = 0L
        softUntil = 0L
        // The card opens at once, except for a borderline generic-model wake, which listens silently first. LiveKit
        // deciding alone (public builds, no personal model) always shows the card: on the owner's phone (2026-11-29)
        // it scored real "Hey Jarvis" (the wake phrase until 2026-12-08) 0.5-0.7 and had no false wakes at 0.5, while
        // listening silently first lost 5 of 6 requests said in the same breath ("Hey Jarvis, what's the time": over
        // before listening began).
        val quiet = !hasPersonal && !hasConfirm && score < WAKE_CLEAR
        return Result(true, quiet = quiet)
    }

    fun reset() {
        highRun = 0
        candidateUntil = 0L
        softUntil = 0L
    }

    companion object {
        /**
         * LiveKit's streaming model drifts when it runs for a long time without a reset: on 2026-11-28 it scored the
         * owner's "Hey Jarvis" 0.005-0.15 after ~7 minutes of listening, and 0.65-0.95 right after a restart (same
         * voice, same room). So it is put back to its warmed-up state every REFRESH_MS, only in a quiet moment
         * (nothing loud for QUIET_MS) and never during a conversation, so a "Hey Iris" isn't cut in half.
         */
        const val REFRESH_MS = 30_000L
        const val QUIET_MS = 1_000L

        fun refreshDue(now: Long, lastLoud: Long, lastRefresh: Long, inConversation: Boolean): Boolean =
            !inConversation && now - lastLoud >= QUIET_MS && now - lastRefresh >= REFRESH_MS

        const val CANDIDATE_MS = 600L
        const val FIRST_SOFT = 0.8f      // the personal model's floor when LiveKit is clearly sure
        const val CONFIRM_WAKE = 0.35f   // LiveKit second check after the personal model (false wakes scored <= 0.31)
        const val CONFIRM_ALONE = HeyIrisModel.THRESHOLD   // the Hey Iris model alone: the threshold measured on the phone (0.5)
        const val WAKE_CLEAR = 0.5f      // generic model alone: at or above, card and chime at once
    }
}
