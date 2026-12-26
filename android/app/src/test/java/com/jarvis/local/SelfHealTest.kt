package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.ConnectException
import java.net.SocketTimeoutException

class SelfHealTest {
    private val endpoint = LanClient.Endpoint("192.168.1.7", 8766, "A".repeat(64))

    @After fun reset() { LanClient.setVerified(false); LanClient.useEndpointForTest(null); LanClient.markDown(-1_000_000) }

    // ---- root cause (proved): a probe that worked did not end an earlier "down" mark ------------------------------
    @Test fun aWorkingProbeEndsAnEarlierDownMark() {
        LanClient.useEndpointForTest(endpoint)
        LanClient.markDown(10 * 60_000L)           // e.g. the Wi-Fi was still joining, or the PC's guard refused once
        assertNull(LanClient.current(null))
        LanClient.setVerified(true)                // the signed probe now succeeds: the PC answers on the home Wi-Fi
        assertNotNull("the home route must be usable as soon as a probe proves it", LanClient.current(null))
        assertFalse(LanClient.isDown())
    }

    @Test fun aFailedProbeStillKeepsItOff() {
        LanClient.useEndpointForTest(endpoint)
        LanClient.setVerified(true)
        LanClient.markDown(60_000L)
        assertNull(LanClient.current(null))
        assertTrue(LanClient.isDown())
    }

    // ---- the PC's guard said no: rest briefly, longer while it keeps saying no --------------------------------------
    @Test fun aRefusalRestsShortlyAndGrowsToFiveMinutes() {
        assertEquals(listOf(30_000L, 60_000L, 120_000L, 240_000L, 300_000L, 300_000L), (1..6).map(RecoveryPolicy::refusedWait))
        assertEquals(300_000L, RecoveryPolicy.refusedWait(1000))
    }

    @Test fun refusalsInARowGrowTheRestAndAWorkingProbeEndsIt() {
        LanClient.useEndpointForTest(endpoint)
        LanClient.setVerified(true)
        val now = System.currentTimeMillis()
        assertEquals(30_000L, LanClient.markRefused(now))
        assertNull(LanClient.current(null))
        assertEquals("refused together counts once", 30_000L, LanClient.markRefused(now + 500))
        assertEquals(60_000L, LanClient.markRefused(now + 31_000))
        LanClient.setVerified(true)
        assertNotNull(LanClient.current(null))
        assertEquals(30_000L, LanClient.markRefused(now + 32_000))
    }

    // ---- the live view's way to the PC ------------------------------------------------------------------------------
    @Test fun theLiveViewMovesHomeOnceProvenButNotToAWifiThatKeepsFailing() {
        assertTrue(LiveRoute.moveHome(onHome = false, homeProven = true, failures = 1))
        assertFalse(LiveRoute.moveHome(onHome = true, homeProven = true, failures = 0))
        assertFalse(LiveRoute.moveHome(onHome = false, homeProven = false, failures = 0))
        assertFalse(LiveRoute.moveHome(onHome = false, homeProven = true, failures = LiveRoute.MAX_HOME_FAILURES))
    }

    @Test fun theLiveViewLeavesHomeWhenItFailedAndNotWhenItWasStopped() {
        assertTrue(LiveRoute.leaveHome(-1, frames = 0))      // no connection
        assertTrue(LiveRoute.leaveHome(4403, frames = 50))   // the guard closed it: the saved address gives the real answer
        assertTrue(LiveRoute.leaveHome(403, frames = 0))
        assertFalse(LiveRoute.leaveHome(-1, frames = 50))    // a drop: the usual reconnect
        assertFalse(LiveRoute.leaveHome(4000, frames = 0))   // stopped on purpose
        assertFalse(LiveRoute.leaveHome(4010, frames = 0))   // no video on this PC: pictures instead
    }

    @Test fun nothingIsUsedUntilProbed() {
        LanClient.useEndpointForTest(endpoint)
        assertNull(LanClient.current(null))
    }

    // ---- recovery pacing ------------------------------------------------------------------------------------------
    @Test fun theFirstRequestRunsAtOnce() {
        assertEquals(RecoveryPolicy.Decision.RunNow, RecoveryPolicy.decide(1_000_000, 0, 0, false))
    }

    @Test fun burstsAreSpacedOut() {
        val now = 1_000_000L
        assertEquals(RecoveryPolicy.Decision.WaitMs(10_000), RecoveryPolicy.decide(now, now - 5_000, 0, false))
        assertEquals(RecoveryPolicy.Decision.RunNow, RecoveryPolicy.decide(now, now - 15_000, 0, false))
    }

    @Test fun failuresBackOffButNeverBeyondFiveMinutes() {
        assertEquals(15_000L, RecoveryPolicy.gap(0))
        assertEquals(30_000L, RecoveryPolicy.gap(1))
        assertEquals(60_000L, RecoveryPolicy.gap(2))
        assertEquals(5 * 60_000L, RecoveryPolicy.gap(8))
        assertTrue((0..50).all { RecoveryPolicy.gap(it) in 15_000L..300_000L })
        assertTrue((1..50).all { RecoveryPolicy.gap(it) >= RecoveryPolicy.gap(it - 1) })  // never faster after a failure
    }

    @Test fun retryNowIsQuickButNotATightLoop() {
        val now = 1_000_000L
        assertEquals(RecoveryPolicy.Decision.RunNow, RecoveryPolicy.decide(now, now - 4_000, 6, true))
        assertEquals(RecoveryPolicy.Decision.WaitMs(2_000), RecoveryPolicy.decide(now, now - 1_000, 6, true))
    }

    @Test fun onlyARealGenerationChangeTriggers() {
        assertTrue(RecoveryPolicy.generationChanged("aaa", "bbb"))
        assertFalse(RecoveryPolicy.generationChanged("aaa", "aaa"))
        assertFalse(RecoveryPolicy.generationChanged("", "bbb"))   // no baseline yet: the next sync sets it, no loop
        assertFalse(RecoveryPolicy.generationChanged("aaa", ""))   // an old PC that does not say: nothing to compare
    }

    // ---- route order ----------------------------------------------------------------------------------------------
    private val tunnel = "https://pc.duckdns.org"
    private val tailscale = "https://pc.tail1234.ts.net"
    private val home = "https://192.168.1.7:8766"

    @Test fun kindsAreRecognised() {
        assertEquals(RoutePlan.HOME, RoutePlan.kindOf(home))
        assertEquals(RoutePlan.TUNNEL, RoutePlan.kindOf(tunnel))
        assertEquals(RoutePlan.TAILSCALE, RoutePlan.kindOf(tailscale))
        assertEquals(RoutePlan.TAILSCALE, RoutePlan.kindOf("https://100.101.102.103:8443"))
        assertEquals(RoutePlan.OTHER, RoutePlan.kindOf("https://example.com"))
        assertEquals(RoutePlan.OTHER, RoutePlan.kindOf("https://8.8.8.8"))
    }

    @Test fun alternatesAreOnlyAddressesThePcToldThePhone() {
        val saved = JSONObject().put("paired_at", tailscale).put("vpn_base", tunnel)
            .put("known", JSONArray(listOf(tailscale, home, tunnel, "https://evil.example.com")))
        // "evil" is in this list only because the test put it there: alternates() trusts the saved list, which only
        // ConnectSync.learnAddresses writes (authenticated, pinned phones only). Tunnel, Tailscale, other; never a home address
        // (that route is LanClient's, with its probe and the PC's refusal header).
        assertEquals(listOf(tunnel, "https://evil.example.com"), RoutePlan.alternates(saved, tailscale))
        assertEquals(listOf(tunnel, tailscale, "https://evil.example.com"), RoutePlan.alternates(saved, "https://nothing-saved.example.com", 3))
        assertFalse(RoutePlan.alternates(saved, tunnel).any { RoutePlan.kindOf(it) == RoutePlan.HOME })
        assertTrue(RoutePlan.alternates(JSONObject(), tailscale).isEmpty())
    }

    @Test fun orderIsSavedAddressThenTheOthers() {
        assertEquals(listOf(tailscale, tunnel), RoutePlan.order(tailscale, listOf(tunnel), null, 0, 1_000))
    }

    @Test fun aFallbackThatJustWorkedGoesFirstForAWhile() {
        val now = 10_000_000L
        assertEquals(listOf(tunnel, tailscale), RoutePlan.order(tailscale, listOf(tunnel), tunnel, now - 60_000, now))
        // after five minutes the saved address is tried first again (it may be back)
        assertEquals(listOf(tailscale, tunnel), RoutePlan.order(tailscale, listOf(tunnel), tunnel, now - 6 * 60_000, now))
        // a remembered address that is not a known alternate is never invented
        assertEquals(listOf(tailscale, tunnel), RoutePlan.order(tailscale, listOf(tunnel), "https://other", now, now))
    }

    @Test fun aPostIsNeverRetriedUnlessNothingWasSent() {
        assertTrue(RoutePlan.mayRetryElsewhere("GET", java.io.IOException("x")))
        assertTrue(RoutePlan.mayRetryElsewhere("POST", ConnectException("refused")))
        assertTrue(RoutePlan.mayRetryElsewhere("POST", java.io.IOException("wrapped", java.net.UnknownHostException("h"))))
        assertFalse(RoutePlan.mayRetryElsewhere("POST", SocketTimeoutException("read timed out")))
        assertFalse(RoutePlan.mayRetryElsewhere("POST", java.io.IOException("reset")))
    }

    // ---- the walk Jarvis.call makes ---------------------------------------------------------------------------------
    @Test fun aGetFallsThroughToTheNextRoute() {
        val tried = mutableListOf<String>()
        val answer = RoutePlan.walk(listOf(tailscale, tunnel), "GET") { address ->
            tried += address
            if (address == tailscale) throw java.io.IOException("timeout") else "ok from $address"
        }
        assertEquals("ok from $tunnel", answer)
        assertEquals(listOf(tailscale, tunnel), tried)
    }

    @Test fun aPostThatMayHaveReachedThePcIsNotRunTwice() {
        val tried = mutableListOf<String>()
        try {
            RoutePlan.walk(listOf(tailscale, tunnel), "POST") { address -> tried += address; throw SocketTimeoutException("read timed out") }
            org.junit.Assert.fail("should have thrown")
        } catch (_: SocketTimeoutException) { }
        assertEquals(listOf(tailscale), tried)
    }

    @Test fun aPostThatNeverConnectedMovesOn() {
        val answer = RoutePlan.walk(listOf(tailscale, tunnel), "POST") { address ->
            if (address == tailscale) throw ConnectException("refused") else "sent"
        }
        assertEquals("sent", answer)
    }

    @Test fun aCertificateMismatchStopsTheWalk() {
        val tried = mutableListOf<String>()
        try {
            RoutePlan.walk(listOf(home, tunnel, tailscale), "GET") { address -> tried += address; throw Jarvis.PinMismatch("192.168.1.7:8766") }
            org.junit.Assert.fail("should have thrown")
        } catch (error: Jarvis.PinMismatch) {
            assertTrue(error.message!!.contains("isn't the one this phone paired with"))
        }
        assertEquals("a mismatch must never be walked around", listOf(home), tried)
    }

    @Test fun whenEveryRouteFailsTheLastErrorIsThrown() {
        try {
            RoutePlan.walk(listOf(tailscale, tunnel), "GET") { address -> throw java.io.IOException("down $address") }
            org.junit.Assert.fail("should have thrown")
        } catch (error: java.io.IOException) { assertEquals("down $tunnel", error.message) }
    }

    @Test fun cookieOrKeylessCallsNeverLeaveTheSavedAddress() {
        val saved = JSONObject().put("vpn_base", tunnel)
        assertEquals(listOf(tailscale), RoutePlan.planFor(tailscale, null, null, saved, true, null, 0, 0))             // no device key
        assertEquals(listOf(tailscale), RoutePlan.planFor(tailscale, "key", "jarvis_call=1", saved, true, null, 0, 0))  // web cookie call
        assertEquals(listOf(tailscale), RoutePlan.planFor(tailscale, "key", null, saved, false, null, 0, 0))           // caller opted out
        assertEquals(listOf(tailscale), RoutePlan.planFor(tailscale, "key", null, null, true, null, 0, 0))             // no context
        assertEquals(listOf(tailscale, tunnel), RoutePlan.planFor(tailscale, "key", null, saved, true, null, 0, 0))
    }

    @Test fun aCertificateMismatchIsNotUnreachable() {
        // Jarvis.call rethrows PinMismatch before any fallback; the walk must not treat it as a retryable failure.
        val mismatch = Jarvis.PinMismatch("192.168.1.7:8766")
        assertTrue(mismatch.message!!.contains("isn't the one this phone paired with"))
    }

    // ---- what the app shows ---------------------------------------------------------------------------------------
    @Test fun statusNamesTheRoute() {
        assertEquals("Home Wi-Fi", RoutePlan.describe(true, RoutePlan.HOME, "online", 0).label)
        assertEquals("Tunnel", RoutePlan.describe(true, RoutePlan.TUNNEL, "online", 0).label)
        assertEquals("Tailscale", RoutePlan.describe(true, RoutePlan.TAILSCALE, "online", 0).label)
        assertEquals("Offline", RoutePlan.describe(true, RoutePlan.HOME, RoutePlan.OFFLINE, 0).label)
        assertEquals("Not connected", RoutePlan.describe(true, null, "online", 0).label)
        assertFalse(RoutePlan.describe(true, null, "online", 0).ok)
        assertEquals("Not paired", RoutePlan.describe(false, null, "online", 0).label)
    }
}
