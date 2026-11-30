package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class AiModelBrainTest {
    @Test
    fun usesModelNameFromChatReply() {
        assertEquals(
            "llama3.2:3b",
            brainLabel("""{"brain":"local","model":" llama3.2:3b ","provider":"ollama","label":"Local"}"""),
        )
    }

    @Test
    fun fallsBackToLegacyLabelWhenModelIsMissingOrInvalid() {
        assertEquals("Local", brainLabel("""{"label":" Local "}"""))
        assertEquals("Local", brainLabel("""{"model":" ","label":"Local"}"""))
        assertEquals("Local", brainLabel("""{"model":123,"label":"Local"}"""))
    }

    @Test
    fun hidesMetadataWhenThereIsNoDisplayName() {
        assertNull(brainLabel("""{"brain":"cloud","provider":"groq","model":null}"""))
        assertNull(brainLabel("null"))
    }

    @Test
    fun retriesFailedSendWithoutAddingAnotherUserMessage() {
        val initial = AiState()
        assertSame(initial, initial.retry())
        val sending = initial.addUserMessage(" Hello ")
        assertSame(sending, sending.retry())

        val failed = sending.applyError(409)
        assertEquals("Hello", failed.retryText)
        val retrying = failed.retry()
        assertEquals(listOf(AiMessage.User("Hello")), retrying.messages)
        assertTrue(retrying.sending)
        assertNull(retrying.error)
        assertNull(retrying.retryText)

        val completed = retrying.applyReply(JSONObject("""{"reply":"Hi!"}"""))
        assertFalse(completed.sending)
        assertEquals(2, completed.messages.size)
        assertSame(completed, completed.retry())
    }

    @Test
    fun distinguishesEmptyTaskListsFromFailedPolls() {
        val empty = JSONObject("""{"tasks":[]}""")
        assertSame(empty, tasksPollData(empty))
        assertNull(tasksPollData(null))
        assertNull(tasksPollData(JSONObject("""{}""")))
        assertNull(tasksPollData(JSONObject("""{"tasks":{}}""")))
        assertNull(tasksPollData(JSONObject("""{"tasks":[],"error":"unavailable"}""")))
    }

    private fun brainLabel(brain: String): String? {
        val response = JSONObject("""{"reply":"Hi!","brain":$brain}""")
        val state = AiState().addUserMessage("Hello").applyReply(response)
        return (state.messages.last() as AiMessage.Jarvis).brainLabel
    }
}
