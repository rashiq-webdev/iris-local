package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Test

class BackNavTest {
    @Test fun topmostOverlayClosesFirst() {
        assertEquals(BackAction.CloseOverlay(BackLayer.PcFiles),
            BackNav.decide(setOf(BackLayer.PcLive, BackLayer.PcFiles), activityOpen = true, onHomeTab = false))
        assertEquals(BackAction.CloseOverlay(BackLayer.Help),
            BackNav.decide(setOf(BackLayer.Help, BackLayer.Privacy, BackLayer.IrisLive), false, true))
    }

    @Test fun thenActivityThenHomeThenExit() {
        assertEquals(BackAction.CloseActivity, BackNav.decide(emptySet(), activityOpen = true, onHomeTab = false))
        assertEquals(BackAction.GoHome, BackNav.decide(emptySet(), activityOpen = false, onHomeTab = false))
        assertEquals(BackAction.Exit, BackNav.decide(emptySet(), activityOpen = false, onHomeTab = true))
    }

    @Test fun everyLayerIsDistinctlyOrdered() {
        assertEquals(BackLayer.entries.size, BackLayer.entries.map { it.ordinal }.toSet().size)
    }
}
