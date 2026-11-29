package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The wake decision replayed on score traces logged on the owner's phone (2026-11-26 18:10-18:11, logcat
 * JarvisWake): (personal model score, LiveKit second-check peak) every 100 ms, personal threshold 0.95.
 */
class WakeDecisionTest {
    private val threshold = 0.95f

    /** Feeds the trace; returns the index (100 ms step) where it woke, or -1. */
    private fun replay(trace: List<Pair<Float, Float>>, decision: WakeDecision = WakeDecision(),
                       personal: Boolean = true, confirm: Boolean = true, cooldownUntil: Long = 0L): Int {
        trace.forEachIndexed { index, (score, second) ->
            if (decision.step(score, second, 10_000L + index * 100L, threshold, personal, confirm, cooldownUntil).woke)
                return index
        }
        return -1
    }

    @Test
    fun theSecondCheckIsRefreshedOnlyInAQuietMomentOutsideAConversation() {
        val start = 100_000L
        // Due: 30 s since the last refresh, nothing loud for a second.
        assertTrue(WakeDecision.refreshDue(start + 30_000, start + 28_000, start, inConversation = false))
        // Not yet 30 s.
        assertFalse(WakeDecision.refreshDue(start + 29_000, start, start, inConversation = false))
        // Someone is talking (loud half a second ago): wait, a "Hey Jarvis" may be starting.
        assertFalse(WakeDecision.refreshDue(start + 40_000, start + 39_500, start, inConversation = false))
        // Never during a conversation.
        assertFalse(WakeDecision.refreshDue(start + 40_000, start, start, inConversation = true))
    }

    @Test
    fun theOwnersHeyJarvisWakesWhenTheSecondCheckCatchesUp() {
        // 18:10:07.774 - 18:10:08.080: the personal model is sure at once, LiveKit agrees ~0.3 s later.
        val trace = listOf(0.982f to 0.157f, 0.9996f to 0.157f, 0.99999f to 0.157f, 0.99997f to 0.739f)
        assertEquals(3, replay(trace))
        // 18:11:06: the same, LiveKit 0.578.
        assertEquals(1, replay(listOf(0.974f to 0.041f, 0.99999f to 0.578f)))
        // 2026-11-28 14:14:49, right after a restart (fresh second check): wakes (a step sooner with LiveKit sure).
        assertEquals(1, replay(listOf(0.8927f to 0.100f, 0.9975f to 0.651f, 0.9838f to 0.794f)))
    }

    @Test
    fun soundsThatOnlyTheFirstCheckLikedDoNotWake() {
        // 18:10:38.991 and 18:10:54: personal scores up to 0.94-0.96 for a moment, LiveKit under 0.09.
        assertEquals(-1, replay(listOf(0.755f to 0.085f, 0.806f to 0.085f, 0.940f to 0.085f)))
        assertEquals(-1, replay(listOf(0.521f to 0.019f, 0.682f to 0.019f, 0.775f to 0.019f, 0.964f to 0.019f,
            0.680f to 0.017f)))
        // One high moment from the personal model and LiveKit only lukewarm: not enough.
        assertEquals(-1, replay(listOf(0.10f to 0.40f, 0.99f to 0.40f, 0.10f to 0.40f)))
    }

    @Test
    fun aClearLiveKitWakesWithTheOwnersBriefPersonalScore() {
        // 2026-11-28, misses under the old rule (logcat JarvisWake): the personal model high for one moment, or
        // just under its threshold, while LiveKit was sure.
        assertEquals(0, replay(listOf(0.9753f to 0.9317f)))                       // 14:43:53
        assertEquals(1, replay(listOf(0.9373f to 0.4974f, 0.8473f to 0.7499f)))  // 14:44:59
        assertEquals(0, replay(listOf(0.9909f to 0.7673f)))                       // 14:45:03
        // The personal model under FIRST_SOFT: LiveKit alone doesn't wake when there is a personal model.
        assertEquals(-1, replay(listOf(0.79f to 0.95f, 0.5f to 0.95f)))
        // Too late: LiveKit sure only after the 600 ms window.
        val decision = WakeDecision()
        assertFalse(decision.step(0.9f, 0.1f, 1_000, threshold, true, true, 0L).woke)
        assertFalse(decision.step(0.1f, 0.9f, 1_000 + WakeDecision.CANDIDATE_MS + 100, threshold, true, true, 0L).woke)
    }

    @Test
    fun theSecondCheckMustAgreeWithinAMoment() {
        val decision = WakeDecision()
        replay(listOf(0.99f to 0.1f, 0.99f to 0.1f), decision)  // personal fires at 10_100 ms, LiveKit doesn't
        val late = decision.step(0.1f, 0.9f, 10_100L + WakeDecision.CANDIDATE_MS + 100, threshold, true, true, 0L)
        assertFalse(late.woke)  // LiveKit agrees only after the 600 ms window
    }

    @Test
    fun vetoesAreReportedForTuning() {
        val decision = WakeDecision()
        decision.step(0.99f, 0.1f, 1_000, threshold, true, true, 0L)
        val second = decision.step(0.99f, 0.1f, 1_100, threshold, true, true, 0L)
        assertTrue(second.vetoed)
        assertFalse(second.woke)
    }

    @Test
    fun nothingWakesDuringTheCooldownAfterAConversation() {
        val trace = listOf(0.99f to 0.9f, 0.99f to 0.9f, 0.99f to 0.9f)
        assertEquals(-1, replay(trace, cooldownUntil = 20_000L))
        assertEquals(1, replay(trace, cooldownUntil = 10_050L))  // over by the second step
    }

    @Test
    fun withoutAPersonalModelLiveKitDecidesAndOnlyAClearOneShowsTheCardAtOnce() {
        val decision = WakeDecision()
        val clear = decision.step(0.0f, 0.8f, 1_000, 0.2f, false, true, 0L)
        assertTrue(clear.woke && !clear.quiet)
        val soft = WakeDecision().step(0.0f, 0.55f, 1_000, 0.2f, false, true, 0L)
        assertTrue(soft.woke && soft.quiet)  // listens first, shows the card when speech is heard
        assertFalse(WakeDecision().step(0.0f, 0.45f, 1_000, 0.2f, false, true, 0L).woke)
    }

    @Test
    fun withoutLiveKitTheFirstCheckDecidesAlone() {
        assertEquals(1, replay(listOf(0.96f to 0f, 0.97f to 0f), confirm = false))
        assertEquals(-1, replay(listOf(0.96f to 0f, 0.10f to 0f, 0.97f to 0f), confirm = false))
    }
}
