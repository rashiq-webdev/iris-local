package com.jarvis.local

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The phone side of strict local-only mode: which brain paths are allowed, and how the setting is learned and kept. */
class LocalOnlyTest {
    @Test
    fun strictModeRefusesEveryCloudPathWhateverIsAvailable() {
        for (pc in listOf(true, false)) for (google in listOf(true, false)) for (key in listOf(true, false))
            assertEquals(LocalOnly.BrainPath.REFUSED, LocalOnly.choosePath(true, pc, google, key))
    }

    @Test
    fun offKeepsTheOldOrder() {
        assertEquals(LocalOnly.BrainPath.PC_CLAUDE, LocalOnly.choosePath(false, true, true, true))
        assertEquals(LocalOnly.BrainPath.GEMINI, LocalOnly.choosePath(false, false, true, true))
        assertEquals(LocalOnly.BrainPath.PHONE_KEY, LocalOnly.choosePath(false, false, false, true))
        assertEquals(LocalOnly.BrainPath.NONE, LocalOnly.choosePath(false, false, false, false))
    }

    @Test
    fun strictModeSendsUnhandledRequestsToThePcNotThePhoneBrain() {
        assertTrue(LocalOnly.sendToPcInstead(strict = true, aboutPc = false, handledOnPhone = false))
        assertFalse(LocalOnly.sendToPcInstead(strict = false, aboutPc = false, handledOnPhone = false))
        assertTrue(LocalOnly.sendToPcInstead(strict = false, aboutPc = true, handledOnPhone = false))
        assertFalse(LocalOnly.sendToPcInstead(strict = true, aboutPc = false, handledOnPhone = true))
    }

    @Test
    fun onlyAnExplicitBooleanChangesTheStoredValue() {
        assertTrue(LocalOnly.merge(false, true))
        assertFalse(LocalOnly.merge(true, false))
        assertTrue(LocalOnly.merge(true, null))   // fetch failed or field missing: ON stays ON
        assertFalse(LocalOnly.merge(false, null))
    }

    @Test
    fun parsesTheConnectInfoBody() {
        assertEquals(true, LocalOnly.parse("""{"identity":"pinned","local_only_mode":true}"""))
        assertEquals(false, LocalOnly.parse("""{"local_only_mode":false}"""))
        assertNull(LocalOnly.parse("""{"identity":"pinned"}"""))
        assertNull(LocalOnly.parse("""{"local_only_mode":"yes"}"""))
        assertNull(LocalOnly.parse("""{"local_only_mode":1}"""))
        assertNull(LocalOnly.parse("not json"))
        assertNull(LocalOnly.parse(""))
    }

    @Test
    fun theSettingIsPersistedAndFailsClosed() {
        val file = File.createTempFile("local-only", ".txt")
        try {
            file.delete()
            assertFalse(LocalOnly.readFile(file))            // never learned: off
            LocalOnly.writeFile(file, true)
            assertTrue(LocalOnly.readFile(file))             // survives a restart (a new read)
            assertTrue(LocalOnly.merge(LocalOnly.readFile(file), LocalOnly.parse("""{"identity":"x"}""")))  // PC silent
            LocalOnly.writeFile(file, false)
            assertFalse(LocalOnly.readFile(file))
            file.writeText("garbage")
            assertTrue(LocalOnly.readFile(file))             // unreadable value: fail closed
        } finally {
            file.delete()
        }
    }

    @Test
    fun theRelayRefusalIsRecognisedByItsSentence() {
        assertTrue(LocalOnly.isRefusal("403: Local-only mode is on: this stays on your PC."))
        assertFalse(LocalOnly.isRefusal("Claude isn't set up on the PC"))
        assertFalse(LocalOnly.isRefusal(null))
        assertEquals("Local-only mode is on: this stays on your PC.", LocalOnly.SENTENCE)
    }
}
