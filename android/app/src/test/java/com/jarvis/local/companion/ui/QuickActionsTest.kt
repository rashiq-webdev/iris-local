package com.jarvis.local.companion.ui

import android.content.Context
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class QuickActionsTest {
    private fun spec(actionId: String, question: String? = null) = object : QuickActionSpec {
        override val id = actionId; override val label = actionId; override val glyph = "x"; override val description = "d"
        override val feature: String? = null; override val confirm = question
        override fun run(context: Context) = QuickResult("ok")
    }

    @Test fun idsAreUniqueStartWithQaAndLookUpBack() {
        val ids = QuickActionCatalog.all.map { it.id }
        assertEquals(ids.size, ids.toSet().size)
        ids.forEach { assertTrue(it, it.startsWith("qa_")) }
        QuickActionCatalog.all.forEach { assertEquals(it, QuickActionCatalog.byId(it.id)) }
        assertNull(QuickActionCatalog.byId("qa_unknown")); assertNull(QuickActionCatalog.byId(null))
    }

    @Test fun clipboardActionsAreGatedByTheClipboardFeature() {
        val clip = QuickActionCatalog.all.filter { it.id.startsWith("qa_clip") }
        assertEquals(2, clip.size)
        clip.forEach { assertEquals("clipboard_sharing", it.feature) }
        assertTrue(QuickActionCatalog.byId("qa_clip_to_pc")!!.foreground)
        assertFalse(QuickActionCatalog.byId("qa_clip_from_pc")!!.foreground)
    }

    @Test fun emptyClipboardSaysSoAndSendsNothing() {
        var sent = false
        assertTrue(ClipboardActions.clipboardToPc(null) { sent = true; "sent" }.contains("empty"))
        assertFalse(sent)
        assertEquals("sent", ClipboardActions.clipboardToPc("abc") { "sent" })
        assertFalse(ClipboardActions.clipboardToPc("hunter2-secret") { "Copied to the PC." }.contains("hunter2"))
    }

    @Test fun anActionWithoutAQuestionRunsOnTheFirstTap() = assertTrue(QuickConfirm().tap(spec("a")))

    @Test fun aConsequentialActionNeedsASecondTapInTime() {
        var now = 1_000L
        val confirm = QuickConfirm { now }
        val lock = spec("lock", "Lock the PC?")
        assertFalse(confirm.tap(lock))
        now += 2_000; assertTrue(confirm.tap(lock))
        assertFalse(confirm.tap(lock))
        now += QuickConfirm.WINDOW_MS + 1; assertFalse(confirm.tap(lock))
        assertFalse(confirm.tap(spec("other", "Other?")))
        assertFalse(confirm.tap(lock))
    }

    @Test fun resultsAreBoundedAndCleaned() {
        val r = QuickResult("done\u0007", (1..30).map { "line $it\u0000" + "x".repeat(300) }).bounded()
        assertEquals(QuickResult.MAX_LINES, r.lines.size)
        assertTrue(r.lines.all { it.length <= 140 && it.none { c -> c.isISOControl() } })
        assertEquals("done", r.message)
    }
}
