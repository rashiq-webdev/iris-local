package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class AiModelTest {
    @Test
    fun addsTrimmedMessageAndIgnoresBlankOrConcurrentSends() {
        val initial = AiState()
        assertSame(initial, initial.addUserMessage(" \n "))
        val sending = initial.addUserMessage("  Hello  ")
        assertTrue(initial.messages.isEmpty())
        assertEquals(listOf(AiMessage.User("Hello")), sending.messages)
        assertTrue(sending.sending)
        assertSame(sending, sending.addUserMessage("Again"))
    }

    @Test
    fun appliesReplyAndDisplaysOnlySelectedMetadata() {
        val sending = AiState().addUserMessage("Hello")
        val reply = JSONObject(
            """{"heard":"Hello","reply":"Hi!","brain":{"label":"Local","other":"ignored"},
                "seconds":1.25,"tools":["weather","weather",null,7,""]}""",
        )
        val completed = sending.applyReply(reply)
        assertEquals(
            listOf(AiMessage.User("Hello"), AiMessage.Jarvis("Hi!", "Local", 1.25, listOf("weather"))),
            completed.messages,
        )
        assertFalse(completed.sending)
        assertNull(completed.error)
        assertTrue(sending.sending)
    }

    @Test
    fun handlesBusyAndClearsErrorOnNextSend() {
        val sending = AiState().addUserMessage("Hello")
        val busy = sending.applyError(409)
        assertEquals("${Branding.ASSISTANT} is busy", busy.error)
        assertEquals(sending.messages, busy.messages)
        assertFalse(busy.sending)
        assertNull(busy.addUserMessage("Try again").error)
    }

    @Test
    fun acceptsMissingMetadataAndHandlesMissingReply() {
        val sending = AiState().addUserMessage("Hello")
        assertEquals(
            AiMessage.Jarvis("Hi!", null, null, emptyList()),
            sending.applyReply(JSONObject("""{"reply":"Hi!"}""")).messages.last(),
        )
        val failed = sending.applyReply(JSONObject("""{"reply":null}"""))
        assertEquals(sending.messages, failed.messages)
        assertFalse(failed.sending)
        assertEquals("Could not get a reply from ${Branding.ASSISTANT}", failed.error)
    }

    @Test
    fun keepsTheNewestFiftyMessagesInOrder() {
        val state = (1..26).fold(AiState()) { current, index ->
            current.addUserMessage("Question $index").applyReply(JSONObject("""{"reply":"Answer $index"}"""))
        }
        assertEquals(50, state.messages.size)
        assertEquals(AiMessage.User("Question 2"), state.messages.first())
        assertEquals(AiMessage.Jarvis("Answer 26", null, null, emptyList()), state.messages.last())
    }
}
