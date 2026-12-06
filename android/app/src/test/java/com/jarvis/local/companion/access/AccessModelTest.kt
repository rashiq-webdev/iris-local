package com.jarvis.local.companion.access

import org.junit.Assert.*
import org.junit.Test

class AccessModelTest {
    @Test fun allowlistRejectsUnknownTargets() {
        assertNull(AccessTarget.fromId("../evil")); assertNull(AccessTarget.fromId(null)); assertNull(AccessTarget.fromId("shell"))
        assertEquals(AccessTarget.PAUSE, AccessTarget.fromId("pause"))
        assertTrue(AccessTarget.PAUSE.label.contains("emergency stop"))
    }

    @Test fun dynamicShortcutsEmptyWhileOff() {
        assertTrue(ShortcutPlan.dynamic(false, listOf("ask"), 15).isEmpty())
    }

    @Test fun dynamicShortcutsMirrorFavoritesDedupedCappedAndKnownOnly() {
        val r = ShortcutPlan.dynamic(true, listOf("voice", "voice", "bogus", "pause", "ask", "remote", "approvals"), 15)
        assertEquals(listOf(AccessTarget.VOICE, AccessTarget.ASK, AccessTarget.REMOTE, AccessTarget.APPROVALS), r)
        assertEquals(1, ShortcutPlan.dynamic(true, listOf("ask", "voice"), 6).size)  // 6 - 5 static = 1
        assertEquals(0, ShortcutPlan.dynamic(true, listOf("ask"), 4).size)
    }

    @Test fun shortcutPushRateLimit() {
        assertFalse(ShortcutPlan.shouldPush(1_000, 0, changed = false))
        assertTrue(ShortcutPlan.shouldPush(1_000, 0, changed = true))
        assertFalse(ShortcutPlan.shouldPush(5_000, 1_000, changed = true))
        assertTrue(ShortcutPlan.shouldPush(11_001, 1_000, changed = true))
        assertTrue(ShortcutPlan.shouldPush(500, 1_000, changed = true))  // clock went backwards: don't get stuck
    }

    @Test fun tileStates() {
        assertEquals(TileModel.Click.OPEN_ENABLE_SCREEN, TileModel.view(false, true, true).click)
        assertEquals(TileModel.State.INACTIVE, TileModel.view(false, true, true).state)
        val noPerm = TileModel.view(true, false, true)
        assertEquals(TileModel.Click.OPEN_ENABLE_SCREEN, noPerm.click); assertEquals(TileModel.State.INACTIVE, noPerm.state)
        assertEquals(TileModel.State.ACTIVE, TileModel.view(true, true, true).state)
        val hidden = TileModel.view(true, true, false)
        assertEquals(TileModel.State.INACTIVE, hidden.state); assertEquals(TileModel.Click.TOGGLE_ORB, hidden.click)
    }

    @Test fun widgetUnreadText() {
        assertEquals("0", WidgetModel.unreadText(-3)); assertEquals("7", WidgetModel.unreadText(7))
        assertEquals("99", WidgetModel.unreadText(99)); assertEquals("99+", WidgetModel.unreadText(100))
    }

    @Test fun widgetButtonsFavoritesFirstThenDefaults() {
        val small = WidgetModel.view(true, 2, listOf("approvals"), WidgetModel.Size.SMALL)
        assertEquals(listOf(AccessTarget.APPROVALS, AccessTarget.ASK, AccessTarget.VOICE), small.buttons.map { it.target })
        val wide = WidgetModel.view(true, 1, listOf("remote", "pause", "x"), WidgetModel.Size.WIDE)
        assertEquals(4, wide.buttons.size); assertEquals(AccessTarget.REMOTE, wide.buttons[0].target)
        assertFalse(wide.buttons.any { it.target == AccessTarget.PAUSE })
        assertEquals("1 unread", wide.caption)
    }

    @Test fun widgetOffShowsNoButtons() {
        val v = WidgetModel.view(false, 5, listOf("ask"), WidgetModel.Size.WIDE)
        assertTrue(v.buttons.isEmpty()); assertFalse(v.enabled)
    }

    @Test fun widgetRedrawsOnlyOnChange() {
        val a = WidgetModel.view(true, 1, emptyList(), WidgetModel.Size.SMALL)
        assertTrue(WidgetModel.changed(null, a))
        assertFalse(WidgetModel.changed(a, WidgetModel.view(true, 1, emptyList(), WidgetModel.Size.SMALL)))
        assertTrue(WidgetModel.changed(a, WidgetModel.view(true, 2, emptyList(), WidgetModel.Size.SMALL)))
    }
}
