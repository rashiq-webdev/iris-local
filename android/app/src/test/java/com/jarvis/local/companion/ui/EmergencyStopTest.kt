package com.jarvis.local.companion.ui

import org.junit.Assert.*
import org.junit.Test

/** TEST_PLAN T61: the phone side of the emergency stop is local first, never resumes, and survives a failing step. */
class EmergencyStopTest {
    private val log = mutableListOf<String>()

    @Test fun theMicrophoneIsMutedAndThePhonesRequestCancelledWithoutTheNetwork() {
        EmergencyStop.stopPhone(stopAll = { log += "stopAll" }, setMuted = { log += "muted=$it" })
        assertEquals(listOf("muted=true", "stopAll"), log)  // no pausePc yet: nothing waits for the PC
    }

    @Test fun theMicrophoneIsNeverUnmutedByAStop() {
        EmergencyStop.stopPhone({ log += "stopAll" }, { log += "muted=$it" })
        EmergencyStop.pausePc { log += "pause"; true }
        assertFalse(log.contains("muted=false"))
    }

    @Test fun aFailingStepNeverSkipsTheNextOne() {
        EmergencyStop.stopPhone(stopAll = { log += "stopAll" }, setMuted = { throw IllegalStateException("service gone") })
        assertEquals(listOf("stopAll"), log)  // cancel still ran although muting failed
        log.clear()
        EmergencyStop.stopPhone(stopAll = { throw RuntimeException("boom") }, setMuted = { log += "muted=$it" })
        assertEquals(listOf("muted=true"), log)
    }

    @Test fun anAcceptedPauseIsReportedAsThePcPaused() {
        assertEquals(EmergencyStop.Outcome.PC_PAUSED, EmergencyStop.pausePc { true })
        assertTrue(EmergencyStop.message(EmergencyStop.Outcome.PC_PAUSED).contains("Resume the PC on the PC"))
    }

    @Test fun anOfflineOrRefusingPcLeavesThePhoneStoppedAndSaysSo() {
        assertEquals(EmergencyStop.Outcome.PHONE_ONLY, EmergencyStop.pausePc { false })
        assertEquals(EmergencyStop.Outcome.PHONE_ONLY, EmergencyStop.pausePc { throw java.io.IOException("offline") })
        assertTrue(EmergencyStop.message(EmergencyStop.Outcome.PHONE_ONLY).startsWith("Stopped on this phone"))
    }
}
