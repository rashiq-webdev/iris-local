package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ClaudeCodexModelTest {
    private val id = "0123456789abcdef0123456789abcdef"
    private val long = "run " + "x".repeat(900)

    private fun status(item: String) = JSONObject("""{"claude_approvals":[$item]}""")

    @Test fun permissionPromptKeepsTheFullActionAndDefaultsToYesNo() {
        val prompt = ClaudeCodexModel.parseApprovals(status("""{"id":"$id","agent":"Codex","project":"desktop","tool":"Bash","action":"$long"}""")).single()
        assertEquals("Codex", prompt.agent)
        assertEquals(long, prompt.action)
        assertEquals("permission", prompt.kind)
        assertEquals(listOf("allow", "deny"), prompt.options.map { it.id })
    }

    @Test fun badIdsAreDropped() {
        assertTrue(ClaudeCodexModel.parseApprovals(status("""{"id":"nope","action":"x"}""")).isEmpty())
        assertTrue(ClaudeCodexModel.parseApprovals(null).isEmpty())
    }

    @Test fun serverOptionsAreUsedAsOffered() {
        val prompt = ClaudeCodexModel.parseApprovals(status(
            """{"id":"$id","options":[{"id":"allow","label":"Yes"},{"id":"allow_always","label":"Yes, don't ask again"},{"id":"deny","label":"No"}]}""")).single()
        assertEquals(listOf("Yes", "Yes, don't ask again", "No"), prompt.options.map { it.label })
        assertEquals("Claude Code", prompt.agent)
    }

    @Test fun decisionBodyMatchesTheNotificationButtonsPlusAnOptionalNote() {
        assertEquals(setOf("id", "decision"), ClaudeCodexModel.decisionBody(id, "allow").keys().asSequence().toSet())
        assertEquals("go on", ClaudeCodexModel.decisionBody(id, "deny", "  go on ").getString("message"))
    }

    @Test fun questionAnswersNeedEveryQuestionAndFollowMultiSelect() {
        val prompt = ClaudeCodexModel.parseApprovals(status("""{"id":"$id","kind":"question","questions":[
            {"question":"Which db?","options":[{"label":"pg"},{"label":"sqlite","description":"file"}]},
            {"question":"Which flags?","multiSelect":true,"options":[{"label":"a"},{"label":"b"}]}]}""")).single()
        assertEquals(2, prompt.questions.size)
        var picks = emptyMap<String, List<String>>()
        assertFalse(ClaudeCodexModel.answersComplete(prompt, picks))
        picks = ClaudeCodexModel.toggled(picks, prompt.questions[0], "pg")
        picks = ClaudeCodexModel.toggled(picks, prompt.questions[0], "sqlite")
        assertEquals(listOf("sqlite"), picks["Which db?"])
        picks = ClaudeCodexModel.toggled(picks, prompt.questions[1], "a")
        picks = ClaudeCodexModel.toggled(picks, prompt.questions[1], "b")
        assertTrue(ClaudeCodexModel.answersComplete(prompt, picks))
        val body = ClaudeCodexModel.answersBody(prompt, picks)
        assertEquals("sqlite", body.getJSONObject("answers").getString("Which db?"))
        assertEquals(2, body.getJSONObject("answers").getJSONArray("Which flags?").length())
        picks = ClaudeCodexModel.toggled(picks, prompt.questions[1], "a")
        picks = ClaudeCodexModel.toggled(picks, prompt.questions[1], "b")
        assertFalse(ClaudeCodexModel.answersComplete(prompt, picks))
    }

    @Test fun startTaskValidationAndBody() {
        assertEquals("Describe the task first.", ClaudeCodexModel.startProblem("   "))
        assertNull(ClaudeCodexModel.startProblem("a".repeat(3000)))
        assertTrue(ClaudeCodexModel.startProblem("a".repeat(3001))!!.contains("3000"))
        assertEquals("fix it", ClaudeCodexModel.startBody("  fix it ").getString("task"))
        assertTrue(ClaudeCodexModel.startBody("fix it").getBoolean("confirmed"))   // the PC's rule for claude.start (2026-12-29)
    }

    @Test fun startOutcomeShowsTheServersWordsPlainly() {
        assertTrue(ClaudeCodexModel.startOutcome(200, """{"ok":true,"note":"Working on it."}""").ok)
        assertEquals("Working on it.", ClaudeCodexModel.startOutcome(200, """{"ok":true,"note":"Working on it."}""").message)
        val trust = ClaudeCodexModel.startOutcome(400, """{"ok":false,"error":"Claude Code hasn't been trusted in X yet"}""")
        assertFalse(trust.ok); assertEquals("Claude Code hasn't been trusted in X yet", trust.message)
        assertEquals("Couldn't reach the PC.", ClaudeCodexModel.startOutcome(null, null).message)
        assertEquals(PcProblem.of(502), ClaudeCodexModel.startOutcome(502, "<html>").message)
    }

    @Test fun workingSessionsComeFirst() {
        fun s(name: String, state: String) = ActivityState.Session(name, null, state, null, null)
        assertEquals(listOf("w", "n", "i"), ClaudeCodexModel.ordered(listOf(s("i", "idle"), s("n", "needs_you"), s("w", "working"))).map { it.name })
    }
}
