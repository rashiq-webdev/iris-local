package com.jarvis.local.companion.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.json.JSONObject
import org.junit.Test

class CompanionHostTest {
    @Test fun destinationFollowsTheServicesRule() {
        assertEquals(Destination.PC, DestinationRouter.route(aboutPc = true, strictLocalOnly = false, localModelReady = true))
        // strict local-only: nothing may go to the cloud, so the label says PC (the service sends it there)
        assertEquals(Destination.PC, DestinationRouter.route(aboutPc = false, strictLocalOnly = true, localModelReady = true))
        assertEquals(Destination.PHONE_THEN_CLOUD, DestinationRouter.route(false, false, true))
        assertEquals(Destination.CLOUD, DestinationRouter.route(false, false, false))
    }

    @Test fun cloudIsNeverTheLabelWhenStrictOrAboutPc() {
        for (pc in listOf(true, false)) for (strict in listOf(true, false)) for (model in listOf(true, false)) {
            val d = DestinationRouter.route(pc, strict, model)
            if (pc || strict) assertFalse("$pc $strict $model", d == Destination.CLOUD || d == Destination.PHONE_THEN_CLOUD)
        }
    }

    @Test fun shortcutUsability() {
        assertTrue(Shortcut("a", "A", "x", "d").usable)
        assertFalse(Shortcut("a", "A", "x", "d", unavailableReason = "Needs your PC").usable)
        assertTrue(ShortcutSource.BUILT_IN.shortcuts().all { it.usable })
        assertTrue(ShortcutSource.BUILT_IN.shortcuts().any { it.id == "hide" })
    }

    private fun parse(json: String) = AgentApproval.from(JSONObject(json))

    @Test fun parsesAPermissionPrompt() {
        val a = parse("""{"id":"p1","agent":"Claude Code","project":"web","kind":"permission","tool":"Bash","action":"npm test",
            "options":[{"id":"yes","label":"Yes"},{"id":"no","label":"No"}]}""")!!
        assertEquals("Claude Code wants to use Bash \u00B7 web", a.title)
        assertEquals("npm test", a.detail)
        assertEquals(listOf("yes" to "Yes", "no" to "No"), a.options)
        assertEquals(null, a.question)
    }

    @Test fun planUsesThePlanText() {
        val a = parse("""{"id":"p2","agent":"Codex","project":"","kind":"plan","plan":"Refactor X","options":[{"id":"go","label":"Start"}]}""")!!
        assertEquals("Codex wants to start its plan", a.title); assertEquals("Refactor X", a.detail)
    }

    @Test fun simpleQuestionAnswersByLabel() {
        val a = parse("""{"id":"q1","kind":"question","project":"p","questions":[{"question":"Which?","multiSelect":false,"options":[{"label":"A"},{"label":"B"}]}]}""")!!
        assertEquals("Which?", a.question); assertEquals(listOf("A" to "A", "B" to "B"), a.options)
    }

    @Test fun complexPromptsOpenTheAppInstead() {
        val multi = parse("""{"id":"q2","kind":"question","questions":[{"question":"?","multiSelect":true,"options":[{"label":"A"}]}]}""")!!
        assertTrue(multi.options.isEmpty()); assertEquals(null, multi.question)
        val two = parse("""{"id":"q3","kind":"question","questions":[{"question":"1","options":[{"label":"A"}]},{"question":"2","options":[{"label":"B"}]}]}""")!!
        assertTrue(two.options.isEmpty())
        val many = parse("""{"id":"p3","kind":"permission","tool":"x","action":"y","options":[{"id":"a","label":"A"},{"id":"b","label":"B"},{"id":"c","label":"C"},{"id":"d","label":"D"},{"id":"e","label":"E"}]}""")!!
        assertTrue(many.options.isEmpty())
    }

    @Test fun rejectsAMissingId() {
        assertEquals(null, parse("{\"kind\":\"permission\"}"))
        assertEquals(null, parse("{\"id\":\"  \"}"))
    }

    @Test fun emptyUpdateSourceIsSafe() {
        val s = UpdateSource.EMPTY
        assertEquals(0, s.unreadCount()); assertTrue(s.items(5).isEmpty())
        s.markRead("x"); s.markAllRead(); s.observe { }.close()
    }
}
