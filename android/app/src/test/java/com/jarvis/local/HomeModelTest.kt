package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class HomeModelTest {
    @Test
    fun parsesBusyStatusAndWaitingApproval() {
        val state = parseHomeStatus(JSONObject("""
            {
              "busy": true, "request": "Summarise my notes", "paused": true,
              "mode": "confirm", "cloud": {"on": true, "label": "Groq", "key": true},
              "pending": {"id": "approval-42", "summary": "Open the notes"},
              "last_reply": "Ready when you are"
            }
        """.trimIndent())) as HomeState.Ready

        assertTrue(state.busy)
        assertEquals("Summarise my notes", state.request)
        assertTrue(state.paused)
        assertEquals("confirm", state.permissionMode)
        assertTrue(state.cloudOn)
        assertEquals("Groq", state.cloudLabel)
        assertEquals(HomeApproval("approval-42", "Open the notes"), state.pending)
        assertEquals("Ready when you are", state.lastReply)
    }

    @Test
    fun handlesIdleStatusAndNullFields() {
        val state = parseHomeStatus(JSONObject("""
            {"busy": false, "paused": false, "request": "Previous request",
             "pending": null, "last_reply": null, "cloud": null}
        """.trimIndent())) as HomeState.Ready

        assertFalse(state.busy)
        assertNull(state.request)
        assertFalse(state.paused)
        assertFalse(state.cloudOn)
        assertNull(state.cloudLabel)
        assertNull(state.pending)
        assertNull(state.lastReply)
    }

    @Test
    fun redactsPathsAndRecognisableCredentialsAndRejectsBlankApprovalId() {
        val state = parseHomeStatus(JSONObject("""
            {"busy": true, "paused": false, "request": "Open C:\\Users\\Example\\notes.txt",
             "pending": {"id": " ", "summary": "Open notes"},
             "last_reply": "API key: example-secret"}
        """.trimIndent())) as HomeState.Ready

        assertEquals("Open [redacted path]", state.request)
        assertNull(state.pending)
        assertEquals("[redacted credential]", state.lastReply)
    }

    @Test
    fun mapsErrorPayloadsAndInvalidStatusToSafeLabels() {
        assertEquals(
            HomeState.Failed.REJECTED,
            parseHomeStatus(JSONObject("""{"error":"request failed"}""")),
        )
        assertEquals(HomeState.Failed.INVALID_STATUS, parseHomeStatus(JSONObject()))
    }

    @Test
    fun everyFailureSaysWhatIsWrongAndWhatToDoInPlainWords() {
        for (failure in HomeState.Failed.entries) {
            assertTrue(failure.name, failure.title.length > 15 && failure.label.length > 30)
            for (jargon in listOf("status request", "invalid status", "rejected", "unreachable")) {
                assertFalse("${failure.name} says $jargon", (failure.title + failure.label).contains(jargon, ignoreCase = true))
            }
        }
        assertTrue(HomeState.Failed.REJECTED.label.contains(HomeNext.RETRY.button!!))
        assertTrue(HomeState.Failed.INVALID_STATUS.label.contains("Update"))
        assertTrue(HomeState.Failed.NOT_ACCEPTED.label.contains("Pair it again"))
    }

    @Test
    fun noHomeStateWithoutAWorkingPcIsADeadEnd() {
        // Not paired: pairing, whatever the status call said. Paired and failing: a retry, or pairing again after a 401.
        for (state in HomeState.Failed.entries + HomeState.Loading) assertEquals(HomeNext.PAIR, homeNext(state, paired = false))
        assertEquals(HomeNext.RETRY, homeNext(HomeState.Failed.UNREACHABLE, paired = true))
        assertEquals(HomeNext.RETRY, homeNext(HomeState.Failed.REJECTED, paired = true))
        assertEquals(HomeNext.RETRY, homeNext(HomeState.Failed.INVALID_STATUS, paired = true))
        assertEquals(HomeNext.PAIR_AGAIN, homeNext(HomeState.Failed.NOT_ACCEPTED, paired = true))
        assertEquals(HomeNext.NONE, homeNext(HomeState.Loading, paired = true))
        for (next in HomeNext.entries) assertEquals(next == HomeNext.NONE, next.button == null)
    }

    @Test
    fun theApprovalCardSaysTheAnswerIsOnItsWayAndNeverThatItArrived() {
        assertNull(approvalNote(null, timedOut = false))
        assertTrue(approvalNote(true, timedOut = false)!!.startsWith("Sending your approval"))
        assertTrue(approvalNote(false, timedOut = false)!!.startsWith("Sending your answer"))
        val late = approvalNote(null, timedOut = true)!!
        assertTrue(late.contains("still waiting") && late.contains("again"))
        for (text in listOf(approvalNote(true, false)!!, approvalNote(false, false)!!, late, APPROVAL_NOT_SENT)) {
            assertFalse(text, Regex("approved|denied|done|received", RegexOption.IGNORE_CASE).containsMatchIn(text))
        }
        assertTrue(APPROVAL_NOT_SENT.contains("didn't confirm") && APPROVAL_NOT_SENT.contains("again"))
    }

    @Test
    fun retryNeverSaysConnectedWhileHomeShowsAFailure() {
        val ok = RoutePlan.describe(true, RoutePlan.TAILSCALE, "online", 0)
        val down = RoutePlan.describe(true, null, "online", 0)
        val ready = HomeState.Ready(false, null, false, null, false, null, null, null)
        assertEquals("Connected: Tailscale.", retryResult(ready, ok))
        for (failure in HomeState.Failed.entries) {
            assertEquals(failure.title, retryResult(failure, ok))
            assertFalse(retryResult(failure, ok).contains("Connected"))
        }
        assertTrue(retryResult(HomeState.Loading, ok).startsWith("Still checking"))
        assertTrue(retryResult(ready, down).startsWith("Still can't reach your PC."))
        assertEquals("Could not check the connection.", retryResult(ready, null))
    }

    @Test
    fun anApprovalShowsTheWholeActionAndHidesOnlySecrets() {
        fun asked(summary: String) = (parseHomeStatus(JSONObject().put("busy", true).put("paused", false)
            .put("pending", JSONObject().put("id", "a1").put("summary", summary))) as HomeState.Ready).pending!!
        val delete = asked("Delete C:\\Users\\Example\\notes.txt\nIt goes to the Recycle Bin.")
        assertEquals("Delete C:\\Users\\Example\\notes.txt", delete.title)
        assertEquals("It goes to the Recycle Bin.", delete.details)
        assertEquals("Run with [redacted credential]", asked("Run with password: hunter2").title)
        assertNull(asked("Open the notes").details)
        assertEquals("Iris needs your permission to continue.", HomeApproval("a1", null).title)
    }
}
