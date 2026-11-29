package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SoundGateTest {
    private fun tone(level: Double) = ShortArray(1600) { i -> ((if (i % 2 == 0) 1 else -1) * level * 32767).toInt().toShort() }

    @Test fun learnsTheRoomAndStartsOnlyWellAboveIt() {
        val gate = SoundGate()
        repeat(300) { gate.level(tone(0.02)) }                      // a steady room hum (followed slowly, 2% a frame)
        assertEquals(0.02, gate.floor, 0.001)
        assertFalse(gate.level(tone(0.04)).loud)                    // twice the hum: still the room
        val speech = gate.level(tone(0.2))
        assertTrue(speech.loud)
        assertTrue(speech.started)
        assertTrue(gate.recording)
        assertEquals(100, gate.voicedMs)
    }

    @Test fun theFloorStaysPutWhileSomeoneTalks() {
        val gate = SoundGate()
        repeat(30) { gate.level(tone(0.01)) }
        gate.level(tone(0.3))                                       // the first loud frame starts the sentence
        val floor = gate.floor
        repeat(20) { gate.level(tone(0.3)) }                        // the rest of a long sentence
        assertEquals(floor, gate.floor, 1e-9)
    }

    @Test fun countsThePauseAfterSpeech() {
        val gate = SoundGate()
        repeat(10) { gate.level(tone(0.01)) }
        repeat(5) { gate.level(tone(0.3)) }
        repeat(8) { gate.level(tone(0.01)) }
        assertEquals(500, gate.voicedMs)
        assertEquals(800, gate.quietMs)
        gate.reset()
        assertFalse(gate.recording)
        assertEquals(0, gate.voicedMs)
    }

    @Test fun startRecordingOnWakeOnlyOnce() {
        val gate = SoundGate()
        assertTrue(gate.startRecording())
        assertFalse(gate.startRecording())
    }

    @Test fun tenSecondsOfExactZerosMeansTheMicIsBlocked() {
        val gate = SoundGate()
        val zeros = ShortArray(1600)
        repeat(99) { assertFalse(gate.blocked(zeros)) }
        assertTrue(gate.blocked(zeros))                             // the 100th frame: 10 s
        assertFalse(gate.blocked(tone(0.001)))                      // any real sound resets it
    }

    @Test fun quietIsNotSilence() {
        val gate = SoundGate()
        repeat(200) { assertFalse(gate.blocked(tone(0.0001))) }     // a very quiet room is never "blocked"
    }
}
