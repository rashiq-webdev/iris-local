package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FirstRunTest {
    @Test
    fun `opens the guide on first run`() {
        assertTrue(SetupGuide.showOnStart(alreadySetUp = false, shownBefore = false))
    }

    @Test
    fun `skips the guide after it has been shown`() {
        assertFalse(SetupGuide.showOnStart(alreadySetUp = false, shownBefore = true))
    }

    @Test
    fun `keeps the existing flow for a phone already set up`() {
        assertFalse(SetupGuide.showOnStart(alreadySetUp = true, shownBefore = false))
    }

    @Test
    fun `starts the guide after the PC address step when needed`() {
        val steps = SetupGuide.steps(sdk = 33, needsAddress = true)

        assertEquals(SetupGuide.Step.PC_ADDRESS, steps.first())
        assertEquals(SetupGuide.Step.WELCOME, SetupGuide.next(steps.first(), steps))
    }
}
