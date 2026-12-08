package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ListenPolicyTest {
    @Test
    fun muteTakesPrecedenceOverBatterySaver() {
        assertNull(ListenPolicy.pauseReason(muted = false, batterySaver = false))
        assertEquals("muted", ListenPolicy.pauseReason(muted = true, batterySaver = false))
        assertEquals("battery saver", ListenPolicy.pauseReason(muted = false, batterySaver = true))
        assertEquals("muted", ListenPolicy.pauseReason(muted = true, batterySaver = true))
    }

    @Test
    fun noWakeModelPausesListeningButTalkStillWorks() {
        // a build without the Hey Iris model has nothing to listen with: no microphone loop, no spinning
        assertEquals("no wake model", ListenPolicy.pauseReason(muted = false, batterySaver = false, noWakeModel = true))
        assertEquals("no wake model", ListenPolicy.pauseReason(muted = false, batterySaver = true, asleep = true, noWakeModel = true))
        assertEquals("muted", ListenPolicy.pauseReason(muted = true, batterySaver = false, noWakeModel = true))
        assertNull(ListenPolicy.pauseReason(muted = false, batterySaver = false, noWakeModel = false))
        assertTrue(ListenPolicy.talkOverridesPause("no wake model"))
        assertTrue(ListenPolicy.talkOverridesPause("battery saver"))
        assertFalse(ListenPolicy.talkOverridesPause("muted"))
        assertFalse(ListenPolicy.talkOverridesPause("screen off"))
        assertFalse(ListenPolicy.talkOverridesPause(null))
    }

    @Test
    fun screenOffPausesLastOfAll() {
        assertEquals("screen off", ListenPolicy.pauseReason(muted = false, batterySaver = false, asleep = true))
        assertEquals("muted", ListenPolicy.pauseReason(muted = true, batterySaver = true, asleep = true))
        assertEquals("battery saver", ListenPolicy.pauseReason(muted = false, batterySaver = true, asleep = true))
    }

    @Test
    fun sleepsOnlyWithScreenOffOnBatteryAndNothingInProgress() {
        assertTrue(ListenPolicy.asleep(screenOff = true, charging = false, busy = false))
        assertFalse(ListenPolicy.asleep(screenOff = false, charging = false, busy = false))  // screen on: listen
        assertFalse(ListenPolicy.asleep(screenOff = true, charging = true, busy = false))   // charging: listen
        // A Live call at the ear turns the screen off: the call must keep the phone awake.
        assertFalse(ListenPolicy.asleep(screenOff = true, charging = false, busy = true))
    }

    @Test
    fun wakeLockFollowsSleep() {
        assertFalse(ListenPolicy.holdAwake(screenOff = true, charging = false, busy = false))
        assertTrue(ListenPolicy.holdAwake(screenOff = true, charging = false, busy = true))
        assertTrue(ListenPolicy.holdAwake(screenOff = false, charging = false, busy = false))
        assertTrue(ListenPolicy.holdAwake(screenOff = true, charging = true, busy = false))
    }
}
