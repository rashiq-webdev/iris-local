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
    fun aKeptChatBecomesTheConversationAndCanBeContinued() {
        val resumed = AiState.resumed(listOf(ChatLine("you", "  What is the weather? "), ChatLine("jarvis", "Sunny."), ChatLine("note", "a note"), ChatLine("jarvis", "  "), ChatLine("you", "And tomorrow?", "a photo")))
        assertEquals(
            listOf(AiMessage.User("What is the weather?"), AiMessage.Iris("Sunny.", null, null, emptyList()), AiMessage.User("And tomorrow?", label = "a photo")),
            resumed.messages,
        )
        assertFalse(resumed.sending)
        assertNull(resumed.error)
        val next = resumed.addUserMessage("Thanks")  // a new message goes on after the old ones
        assertEquals(4, next.messages.size)
        assertTrue(next.sending)
        assertEquals(50, AiState.resumed(List(80) { ChatLine("you", "m$it") }).messages.size)  // the same 50-message window as a live chat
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
            listOf(AiMessage.User("Hello"), AiMessage.Iris("Hi!", "Local", 1.25, listOf("weather"))),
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
        assertEquals("${Branding.ASSISTANT} is still working on another request. Wait a moment, then tap Retry.", busy.error)
        assertEquals(sending.messages, busy.messages)
        assertFalse(busy.sending)
        assertNull(busy.addUserMessage("Try again").error)
    }

    @Test
    fun aProblemOnThePcIsNamedInsteadOfBlamingTheConnection() {
        val sending = AiState().addUserMessage("Hello")
        assertEquals("The AI model isn't installed.", sending.applyError(500, "The AI model isn't installed.").error)
        assertFalse(sending.applyError(500).error!!.contains("connected"))
        assertTrue(sending.applyError().error!!.contains("connected"))
        assertEquals("Hello", sending.applyError(500).retryText)
    }

    @Test
    fun acceptsMissingMetadataAndHandlesMissingReply() {
        val sending = AiState().addUserMessage("Hello")
        assertEquals(
            AiMessage.Iris("Hi!", null, null, emptyList()),
            sending.applyReply(JSONObject("""{"reply":"Hi!"}""")).messages.last(),
        )
        val failed = sending.applyReply(JSONObject("""{"reply":null}"""))
        assertEquals(sending.messages, failed.messages)
        assertFalse(failed.sending)
        assertEquals("${Branding.ASSISTANT} didn't answer. Check that your PC is on and connected, then tap Retry.", failed.error)
    }

    @Test
    fun keepsTheNewestFiftyMessagesInOrder() {
        val state = (1..26).fold(AiState()) { current, index ->
            current.addUserMessage("Question $index").applyReply(JSONObject("""{"reply":"Answer $index"}"""))
        }
        assertEquals(50, state.messages.size)
        assertEquals(AiMessage.User("Question 2"), state.messages.first())
        assertEquals(AiMessage.Iris("Answer 26", null, null, emptyList()), state.messages.last())
    }

    @Test
    fun anAnsweredApprovalStaysInTheChatAndTheAnswerIsStillAwaited() {
        val asked = HomeApproval("a1", "Delete old.txt\nIt goes to the Recycle Bin.")
        val waiting = AiState().addUserMessage("Delete old.txt").answered(asked, true)
        assertEquals(AiMessage.Note("You approved: Delete old.txt"), waiting.messages.last())
        assertTrue(waiting.sending)
        val done = waiting.applyReply(JSONObject("""{"reply":"Deleted."}"""))
        assertEquals(3, done.messages.size)
        assertFalse(done.sending)
        assertEquals("You said no to: Delete old.txt", AiState().answered(asked, false).messages.last().text)
    }

    @Test
    fun retryStillFindsTheQuestionAfterAnAnsweredApproval() {
        val failed = AiState().addUserMessage("Delete old.txt").answered(HomeApproval("a1", null), true).applyError()
        assertEquals("Delete old.txt", failed.retryText)
    }
}
