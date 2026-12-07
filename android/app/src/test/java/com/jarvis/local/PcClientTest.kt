package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The phone reading the PC's answers (shapes as voice_call_server / jarvis_server send them). */
class PcClientTest {
    @Test
    fun theSpokenReplyOrAPlainExplanation() {
        assertEquals("It's 8:03 AM.", PcClient.replyText(200, """{"reply": "It's 8:03 AM."}"""))
        assertEquals("Done.", PcClient.replyText(200, """{"reply": ""}"""))
        assertEquals("Jarvis is paused. Tap Resume first.",
            PcClient.replyText(409, """{"error": "Jarvis is paused. Tap Resume first."}"""))
        assertEquals("Your PC couldn't do that.", PcClient.replyText(502, "<html>Bad gateway</html>"))
    }

    @Test
    fun aWaitingApprovalComesFirst() {
        val live = PcClient.progress(JSONObject("""{"busy": true, "request": "open notepad",
            "pending": {"id": "a1b2", "summary": "Open Notepad on the PC"}, "steps": []}"""))
        assertEquals("a1b2", live.approvalId)
        assertEquals("Open Notepad on the PC", live.approvalSummary)
        val noSummary = PcClient.progress(JSONObject("""{"pending": {"id": "c3", "summary": ""}}"""))
        assertEquals("Allow this action?", noSummary.approvalSummary)
    }

    @Test
    fun theCardFollowsWhatThePcIsDoing() {
        val working = PcClient.progress(JSONObject("""{"busy": true, "request": "open notepad", "pending": null,
            "steps": [{"tool": "open_app", "event": "running"}]}"""))
        assertEquals(PcClient.Card("open notepad", "Working on: open notepad", "open app — running"), working.card)
        assertEquals("", working.approvalId)
        val thinking = PcClient.progress(JSONObject("""{"busy": true, "request": "hi", "steps": []}"""))
        assertEquals("Thinking…", thinking.card!!.status)
        val heard = PcClient.progress(JSONObject("""{"busy": false, "heard": "hey jarvis what's up"}"""))
        assertEquals("${Branding.ASSISTANT} heard you", heard.card!!.title)
        assertNull(PcClient.progress(JSONObject("""{"busy": false}""")).card)  // not sure it was for Jarvis yet
    }

    @Test
    fun theNotificationFeed() {
        val feed = PcClient.feed(JSONObject("""{"events": [{"id": 7, "title": "Claude finished", "body": "Tests pass"}],
            "approvals": [{"id": "x1", "kind": "permission"}], "latest": 7}"""), since = -1)
        assertEquals(listOf(PcClient.Alert(1007, "Claude finished", "Tests pass")), feed.alerts)
        assertEquals("x1", feed.approvals.single().optString("id"))
        assertEquals(7L, feed.latest)
        assertEquals(3L, PcClient.feed(JSONObject("{}"), since = 3).latest)  // nothing new: keep the position
    }

    @Test
    fun callsGoWithTheDeviceKeyAndFailuresAreExplained() {
        val calls = mutableListOf<String>()
        val client = PcClient({ "device-key" }) { path, method, _, key, _ ->
            calls += "$method $path $key"
            if (path == "/text") throw java.io.IOException("unreachable") else Jarvis.Reply(401, "")
        }
        assertEquals("I can't reach your PC right now.", client.ask("lock the PC"))
        assertTrue(client.events(5)!!.revoked)  // the PC no longer knows this phone
        client.cancel()
        assertEquals(listOf("POST /text device-key", "GET /app/events?since=5 device-key", "POST /control device-key"), calls)
        assertEquals("This phone isn't paired with your PC yet.", PcClient({ null }).ask("x"))
    }
}
