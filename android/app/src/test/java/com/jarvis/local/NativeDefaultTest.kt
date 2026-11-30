package com.jarvis.local

import android.content.Intent
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeDefaultTest {
    @Test
    fun onlyAnOptedInLauncherTapOpensTheShell() {
        assertFalse(NativeDefault.shouldOpen(NativeDefault.DEFAULT, Intent.ACTION_MAIN, true, false, null))
        assertFalse(NativeDefault.shouldOpen(false, Intent.ACTION_MAIN, true, false, null))
        assertTrue(NativeDefault.shouldOpen(true, Intent.ACTION_MAIN, true, false, null))
        assertFalse(NativeDefault.shouldOpen(true, Intent.ACTION_MAIN, false, false, null))
        assertFalse(NativeDefault.shouldOpen(true, null, true, false, null))
    }

    @Test
    fun linksAndClassicTabRequestsStayInTheWebView() {
        assertFalse(NativeDefault.shouldOpen(true, Intent.ACTION_VIEW, false, true, null))
        assertFalse(NativeDefault.shouldOpen(true, Intent.ACTION_MAIN, true, true, null))
        for (tab in listOf("home", "screen", "pc")) {
            assertFalse(NativeDefault.shouldOpen(true, Intent.ACTION_MAIN, true, false, tab))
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
