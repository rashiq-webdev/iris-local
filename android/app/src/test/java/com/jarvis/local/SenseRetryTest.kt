package com.jarvis.local

import org.junit.Assert.*
import org.junit.Test

class SenseRetryTest {
    @Test fun aDroppedStreamThatWorkedComesBackAFewTimes() {
        for (code in listOf(-1, 1001, 1006, 1011, 1013)) assertEquals(1_000L, SenseRetry.waitFor(code, true, 0))
        assertEquals(15_000L, SenseRetry.waitFor(-1, true, 5))
        assertNull(SenseRetry.waitFor(-1, true, 6))
    }

    @Test fun itOutlastsThePcNoticingThatThePhoneLeft() {
        assertTrue(SenseRetry.WAITS_MS.sum() > 40_000L)     // until then the PC says another phone is listening
    }

    @Test fun aStopOrARefusalIsFinal() {
        for (code in listOf(1000, 1002, 401, 403, 4401, 4403)) assertNull(SenseRetry.waitFor(code, true, 0))
    }

    @Test fun aStreamThatNeverStartedSaysWhyInsteadOfRetrying() = assertNull(SenseRetry.waitFor(-1, false, 0))

    @Test fun theHomeWifiIsLeftOnlyWhenItCarriedNothingOrRefused() {
        assertTrue(SenseRetry.leaveHome(-1, false))
        assertFalse(SenseRetry.leaveHome(-1, true))
        for (code in listOf(401, 403, 4401, 4403)) assertTrue(SenseRetry.leaveHome(code, true))
        for (code in listOf(1000, 1002, 1013)) assertFalse(SenseRetry.leaveHome(code, false))
        assertFalse(SenseRetry.leaveHome(4403, false, "Allow PC microphone on the PC first."))   // Iris answered: show that
    }
}
