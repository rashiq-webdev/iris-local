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
    fun claudeSessionsShowWhatTheyAreDoingWithTheOneThatNeedsYouFirst() {
        val status = JSONObject("""{"claude_code":[
            {"name":"Advisor Fable","project":"system32","state":"idle","needs":"Waiting for your next message","seconds_ago":4219},
            {"name":"rashi-awewucn-7c","project":"desktop","state":"working","tool":"Bash","detail":"Inspect the status","seconds_ago":1},
            {"name":"jarvis phone task","project":"local-jarvis","state":"needs_you","needs":"Approve: run npm test","seconds_ago":30}]}""")
        val sessions = ActivityModel.parse(null, status, 10_000).sessions
        assertEquals(listOf("jarvis phone task", "rashi-awewucn-7c", "Advisor Fable"), sessions.map { it.name })
        assertTrue(sessions[0].needsYou)
        assertEquals("Approve: run npm test", sessions[0].doing)
        assertTrue(sessions[1].working)
        assertEquals("Bash · Inspect the status", sessions[1].doing)
        assertEquals("Just now", sessions[1].updated)
        assertEquals("Waiting for your next message", sessions[2].doing)
        assertEquals("1 h ago", sessions[2].updated)
    }

    @Test
    fun collapsesFiveConsecutiveTasksAndKeepsNewestDetails() {
        val newest = """{"title":"Retry","state":"done","updated":990,"result":"retried","attempts":2}"""
        val older = """{"title":"Retry","state":"done","updated":800,"result":"older","attempts":1}"""
        val tasks = JSONObject("""{"tasks":[${(listOf(newest) + List(4) { older }).joinToString()}]}""")

        val row = ActivityModel.parse(tasks, null, 1_001).tasks.single()
        assertEquals(5, row.count)
        assertEquals("Retry", row.title)
        assertEquals("retried", row.summary)
        assertEquals("Just now", row.updated)
        assertEquals(2, row.attempts)
    }

    @Test
    fun keepsNonConsecutiveDuplicatesSeparate() {
        val tasks = JSONObject(
            """{"tasks":[{"title":"A","state":"done"},{"title":"A","state":"done"},
                         {"title":"B","state":"done"},{"title":"A","state":"done"}]}""",
        )

        val rows = ActivityModel.parse(tasks, null, 1_001).tasks
        assertEquals(listOf("A", "B", "A"), rows.map { it.title })
        assertEquals(listOf(2, 1, 1), rows.map { it.count })
    }

    @Test
    fun keepsConsecutiveTasksWithDifferentStatesSeparate() {
        val tasks = JSONObject(
            """{"tasks":[{"title":"Retry","state":"done"},{"title":"Retry","state":"running"}]}""",
        )

        val rows = ActivityModel.parse(tasks, null, 1_001).tasks
        assertEquals(listOf("Done", "Running"), rows.map { it.state })
        assertEquals(listOf(1, 1), rows.map { it.count })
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

    @Test
    fun sessionsCarryTheirIdAndCodexRowsAreListed() {
        val status = JSONObject("""{"claude_code":[
            {"name":"jarvis","project":"local-jarvis","state":"idle","session":"0b5a-41c2-9e7f","seconds_ago":5},
            {"name":"odd","project":"x","state":"idle","session":"bad id; rm"}],
          "codex":[{"session":"019a7c3e-aaaa-bbbb","project":"desktop","state":"working","step":"Running tests",
            "model":"gpt-6.2-sol","account":"me"}]}""")
        val sessions = ActivityModel.parse(null, status, 10_000).sessions
        val codex = sessions.first { it.kind == "codex" }
        assertEquals("Codex · desktop", codex.name)
        assertEquals("019a7c3e-aaaa-bbbb", codex.id)
        assertEquals("Running tests", codex.doing)
        assertEquals("working", sessions[0].state)  // working first
        assertEquals("0b5a-41c2-9e7f", sessions.first { it.name == "jarvis" }.id)
        assertEquals(null, sessions.first { it.name == "odd" }.id)  // never sent back as-is
    }
}
