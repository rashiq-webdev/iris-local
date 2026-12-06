package com.jarvis.local.companion.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class GestureClassifierTest {
    private val cfg = GestureConfig(touchSlopPx = 10f, longPressMs = 400, doubleTapMs = 250)

    @Test fun singleTapFiresAfterDoubleTapWindow() {
        val g = GestureClassifier(cfg)
        assertTrue(g.onDown(0, 50f, 50f).isEmpty())
        assertTrue(g.onUp(60, 50f, 50f).isEmpty())          // waits for a possible second tap
        assertEquals(310L, g.nextDeadline())
        assertTrue(g.onTime(200).isEmpty())
        assertEquals(listOf(GestureEvent.Tap), g.onTime(310))
        assertNull(g.nextDeadline())
    }

    @Test fun twoQuickTapsAreADoubleTap() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f); g.onUp(50, 50f, 50f)
        g.onDown(150, 52f, 51f)
        assertEquals(listOf(GestureEvent.DoubleTap), g.onUp(200, 52f, 51f))
        assertNull(g.nextDeadline())                         // no stray single tap afterwards
    }

    @Test fun secondTapTooLateGivesTwoSeparateTaps() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f); g.onUp(50, 50f, 50f)
        val first = g.onDown(400, 50f, 50f)                  // the first tap fires when the new touch arrives late
        assertEquals(listOf(GestureEvent.Tap), first)
        assertTrue(g.onUp(450, 50f, 50f).isEmpty())
        assertEquals(listOf(GestureEvent.Tap), g.onTime(700))
    }

    @Test fun secondTapFarAwayIsNotADoubleTap() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f); g.onUp(50, 50f, 50f)
        assertEquals(listOf(GestureEvent.Tap), g.onDown(100, 300f, 300f))
    }

    @Test fun tapIsImmediateWhenDoubleTapUnused() {
        val g = GestureClassifier(cfg.copy(doubleTapEnabled = false))
        g.onDown(0, 5f, 5f)
        assertEquals(listOf(GestureEvent.Tap), g.onUp(40, 5f, 5f))
    }

    @Test fun longPressFiresOnceAndSuppressesTap() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f)
        assertEquals(400L, g.nextDeadline())
        assertTrue(g.onTime(399).isEmpty())
        assertEquals(listOf(GestureEvent.LongPress), g.onTime(400))
        assertTrue(g.onUp(600, 50f, 50f).isEmpty())
        assertNull(g.nextDeadline())
    }

    @Test fun smallJitterDoesNotCancelLongPress() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f)
        assertTrue(g.onMove(100, 55f, 52f).isEmpty())
        assertEquals(listOf(GestureEvent.LongPress), g.onTime(400))
    }

    @Test fun movingBeyondSlopStartsADragAndCancelsLongPress() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f)
        val ev = g.onMove(50, 80f, 50f)
        assertEquals(GestureEvent.DragStart(50f, 50f), ev[0])
        assertEquals(GestureEvent.DragMove(80f, 50f), ev[1])
        assertNull(g.nextDeadline())
        assertTrue(g.onTime(1000).isEmpty())
        assertEquals(listOf(GestureEvent.DragMove(90f, 60f)), g.onMove(100, 90f, 60f))
        assertEquals(listOf(GestureEvent.DragEnd(90f, 60f)), g.onUp(900, 90f, 60f))
    }

    @Test fun dragAfterFirstTapDropsPendingTap() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 50f, 50f); g.onUp(40, 50f, 50f)
        g.onDown(100, 50f, 50f); g.onMove(130, 120f, 50f)
        assertTrue(g.onTime(600).isEmpty())
    }

    @Test fun fastFlingTowardDockedEdgeIsSwipe() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 100f, 100f, docked = Edge.RIGHT)
        g.onMove(20, 130f, 101f); g.onMove(40, 170f, 102f)
        val end = g.onUp(60, 200f, 102f)                      // 100 px in 60 ms, toward the right edge
        assertEquals(listOf(GestureEvent.DragEnd(200f, 102f), GestureEvent.SwipeToEdge), end)
    }

    @Test fun flingAwayFromDockedEdgeIsOnlyADrag() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 200f, 100f, docked = Edge.RIGHT)
        g.onMove(20, 160f, 100f); g.onMove(40, 120f, 100f)
        assertEquals(listOf(GestureEvent.DragEnd(100f, 100f)), g.onUp(60, 100f, 100f))
    }

    @Test fun slowDragTowardEdgeIsNotASwipe() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 100f, 100f, docked = Edge.LEFT)
        var x = 100f
        for (t in 100..2000 step 100) { x -= 5f; g.onMove(t.toLong(), x, 100f) }
        assertEquals(1, g.onUp(2100, x, 100f).size)
    }

    @Test fun mostlyVerticalFlingIsNotASwipe() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 100f, 100f, docked = Edge.RIGHT)
        g.onMove(20, 120f, 300f); g.onMove(40, 150f, 500f)
        assertEquals(1, g.onUp(60, 180f, 700f).size)
    }

    @Test fun badgeTapIsSeparateAndHasNoLongPressOrDoubleTap() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 80f, 10f, badge = true)
        assertNull(g.nextDeadline())                    // nothing to wake the main thread for while the finger rests
        assertTrue(g.onTime(500).isEmpty())
        assertEquals(listOf(GestureEvent.BadgeTap), g.onUp(600, 80f, 10f))
    }

    @Test fun cancelEndsDragWithoutAction() {
        val g = GestureClassifier(cfg)
        g.onDown(0, 0f, 0f); g.onMove(10, 50f, 50f)
        assertEquals(listOf(GestureEvent.Cancelled), g.onCancel())
        assertTrue(g.onUp(20, 50f, 50f).isEmpty())
        assertTrue(g.onCancel().isEmpty())
    }

    @Test fun strayUpAndMoveDoNothing() {
        val g = GestureClassifier(cfg)
        assertTrue(g.onMove(0, 1f, 1f).isEmpty())
        assertTrue(g.onUp(1, 1f, 1f).isEmpty())
        assertTrue(g.onTime(5).isEmpty())
    }
}
