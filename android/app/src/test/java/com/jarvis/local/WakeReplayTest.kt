package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeReplayTest {
    @Test
    fun replaysNewestSevenFramesInCaptureOrder() {
        val preroll = List(20) { shortArrayOf(it.toShort()) }
        val replay = selectWakeReplayFrames(preroll)
        assertEquals((13..19).toList(), replay.map { it.single().toInt() })
    }

    @Test
    fun keepsAllFramesWhenPrerollIsShort() {
        val preroll = listOf(shortArrayOf(1), shortArrayOf(2))
        assertEquals(preroll, selectWakeReplayFrames(preroll))
    }

    @Test
    fun handlesEmptyPreroll() {
        assertEquals(emptyList<ShortArray>(), selectWakeReplayFrames(emptyList()))
    }

    @Test
    fun onlyTheIrisWakePhraseIsNotARequest() {
        for (text in listOf("Hey Iris", "hey, iris!", "Iris", "OK Iris.", "hi irish")) assertTrue(text, text.matches(WAKE_ONLY_PHRASE))
        for (text in listOf("Hey Iris what time is it", "open the iris flower guide", "Hey Jarvis", "Jarvis")) {
            assertFalse(text, text.matches(WAKE_ONLY_PHRASE))
        }
    }
}
