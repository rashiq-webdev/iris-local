package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.security.cert.CertificateException
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLPeerUnverifiedException

/** A new phone's way to its PC: what a scan leads to, and what the owner is told when the PC can't be reached. */
class PairTroubleTest {
    private val pc = "my-pc.example.ts.net"

    @Test
    fun aScanOnANewPhoneIsUsedNotDropped() {
        val address = PairLink.parse("jarvis-connect://pair?v=2&pc=PC&a=$pc")!!
        val home = PairLink.parse("jarvis-connect://pair?v=2&s=${"S".repeat(32)}&pc=PC&fp=${"AB".repeat(32)}&a=192.168.1.20%3A8766")!!
        val secret = PairLink.parse("jarvis-connect://pair?v=1&s=${"S".repeat(32)}&pc=PC")!!
        for (hasAddress in listOf(false, true)) {
            assertEquals(ScanPlan.Next.TYPE_CODE, ScanPlan.of(address, hasAddress))
            assertEquals(ScanPlan.Next.PAIR_THERE, ScanPlan.of(home, hasAddress))
        }
        assertEquals(ScanPlan.Next.PAIR_HERE, ScanPlan.of(secret, true))
        assertEquals(ScanPlan.Next.NO_ADDRESS, ScanPlan.of(secret, false))
    }

    @Test
    fun tailscaleIsOnOnlyWithItsOwnTunnel() {
        val wifi = "wlan0" to listOf("192.168.1.5", "fe80::1%wlan0")
        assertEquals(PhoneTailscale.MISSING, TailscaleApp.stateOf(false, listOf(wifi)))
        assertEquals(PhoneTailscale.OFF, TailscaleApp.stateOf(true, listOf(wifi)))
        assertEquals(PhoneTailscale.OFF, TailscaleApp.stateOf(true, listOf(wifi, "tun0" to listOf("10.8.0.2"))))        // another VPN
        assertEquals(PhoneTailscale.OFF, TailscaleApp.stateOf(true, listOf("rmnet0" to listOf("100.80.1.2"))))          // the phone network
        assertEquals(PhoneTailscale.ON, TailscaleApp.stateOf(true, listOf(wifi, "tun1" to listOf("fd7a::1", "100.101.102.103"))))
    }

    @Test
    fun theReasonNamesWhatTheOwnerCanFix() {
        fun trouble(error: Exception?, tailscale: PhoneTailscale = PhoneTailscale.ON, host: String = pc) = PairTrouble.of(error, host, tailscale)
        assertEquals(PairTrouble.TAILSCALE_MISSING, trouble(UnknownHostException(), PhoneTailscale.MISSING))
        assertEquals(PairTrouble.TAILSCALE_OFF, trouble(SocketTimeoutException(), PhoneTailscale.OFF))
        assertEquals(PairTrouble.OTHER_ACCOUNT, trouble(UnknownHostException()))
        assertEquals(PairTrouble.PC_SILENT, trouble(SocketTimeoutException()))
        assertEquals(PairTrouble.NOT_OPEN, trouble(ConnectException("failed to connect: ECONNREFUSED (Connection refused)")))
        assertEquals(PairTrouble.NOT_READY, trouble(SSLHandshakeException("internal error")))
        assertEquals(PairTrouble.HOME_WIFI, trouble(SocketTimeoutException(), PhoneTailscale.MISSING, "192.168.1.20"))
        assertEquals(PairTrouble.UNKNOWN, trouble(SocketTimeoutException(), PhoneTailscale.MISSING, "pc.example.com"))
        assertEquals(PairTrouble.UNKNOWN, trouble(null))
    }

    @Test
    fun onlyACertificateThatWasShownAndRefusedIsASecurityWarning() {
        assertTrue(PairTrouble.certificateRefused(SSLHandshakeException("x").apply { initCause(CertificateException("no trust")) }))
        assertTrue(PairTrouble.certificateRefused(SSLPeerUnverifiedException("another name")))
        assertFalse(PairTrouble.certificateRefused(SSLHandshakeException("connection closed")))
    }

    @Test
    fun aRefusalKeepsItsReason() {
        fun result(status: Int, body: String) = SetupPairing.outcome(PairingFlow.failure(status, JSONObject(body)))
        assertEquals(SetupPairing.Result.WRONG_ACCOUNT, result(403, """{"reason": "account", "error": "x"}""").result)
        assertEquals(SetupPairing.Result.WRONG_ACCOUNT, result(401, """{"error": "Not signed in."}""").result)
        assertEquals(SetupPairing.Result.WRONG_CODE, result(403, """{"error": "That pairing code isn't right."}""").result)
        assertEquals(SetupPairing.Result.EXPIRED, result(410, "{}").result)
        val full = result(409, """{"error": "8 devices are already paired."}""")
        assertEquals(SetupPairing.Result.REFUSED, full.result)
        assertEquals("8 devices are already paired.", full.message)
        val asleep = SetupPairing.outcome(PairingFlow.Result(PairingFlow.Status.UNREACHABLE, trouble = PairTrouble.PC_SILENT))
        assertEquals(R.string.setup_trouble_pc_silent, SetupPairing.text(asleep))
    }

    @Test
    fun aPhoneThePcRemovedIsToldToPairAgain() {
        assertEquals(HomeState.Failed.NOT_ACCEPTED, homeFailure(401))
        assertEquals(HomeState.Failed.REJECTED, homeFailure(500))
    }

    @Test
    fun restrictedSettingsAreExplainedOnlyWhereAndroidHasThem() {
        assertFalse(SetupGuide.mayBeRestricted(SetupGuide.Step.PHONE_CONTROL, 32))
        assertTrue(SetupGuide.mayBeRestricted(SetupGuide.Step.PHONE_CONTROL, 33))
        assertTrue(SetupGuide.mayBeRestricted(SetupGuide.Step.PC_NOTIFICATIONS, 33))
        assertFalse(SetupGuide.mayBeRestricted(SetupGuide.Step.COMPANION, 34))
        assertTrue(SetupGuide.mayBeRestricted(SetupGuide.Step.COMPANION, 35))
        assertFalse(SetupGuide.mayBeRestricted(SetupGuide.Step.MICROPHONE, 35))
    }
}
