package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ActivityModelTest {
    @Test
    fun parsesTaskStatesRelativeTimesAndFirstLines() {
        val tasks = JSONObject(
            """
            {"tasks":[
              {"title":"Review","state":"waiting_approval","attempts":1,"max_attempts":3,
               "updated":880.5,"result":"First line\nSecond line","error":null},
              {"title":"Check","state":"retry_scheduled","updated":0,
               "result":"Other output","error":"Timed out\nTrace"},
              {"title":"Finished","state":"completed","updated":1001}
            ]}
            """.trimIndent(),
        )
        val (review, check, finished) = ActivityModel.parse(tasks, null, 1_001).tasks
        assertTrue(review.waitingForApproval)
        assertEquals("Waiting for approval", review.state)
        assertEquals(1, review.attempts)
        assertEquals(3, review.maxAttempts)
        assertEquals("2 min ago", review.updated)
        assertEquals("First line", review.summary)
        assertFalse(check.waitingForApproval)
        assertEquals("Retry scheduled", check.state)
        assertEquals("Timed out", check.summary)
        assertNull(check.updated)
        assertEquals("Just now", finished.updated)
    }

    @Test
    fun limitsStepDetailsAndHidesSensitivePreviews() {
        val detail = "x ".repeat(50)
        val status = JSONObject(
            """
            {"steps":[{"time":"12:04:30","tool":"lookup","event":"done","details":"${detail}end"},
                      {"time":"12:05","details":"Opened C:\\Private\\report.txt"}],
             "notifications":[{"at":"2026-11-29T12:06:00Z","source":"PC","message":"token abc123"}]}
            """.trimIndent(),
        )
        val state = ActivityModel.parse(null, status, 1_001)
        assertEquals(ActivityState.Entry("12:04:30", "lookup · done", detail.take(80)), state.steps.first())
        assertEquals("Hidden", state.steps.last().detail)
        assertEquals(ActivityState.Entry("12:06", "PC", "Hidden"), state.notifications.single())
    }

    @Test
    fun parsesEmptyResponses() {
        assertEquals(ActivityState(emptyList(), emptyList(), emptyList()),
            ActivityModel.parse(JSONObject(), JSONObject(), 1_001))
    }
}
