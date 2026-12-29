package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A slow answer (measured 2026-12-26: 35 s and 200 s, the phone gave up after 30) is waited for and never asked twice. */
class ChatAskTest {
    private var posts = 0
    private var slept = 0
    private var slow = false
    private val kept = mutableListOf<Pair<String, String>>()

    private fun ok(json: JSONObject) = Iris.Reply(200, json.toString())
    private fun session() = if (kept.isEmpty()) Iris.Reply(404, """{"error":"That chat isn't kept on this PC."}""") else
        ok(JSONObject().put("messages", JSONArray(kept.map { JSONObject().put("from", it.first).put("text", it.second).put("brain", "Local").put("seconds", 35.5) })))

    private fun ask(text: String = "Is my PC slow?", known: Int = 0, again: Boolean = false, answersAfter: Int? = null, reply: Iris.Reply? = null,
                    reachable: Boolean = true) = ChatAsk(
        post = { _, _ -> posts++; reply },
        get = { path ->
            if (!reachable) null
            else if (path == ChatAsk.STATUS) ok(JSONObject().put("busy", answersAfter != null && slept < answersAfter))
            else session()
        },
        sleep = { slept++; if (slept == answersAfter) { kept += "you" to text; kept += "jarvis" to "It is fine." } },
        slow = { slow = true },
    ).run(text, "abcdef0123456789", known, again)

    @Test
    fun aSlowAnswerIsPickedUpFromTheChatAndAskedOnce() {
        val result = ask(answersAfter = 50)
        assertEquals("It is fine.", result.json!!.getString("reply"))
        assertEquals(35.5, result.json.getDouble("seconds"), 0.0)
        assertEquals(2, result.count)
        assertEquals(1, posts)
        assertTrue(slow)
    }

    @Test
    fun aQuickAnswerIsUsedAsItIs() {
        val result = ask(known = 4, reply = ok(JSONObject().put("reply", "Hi!")))
        assertEquals("Hi!", result.json!!.getString("reply"))
        assertEquals(6, result.count)
        assertFalse(slow)
        assertEquals(0, slept)
    }

    @Test
    fun anOlderAnswerToTheSameWordsIsNotTakenForThisOne() {
        kept += listOf("you" to "Is my PC slow?", "jarvis" to "Yes, yesterday.")
        assertEquals("It is fine.", ask(known = 2, answersAfter = 3).json!!.getString("reply"))
        kept.clear()
        kept += listOf("you" to "Is my PC slow?", "jarvis" to "Yes, yesterday.")
        slept = 0
        assertNull(ask(known = 2).json)
    }

    @Test
    fun retryTakesAnAnswerThatCameLateInsteadOfAskingAgain() {
        kept += listOf("you" to "Is my PC slow?", "jarvis" to "It is fine.")
        assertEquals("It is fine.", ask(again = true).json!!.getString("reply"))
        assertEquals(0, posts)
    }

    @Test
    fun itGivesUpSoonWhenThePcIsGoneOrNotWorkingOnIt() {
        assertNull(ask(reachable = false).json)
        assertTrue(slept <= 3)
        slept = 0
        assertNull(ask().json)
        assertTrue(slept <= 4)
    }

    @Test
    fun thePcsOwnReasonIsKept() {
        val result = ask(reply = Iris.Reply(500, """{"error":"The AI model isn't installed."}"""))
        assertEquals("The AI model isn't installed.", result.reason)
        assertEquals(500, result.status)
        assertNull(result.json)
        assertFalse(slow)
    }

    @Test
    fun aNewChatsNameIsOneThePcAccepts() {
        assertTrue(Regex("^[a-z0-9]{8,32}$").matches(ChatAsk.newId()))
        assertFalse(ChatAsk.newId() == ChatAsk.newId())
    }
}
