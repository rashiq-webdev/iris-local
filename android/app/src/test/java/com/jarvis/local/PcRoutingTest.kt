package com.jarvis.local

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Which spoken requests go to the PC (the user's rule, 2026-11-26) and which end the conversation. */
class PcRoutingTest {
    @Test
    fun pcRequestsGoToThePc() {
        for (text in listOf(
            "open notepad on my PC", "what's Claude doing", "is Claude Code waiting for me", "check codex",
            "lock the computer", "unlock", "switch account to sam", "open the terminal", "open VS Code",
            "show me my laptop's battery", "take a screenshot on the screen", "close the window on the desktop",
        )) assertTrue(text, PcRouting.isPcCommand(text))
    }

    @Test
    fun phoneRequestsStayOnThePhone() {
        for (text in listOf(
            "set an alarm for 6 am", "call mom", "what's the weather", "play kesariya on youtube",
            "turn on the flashlight", "message Ali I'm late", "navigate to the airport", "what time is it",
            // Words that only contain a PC word must not count.
            "the computerised menu at the cafe", "open the window blinds app",
        )) assertFalse(text, PcRouting.isPcCommand(text))
    }

    @Test
    fun conversationEndings() {
        for (text in listOf("stop", "that's all", "Thanks!", "thank you", "bye", "never mind", "cancel."))
            assertTrue(text, PcRouting.isEnd(text))
        for (text in listOf("stop the music", "thanks, now call mom", "cancel my 6 am alarm"))
            assertFalse(text, PcRouting.isEnd(text))
    }

    @Test
    fun timeOfAnotherPlaceIsNotTheLocalClock() {
        for (text in listOf("what is the time in Singapore now", "what time is it in London", "tell me the date in Tokyo"))
            assertTrue(text, PcRouting.asksAboutAnotherPlace(text))
        for (text in listOf("what is the time", "what time is it now", "what's the time in the morning", "what is the date today"))
            assertFalse(text, PcRouting.asksAboutAnotherPlace(text))
    }
}
