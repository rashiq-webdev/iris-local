package com.jarvis.local.companion.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrbEyeTest {
    private val m = AnimationIntensity.MEDIUM

    @Test fun blinkDelaysStayWithinFourToSevenSeconds() {
        val s = BlinkScheduler(42)
        repeat(2_000) {
            val p = s.next()
            assertTrue(p.delayMs.toString(), p.delayMs in 4_000L..7_000L)
        }
    }

    @Test fun someBlinksAreDoubleButMostAreSingle() {
        val s = BlinkScheduler(7)
        val plans = List(2_000) { s.next() }
        val doubles = plans.count { it.double }
        assertTrue("doubles=$doubles", doubles in 100..600)
        assertTrue(plans.any { !it.double })
    }

    @Test fun theSameSeedReplaysTheSameBlinks() {
        val a = BlinkScheduler(99); val b = BlinkScheduler(99)
        repeat(50) { assertEquals(a.next(), b.next()) }
    }

    @Test fun aSingleBlinkClosesFullyAndReopens() {
        assertEquals(1f, EyeBlink.factor(0, false), 0.001f)
        assertEquals(0f, EyeBlink.factor((EyeBlink.SINGLE_MS * 0.4f).toLong(), false), 0.05f)
        assertEquals(1f, EyeBlink.factor(EyeBlink.SINGLE_MS, false), 0.001f)
        assertEquals(1f, EyeBlink.factor(EyeBlink.SINGLE_MS + 500, false), 0f)   // after it ends: no effect
        assertEquals(1f, EyeBlink.factor(-5, false), 0f)
    }

    @Test fun aDoubleBlinkClosesTwiceWithAnOpenGapBetween() {
        val closeAt = (EyeBlink.SINGLE_MS * 0.4f).toLong()
        assertEquals(0f, EyeBlink.factor(closeAt, true), 0.05f)
        assertEquals(1f, EyeBlink.factor(EyeBlink.SINGLE_MS + EyeBlink.DOUBLE_GAP_MS / 2, true), 0f)
        assertEquals(0f, EyeBlink.factor(EyeBlink.SINGLE_MS + EyeBlink.DOUBLE_GAP_MS + closeAt, true), 0.05f)
        assertEquals(EyeBlink.SINGLE_MS * 2 + EyeBlink.DOUBLE_GAP_MS, EyeBlink.totalMs(true))
        assertEquals(1f, EyeBlink.factor(EyeBlink.totalMs(true), true), 0f)
    }

    @Test fun blinkFactorStaysInRange() {
        for (double in listOf(false, true)) for (t in -10L..700L) assertTrue(EyeBlink.factor(t, double) in 0f..1f)
    }

    @Test fun sleepingStatesHaveAClosedEyeEvenWhenMotionIsRequested() {
        for (s in listOf(OrbState.SILENT, OrbState.DISCONNECTED)) {
            assertEquals(0f, EyePoser.restingOpenness(s), 0f)
            val anim = OrbAnimation(OrbMotion.NONE, 0, 0f, blink = true)
            assertEquals(0f, EyePoser.pose(s, anim, 1f, 0.3f, 0.9f).openness, 0f)
            assertEquals(0f, EyePoser.pose(s, AnimationPolicy.decide(s, true, false, m), 1f, 0f, 0f).openness, 0f)
        }
    }

    @Test fun errorIsHalfClosedAndAttentionStatesAreWideOpen() {
        assertTrue(EyePoser.restingOpenness(OrbState.ERROR) in 0.3f..0.6f)   // half-lowered lid
        assertEquals(1f, EyePoser.restingOpenness(OrbState.LISTENING), 0f)
        assertEquals(1f, EyePoser.restingOpenness(OrbState.WAITING_APPROVAL), 0f)
        assertEquals(1f, EyePoser.restingOpenness(OrbState.IDLE), 0f)   // idle is the icon's eye exactly
        assertEquals(1f, EyePoser.restingWiden(OrbState.IDLE), 0f)
        assertTrue(EyePoser.restingWiden(OrbState.LISTENING) > 1f)   // listening opens a bit wider
    }

    @Test fun reducedMotionAndHiddenGiveAStaticOpenEyeWithNoBlinking() {
        val none = OrbAnimation(OrbMotion.NONE, 0, 0f)
        for (s in OrbState.values()) {
            // Even a blink in progress or a loud mic cannot move a static eye.
            val p = EyePoser.pose(s, none, blinkFactor = 0f, phase = 0.25f, level = 1f)
            assertEquals(EyePoser.restingOpenness(s), p.openness, 0f)
            assertEquals(0f, p.pupilX, 0f); assertEquals(0f, p.pupilY, 0f); assertEquals(1f, p.pupilScale, 0f)
        }
        for (s in OrbState.values()) {
            assertEquals(OrbMotion.NONE, AnimationPolicy.decide(s, true, true, m).motion)
            assertEquals(OrbMotion.NONE, AnimationPolicy.decide(s, false, false, m).motion)
            assertEquals(OrbMotion.NONE, AnimationPolicy.decide(s, true, false, AnimationIntensity.OFF).motion)
        }
    }

    @Test fun opennessAndPupilStayInRangeForEveryStateAndTime() {
        for (s in OrbState.values()) for (i in AnimationIntensity.values()) {
            val anim = AnimationPolicy.decide(s, true, false, i)
            for (bf in listOf(0f, 0.5f, 1f)) for (ph in listOf(0f, 0.25f, 0.5f, 0.75f, 1f)) for (lv in listOf(0f, 0.5f, 1f, 3f, -1f)) {
                val p = EyePoser.pose(s, anim, bf, ph, lv)
                assertTrue("$s $p", p.openness in 0f..1f)
                assertTrue("$s $p", p.pupilX in -1f..1f && p.pupilY in -1f..1f)
                assertTrue("$s $p", p.pupilScale in 0.6f..1.5f)
                assertTrue("$s $p", p.ringGlow in 0f..1f)
                assertTrue("$s $p", p.widen in 1f..1.1f && p.bladeDeg in -8f..8f)
            }
        }
    }

    @Test fun idleBlinksAndNothingElseMoves() {
        val anim = AnimationPolicy.decide(OrbState.IDLE, true, false, m)
        assertTrue(anim.blinks); assertFalse(anim.continuous)
        val mid = EyePoser.pose(OrbState.IDLE, anim, 0f, 0f, 0f)
        assertEquals(0f, mid.openness, 0f)                       // mid-blink: lids shut
        val open = EyePoser.pose(OrbState.IDLE, anim, 1f, 0f, 0f)
        assertEquals(EyePoser.restingOpenness(OrbState.IDLE), open.openness, 0f)
        assertEquals(0f, open.pupilX, 0f)
    }

    @Test fun listeningPupilFollowsTheMicLevel() {
        val s = OrbState.LISTENING
        val anim = AnimationPolicy.decide(s, true, false, m)
        assertEquals(OrbMotion.WAVE, anim.motion); assertFalse(anim.continuous)
        val quiet = EyePoser.pose(s, anim, 1f, 0f, 0f); val loud = EyePoser.pose(s, anim, 1f, 0f, 1f)
        assertTrue(loud.pupilScale > quiet.pupilScale)
        assertEquals(EyePoser.restingOpenness(s), loud.openness, 0f)
    }

    @Test fun speakingPupilPulsesByItselfBecauseNoVoiceLevelIsFed() {
        val anim = AnimationPolicy.decide(OrbState.SPEAKING, true, false, m)
        assertEquals(OrbMotion.PULSE, anim.motion); assertTrue(anim.continuous)
        assertTrue(anim.periodMs >= 1_000)   // never loops faster than 1 Hz (DESIGN_SYSTEM motion rule 3)
        val low = EyePoser.pose(OrbState.SPEAKING, anim, 1f, 0.75f, 0f); val high = EyePoser.pose(OrbState.SPEAKING, anim, 1f, 0.25f, 0f)
        assertTrue(high.pupilScale > low.pupilScale)
    }

    @Test fun thinkingGlancesLeftAndRightAndStillBlinks() {
        val anim = AnimationPolicy.decide(OrbState.THINKING, true, false, m)
        assertTrue(anim.continuous && anim.blinks)
        assertTrue(EyePoser.pose(OrbState.THINKING, anim, 1f, 0.25f, 0f).pupilX > 0.1f)
        assertTrue(EyePoser.pose(OrbState.THINKING, anim, 1f, 0.75f, 0f).pupilX < -0.1f)
        assertEquals(0f, EyePoser.pose(OrbState.THINKING, anim, 0f, 0.25f, 0f).openness, 0f)
    }

    @Test fun approvalPulsesTheRingAndStaysWide() {
        val anim = AnimationPolicy.decide(OrbState.WAITING_APPROVAL, true, false, m)
        val a = EyePoser.pose(OrbState.WAITING_APPROVAL, anim, 1f, 0.25f, 0f)
        val b = EyePoser.pose(OrbState.WAITING_APPROVAL, anim, 1f, 0.75f, 0f)
        assertTrue(a.ringGlow > b.ringGlow)
        assertEquals(1f, a.openness, 0f)
    }

    @Test fun lowerIntensityMovesTheEyeLess() {
        val hi = AnimationPolicy.decide(OrbState.THINKING, true, false, AnimationIntensity.HIGH)
        val lo = AnimationPolicy.decide(OrbState.THINKING, true, false, AnimationIntensity.LOW)
        assertTrue(EyePoser.pose(OrbState.THINKING, hi, 1f, 0.25f, 0f).pupilX > EyePoser.pose(OrbState.THINKING, lo, 1f, 0.25f, 0f).pupilX)
    }

    @Test fun thinkingTurnsTheBladesAFewDegreesAndOnlyThen() {
        val anim = AnimationPolicy.decide(OrbState.THINKING, true, false, m)
        assertTrue(EyePoser.pose(OrbState.THINKING, anim, 1f, 0.25f, 0f).bladeDeg > 1f)
        assertTrue(EyePoser.pose(OrbState.THINKING, anim, 1f, 0.75f, 0f).bladeDeg < -1f)
        for (st in OrbState.values()) if (st != OrbState.THINKING)
            assertEquals(0f, EyePoser.pose(st, AnimationPolicy.decide(st, true, false, m), 1f, 0.25f, 0.5f).bladeDeg, 0f)
    }

    @Test fun staticEyeHasNoBladeTurnEvenWhenThinking() {
        val none = OrbAnimation(OrbMotion.NONE, 0, 0f)
        assertEquals(0f, EyePoser.pose(OrbState.THINKING, none, 1f, 0.25f, 0f).bladeDeg, 0f)
    }
}
