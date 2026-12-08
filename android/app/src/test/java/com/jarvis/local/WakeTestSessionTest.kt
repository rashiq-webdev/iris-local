package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The wake word test's state machine and results maths. No audio, no Android: a fake clock drives everything. */
class WakeTestSessionTest {
    private val rounds = ArrayList<RoundResult>()
    private val listens = ArrayList<ListenResult>()
    private val session = WakeTestSession(object : WakeTestSession.Sink {
        override fun roundFinished(result: RoundResult) { rounds.add(result) }
        override fun listenFinished(result: ListenResult) { listens.add(result) }
    })

    private val ready = WakeTestRules.READY_MS
    private val window = WakeTestRules.WINDOW_MS

    /** Feeds loud (speech-like) chunks through the window and returns after the trigger at [triggerOffset] into it. */
    private fun playAttempt(start: Long, caughtAfter: Long?, level: Double = 2000.0): Long {
        // rest: quiet room
        var t = start
        while (t < start + ready) { t += 100; session.tick(t); session.onLevel(t, 50.0) }
        val windowStart = start + ready
        while (t < windowStart + window) {
            t += 100
            session.tick(t)
            session.onLevel(t, level)
            if (caughtAfter != null && t - windowStart >= caughtAfter) { session.onTrigger(t); return t }
        }
        session.tick(t + 1)
        return windowStart + window
    }

    @Test
    fun aRoundOfTwentyRecordsCaughtAndMissedWithLatency() {
        session.startRound(WakeTestRound.NORMAL, 0)
        var t = 0L
        repeat(20) { i -> t = playAttempt(t, if (i % 5 == 4) null else 1_200) }
        assertEquals(WakeTestSession.Phase.ROUND_DONE, session.phase)
        val r = rounds.single()
        assertEquals(WakeTestRound.NORMAL, r.round)
        assertEquals(16, r.caught); assertEquals(4, r.missed); assertEquals(0, r.noAudio)
        assertEquals(0.2, r.missRate!!, 1e-9)
        assertEquals(1_200L, r.medianFromWindowMs); assertEquals(1_200L, r.worstFromWindowMs)
        assertTrue(r.complete)
    }

    @Test
    fun aCatchStartsTheNextRestAtOnceAndTheRestOutlastsTheCooldown() {
        assertTrue(WakeTestRules.READY_MS > HeyIrisModel.COOLDOWN_MS)
        session.startRound(WakeTestRound.NORMAL, 0)
        playAttempt(0, 500)
        assertEquals(WakeTestSession.Phase.GET_READY, session.phase)
        assertEquals(2, session.attemptNumber)
        assertEquals(1, session.caughtSoFar)
    }

    @Test
    fun aTriggerDuringTheRestIsStrayNotACatch() {
        session.startRound(WakeTestRound.MEDIA, 0)
        session.tick(1_000); session.onTrigger(1_000)
        assertEquals(1, session.strayTriggers)
        assertEquals(0, session.caughtSoFar)
        assertEquals(WakeTestSession.Phase.GET_READY, session.phase)
    }

    @Test
    fun aWindowWithNoSignalIsNoAudioNotAMiss() {
        session.startRound(WakeTestRound.NORMAL, 0)
        var t = 0L
        while (t < ready + window + 100) { t += 100; session.tick(t); session.onLevel(t, 0.0) }
        assertEquals(1, session.noAudioSoFar)
        assertEquals(0, session.missedSoFar)
    }

    @Test
    fun aMissedWindowWithSoundIsAMiss() {
        session.startRound(WakeTestRound.NORMAL, 0)
        playAttempt(0, null)
        assertEquals(1, session.missedSoFar)
        assertEquals(0, session.noAudioSoFar)
    }

    @Test
    fun leavingMidRoundDropsTheRoundButKeepsFinishedOnes() {
        session.startRound(WakeTestRound.NORMAL, 0)
        var t = 0L
        repeat(20) { t = playAttempt(t, 800) }
        assertEquals(1, rounds.size)
        session.startRound(WakeTestRound.MEDIA, t)
        playAttempt(t, 800)
        session.cancel(t + 9_000)
        assertEquals(WakeTestSession.Phase.IDLE, session.phase)
        assertEquals(1, rounds.size)  // only the finished one was handed out
        assertEquals(0, session.caughtSoFar)
    }

    @Test
    fun listenOnlyCountsFalseTriggersForFiveMinutes() {
        session.startListen(1_000)
        session.tick(60_000); session.onTrigger(60_000)
        session.tick(200_000); session.onTrigger(200_000)
        session.tick(1_000 + WakeTestRules.LISTEN_MS)
        assertEquals(WakeTestSession.Phase.LISTEN_DONE, session.phase)
        assertEquals(ListenResult(WakeTestRules.LISTEN_MS, 2, true), listens.single())
        session.onTrigger(400_000)  // after the pass: ignored
        assertEquals(1, listens.size)
    }

    @Test
    fun anInterruptedListenKeepsTheRealElapsedTime() {
        session.startListen(0)
        session.onTrigger(40_000)
        session.cancel(120_000)
        assertEquals(ListenResult(120_000, 1, false), listens.single())
        assertEquals(30.0, listens.single().perHour!!, 1e-9)
    }

    @Test
    fun aVeryShortInterruptedListenIsDropped() {
        session.startListen(0)
        session.cancel(10_000)
        assertTrue(listens.isEmpty())
    }

    @Test
    fun cannotStartTwoSessionsAtOnce() {
        session.startListen(0)
        try { session.startRound(WakeTestRound.NORMAL, 0); throw AssertionError("should refuse") } catch (_: IllegalStateException) { }
    }

    // ---- results maths ---------------------------------------------------------------------------------------------

    private fun round(round: WakeTestRound, caught: Int, missed: Int, noAudio: Int = 0, after: Long? = 300) =
        RoundResult(round,
            List(caught) { AttemptResult(AttemptOutcome.CAUGHT, 1_000L + it, after?.let { a -> a + it }) } +
                List(missed) { AttemptResult(AttemptOutcome.MISSED) } + List(noAudio) { AttemptResult(AttemptOutcome.NO_AUDIO) }, 0)

    @Test
    fun medianPercentileAndRatesAreRight() {
        assertEquals(2L, RoundResult.median(listOf(1L, 3L, 2L)))
        assertEquals(25L, RoundResult.median(listOf(10L, 20L, 30L, 40L)))
        assertNull(RoundResult.median(emptyList()))
        assertEquals(19L, RoundResult.percentile95((1L..20L).toList()))
        assertEquals(5L, RoundResult.percentile95(listOf(5L)))
        val l = ListenResult(WakeTestRules.LISTEN_MS, 0, true)
        assertEquals(0.0, l.perHour!!, 1e-9)
        assertEquals(36.0, l.upperBoundWhenZero!!, 1e-9)
        assertNull(ListenResult(WakeTestRules.LISTEN_MS, 1, true).upperBoundWhenZero)
        assertEquals(12.0, ListenResult(WakeTestRules.LISTEN_MS, 1, true).perHour!!, 1e-9)
    }

    @Test
    fun noAudioAttemptsAreLeftOutOfTheMissRate() {
        val r = round(WakeTestRound.NORMAL, caught = 15, missed = 1, noAudio = 4)
        assertEquals(16, r.valid)
        assertEquals(1.0 / 16, r.missRate!!, 1e-9)
    }

    @Test
    fun verdictsFollowTheOwnersThresholds() {
        val ok = WakeTestResults().withRound(round(WakeTestRound.NORMAL, 18, 2)).withListen(ListenResult(WakeTestRules.LISTEN_MS, 0, true))
        val v = ok.verdicts().associateBy { it.name.substringBefore(" (") }
        assertEquals(VerdictStatus.PASS, v["False rejects"]!!.status)         // 2 of 20 = 10%
        assertEquals(VerdictStatus.PASS, v["False triggers"]!!.status)
        assertTrue(v["False triggers"]!!.detail.contains("upper bound 36"))   // honest about the short pass
        assertEquals(VerdictStatus.PASS, v["Latency"]!!.status)

        val bad = WakeTestResults().withRound(round(WakeTestRound.NORMAL, 17, 3, after = 600))
            .withListen(ListenResult(WakeTestRules.LISTEN_MS, 1, true))
        val w = bad.verdicts().associateBy { it.name.substringBefore(" (") }
        assertEquals(VerdictStatus.FAIL, w["False rejects"]!!.status)
        assertEquals(VerdictStatus.FAIL, w["False triggers"]!!.status)
        assertEquals(VerdictStatus.FAIL, w["Latency"]!!.status)
    }

    @Test
    fun missingPartsAreNotRunNotPassed() {
        val v = WakeTestResults().verdicts()
        assertTrue(v.all { it.status == VerdictStatus.NOT_RUN })
        val mostlySilent = WakeTestResults().withRound(round(WakeTestRound.NORMAL, 3, 2, noAudio = 15)).verdicts()
        assertEquals(VerdictStatus.NOT_RUN, mostlySilent[0].status)
        val noEstimate = WakeTestResults().withRound(round(WakeTestRound.NORMAL, 20, 0, after = null)).verdicts()
        assertEquals(VerdictStatus.NOT_RUN, noEstimate[2].status)
        assertTrue(noEstimate[2].detail.contains("not comparable"))
    }

    @Test
    fun theMediaRoundNeverDecidesTheQuietRoomVerdict() {
        val v = WakeTestResults().withRound(round(WakeTestRound.MEDIA, 5, 15)).verdicts()
        assertEquals(VerdictStatus.NOT_RUN, v[0].status)
    }

    @Test
    fun resultsSurviveAJsonRoundTrip() {
        val results = WakeTestResults().withRound(round(WakeTestRound.NORMAL, 18, 1, noAudio = 1))
            .withRound(round(WakeTestRound.MEDIA, 10, 10, after = null)).withListen(ListenResult(123_000, 2, false))
        assertEquals(results, WakeTestResults.fromJson(results.toJson()))
        assertTrue(WakeTestResults.fromJson("not json").isEmpty)
        assertTrue(WakeTestResults.fromJson(null).isEmpty)
    }

    @Test
    fun theCopiedReportIsPlainTextWithTheCaveats() {
        val text = WakeTestResults().withRound(round(WakeTestRound.NORMAL, 19, 1)).withListen(ListenResult(WakeTestRules.LISTEN_MS, 0, true))
            .report("2.0.0", modelSha = "ABCDEF0123456789ABCDEF0123456789")
        assertTrue(text.contains("Normal room: caught 19 of 20"))
        assertTrue(text.contains("With TV or music on: not done"))
        assertTrue(text.contains("indicative, small sample"))
        assertTrue(text.contains("SELF-CHECK, SMALL SAMPLE"))
        assertFalse(text.contains("TEST ONLY"))
        assertTrue(text.contains("sha256 ABCDEF012345,"))
        assertTrue(WakeTestResults().report("2.0.0", modelSha = null).contains("sha256 unknown"))
        assertTrue(text.all { it.code in 9..126 })  // plain ASCII
        assertFalse(text.contains("/Users/")); assertFalse(text.contains("@"))
    }

    // ---- phrase end estimate and trigger gate ----------------------------------------------------------------------

    @Test
    fun phraseEndIsTheLastLoudChunkBeforeTheTrigger() {
        val quiet = (1..20).map { it * 100L to 60.0 }
        val window = (1..10).map { 3_000L + it * 100 to if (it <= 6) 2_500.0 else 70.0 }  // speech until 3_600
        assertEquals(400L, WakeTestSession.estimatePhraseEnd(quiet, window, 4_000))
        assertNull(WakeTestSession.estimatePhraseEnd(quiet, window.map { it.first to 70.0 }, 4_000))  // no speech
        assertNull(WakeTestSession.estimatePhraseEnd(quiet.map { it.first to 2_000.0 }, window, 4_000))  // room too loud
    }

    @Test
    fun theTriggerGateUsesTheThresholdAndTheCooldown() {
        val gate = TriggerGate()
        assertFalse(gate.offer(0.49f, 0))
        assertTrue(gate.offer(0.5f, 1_000))
        assertFalse(gate.offer(0.9f, 2_999))
        assertTrue(gate.offer(0.9f, 3_000))
    }

    @Test
    fun anInterruptedListenKeepsItsReasonThroughTheReportAndJson() {
        session.startListen(0)
        session.cancel(112_000, "the screen was left (onPause)")
        val l = listens.single()
        assertFalse(l.completed); assertEquals(112_000L, l.elapsedMs)
        assertEquals("the screen was left (onPause)", l.stopReason)
        val results = WakeTestResults().withListen(l)
        assertTrue(results.report("t").contains("1:52 (stopped early: the screen was left (onPause))"))
        assertEquals("the screen was left (onPause)", WakeTestResults.fromJson(results.toJson()).listen!!.stopReason)
        assertNull(WakeTestResults.fromJson(WakeTestResults().withListen(ListenResult(300_000, 0, true)).toJson()).listen!!.stopReason)
    }
}
