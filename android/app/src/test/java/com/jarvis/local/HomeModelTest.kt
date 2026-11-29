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
}
