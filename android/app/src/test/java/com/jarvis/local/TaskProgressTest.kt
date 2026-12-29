package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TaskProgressTest {
    private fun task(state: String, status: String, steps: String, more: String = "") = JSONObject(
        """{"enabled":true,"task":{"id":"t1","title":"open YouTube","state":"$state","status":"$status","plan":{"steps":[$steps]}$more}}""")

    private fun step(title: String, status: String, note: String = "") = """{"title":"$title","status":"$status","note":"$note"}"""

    @Test
    fun aRunningTaskSaysWhichStepItIsOn() {
        val view = TaskView.parse("t1", task("running", "running", listOf(step("Open Chrome", "done"), step("Search", "running"), step("Click", "pending")).joinToString(",")))!!
        assertEquals("Step 2 of 3", view.headline)
        assertEquals(listOf(TaskStep.Mark.Done, TaskStep.Mark.Working, TaskStep.Mark.Waiting), view.steps.map { it.mark })
        assertFalse(view.ended)
        assertFalse(view.canRetry)
    }

    @Test
    fun beforeThePlanItSaysSo() {
        assertEquals("Working out the steps\u2026", TaskView.parse("t1", task("running", "running", ""))!!.headline)
    }

    @Test
    fun aFailedTaskSaysWhatDidNotWorkAndNothingLooksBusy() {
        val view = TaskView.parse("t1", task("failed", "incomplete", listOf(step("Open Chrome", "done"), step("Click", "failed", "retries used up: open_website: the page did not load"),
            step("Old way", "skipped"), step("Play", "pending"), step("Cut off", "running")).joinToString(",")))!!
        assertEquals("Not finished: 1 of 4 steps done", view.headline)
        assertEquals(listOf(TaskStep.Mark.Done, TaskStep.Mark.Failed, TaskStep.Mark.Skipped, TaskStep.Mark.Skipped), view.steps.map { it.mark })
        assertEquals("The page did not load", view.steps[1].note)
        assertTrue(view.canRetry)
    }

    @Test
    fun aQuestionIsShownWhileItWaitsAndNotAfter() {
        val ask = ""","approval":{"id":"a1","summary":"Open Chrome"}"""
        val waiting = TaskView.parse("t1", task("waiting_approval", "waiting_approval", step("Open Chrome", "running"), ask))!!
        assertEquals("Waiting for your OK", waiting.headline)
        assertEquals("a1", waiting.approvalId)
        assertNull(TaskView.parse("t1", task("failed", "blocked", step("Open Chrome", "blocked"), ask))!!.approvalId)
    }

    @Test
    fun anUnreachablePcKeepsTheCardAndAnOffSwitchEndsIt() {
        assertNull(TaskView.parse("t1", null))
        assertNull(TaskView.parse("t1", JSONObject("""{"error":"busy"}""")))
        assertTrue(TaskView.parse("t1", JSONObject("""{"enabled":false}"""))!!.ended)
    }

    @Test
    fun theChatRemembersItsTaskAlsoWhenOpenedAgainAndRetried() {
        val chat = AiState().addUserMessage("do two things").applyReply(JSONObject("""{"reply":"Started.","task":"t1"}"""))
        assertEquals(listOf("t1"), chat.tasks)
        assertEquals(listOf("t2"), chat.retriedTask("t1", "t2").tasks)
        assertEquals(listOf("t1"), AiState.resumed(listOf(ChatLine("you", "do two things"), ChatLine("jarvis", "Started.", task = "t1"))).tasks)
        assertTrue(AiState().addUserMessage("hi").applyReply(JSONObject("""{"reply":"Hello"}""")).tasks.isEmpty())
    }

    @Test
    fun toolsOfThisQuestionOnly() {
        val status = JSONObject("""{"steps":[{"tool":"","event":"request","details":"old"},{"tool":"open_app","event":"done"},
            {"tool":"","event":"request","details":"find my notes"},{"tool":"search_files","event":"running"},{"tool":"search_files","event":"done"},
            {"tool":"read_file","event":"approved to run"},{"tool":"read_file","event":"running"}]}""")
        val steps = TurnSteps.parse(status, "find my notes")
        assertEquals(listOf("Search files", "Read file"), steps.map { it.title })
        assertEquals(listOf(TaskStep.Mark.Done, TaskStep.Mark.Working), steps.map { it.mark })
        assertTrue(TurnSteps.parse(status, "something else").isEmpty())   // the status has not caught up yet
        assertTrue(TurnSteps.parse(null, "x").isEmpty())
    }
}
