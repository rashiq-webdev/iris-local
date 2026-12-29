package com.jarvis.local

import org.junit.Assert.*
import org.junit.Test

class PcSenseHolderTest {
    private class Fake(val kind: PcSenseKind, val changed: () -> Unit) : PcSense {
        override var running = false
        override var status = "Stopped"
        override var ended: String? = null
        var starts = 0; var stops = 0
        override fun start() { starts++; running = true; status = "Running"; ended = null; changed() }
        override fun stop() { stops++; running = false; status = "Stopped"; changed() }
    }

    private val made = HashMap<PcSenseKind, Fake>()
    private val holder = PcSenseHolder { kind, changed -> Fake(kind, changed).also { made[kind] = it } }

    @Test fun streamsStartAndStopIndependently() {
        holder.start(PcSenseKind.CAMERA); holder.start(PcSenseKind.MIC)
        assertTrue(holder.running(PcSenseKind.CAMERA)); assertTrue(holder.running(PcSenseKind.MIC))
        assertFalse(holder.running(PcSenseKind.SOUND)); assertFalse(holder.running(PcSenseKind.TALK))
        holder.stop(PcSenseKind.CAMERA)
        assertFalse(holder.running(PcSenseKind.CAMERA)); assertTrue(holder.running(PcSenseKind.MIC))
    }

    @Test fun oneStreamIsMadeOnceAndKeptAcrossScreens() {
        val a = holder.sense(PcSenseKind.TALK); val b = holder.sense(PcSenseKind.TALK)
        assertSame(a, b)
        holder.start(PcSenseKind.TALK)
        assertTrue(holder.sense(PcSenseKind.TALK).running)   // another screen sees the same running stream
    }

    @Test fun stopAllStopsOnlyTheRunningOnesAndKeepsTheirState() {
        holder.start(PcSenseKind.CAMERA); holder.start(PcSenseKind.SOUND); holder.sense(PcSenseKind.TALK)
        assertTrue(holder.anyRunning())
        holder.stopAll()
        assertFalse(holder.anyRunning())
        assertEquals(1, made[PcSenseKind.CAMERA]!!.stops); assertEquals(1, made[PcSenseKind.SOUND]!!.stops)
        assertEquals(0, made[PcSenseKind.TALK]!!.stops)   // never started: not stopped
        holder.stopAll()
        assertEquals(1, made[PcSenseKind.CAMERA]!!.stops)  // nothing running: nothing stopped again
    }

    @Test fun stopAllWhenNothingWasEverCreatedIsHarmless() {
        holder.stopAll(); holder.stop(PcSenseKind.MIC)
        assertFalse(holder.anyRunning())
        assertTrue(made.isEmpty())
    }

    @Test fun echoWarningOnlyWhenTalkAndSystemSoundAreBothOn() {
        assertNull(holder.echoWarning())
        holder.start(PcSenseKind.TALK); assertNull(holder.echoWarning())
        holder.start(PcSenseKind.MIC); assertNull(holder.echoWarning())   // the PC's microphone is not the feedback path
        holder.start(PcSenseKind.SOUND); assertNotNull(holder.echoWarning())
        assertTrue(holder.echoWarning()!!.contains("headphones"))
        holder.stop(PcSenseKind.SOUND); assertNull(holder.echoWarning())
    }

    @Test fun listenersHearEveryChangeUntilRemoved() {
        var n = 0
        val l: () -> Unit = { n++ }
        holder.addListener(l)
        holder.start(PcSenseKind.CAMERA)   // the stream's own change plus the holder's
        val afterStart = n
        assertTrue(afterStart >= 1)
        holder.removeListener(l)
        holder.stopAll()
        assertEquals(afterStart, n)
    }

    @Test fun aClosedStreamKeepsItsReasonForTheScreens() {
        holder.start(PcSenseKind.CAMERA)
        val cam = made[PcSenseKind.CAMERA]!!
        cam.running = false; cam.ended = "Allow PC camera on the PC first."
        assertEquals("Allow PC camera on the PC first.", holder.sense(PcSenseKind.CAMERA).ended)
        assertFalse(holder.anyRunning())
    }

    @Test fun aCallIsCameraMicAndTalkButNotSound() {
        assertEquals(listOf(PcSenseKind.CAMERA, PcSenseKind.MIC, PcSenseKind.TALK), PcSenseHolder.CALL)
    }

    @Test fun aTileSaysOffOnOrWhatItWaitsFor() {
        val mic = holder.sense(PcSenseKind.MIC) as Fake
        assertEquals("Off", mic.short())
        holder.start(PcSenseKind.MIC); mic.status = "Reconnecting…"
        assertEquals("Reconnecting…", mic.short())
        mic.status = "Watching the PC camera"
        assertEquals("On", mic.short())
    }

    @Test fun onlyWhatIsOffAndWasRefusedIsAProblem() {
        assertTrue(holder.problems().isEmpty())
        holder.start(PcSenseKind.CAMERA); holder.start(PcSenseKind.MIC)
        made[PcSenseKind.CAMERA]!!.ended = "Allow PC camera on the PC first."
        assertTrue(holder.problems().isEmpty())      // it is on (again): nothing to report
        made[PcSenseKind.CAMERA]!!.running = false
        assertEquals(listOf("PC camera: Allow PC camera on the PC first."), holder.problems())
    }
}
