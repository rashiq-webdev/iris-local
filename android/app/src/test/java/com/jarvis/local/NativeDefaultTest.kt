package com.jarvis.local

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The redesigned native screens are the app (owner, 2026-12-02: "always use this new design"). */
class NativeDefaultTest {
    @Test
    fun aPairedPhoneAlwaysOpensTheNativeScreens() {
        assertTrue(NativeDefault.shouldOpen(paired = true, hasData = false, tab = null))  // launcher or a notification
    }

    @Test
    fun theHudPageOpensOnlyForWhatItAloneDoes() {
        assertFalse(NativeDefault.shouldOpen(paired = false, hasData = false, tab = null))  // pairing a new phone
        assertFalse(NativeDefault.shouldOpen(paired = true, hasData = true, tab = null))    // a pairing link
        for (tab in listOf("screen", "pc", "live")) {
            assertFalse(NativeDefault.shouldOpen(paired = true, hasData = false, tab = tab))  // a panel asked for
        }
    }

    @Test
    fun onlyAnUnreachablePcShowsTheOfflineBanner() {
        assertTrue(HomeState.Failed.UNREACHABLE.pcOffline)
        assertFalse(HomeState.Loading.pcOffline)
        assertFalse(HomeState.Failed.REJECTED.pcOffline)
        assertFalse(HomeState.Failed.INVALID_STATUS.pcOffline)
    }
}
