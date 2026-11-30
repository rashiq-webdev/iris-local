package com.jarvis.local

import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class PairingBindTest {
    @Test
    fun requestKeepsBothRoutesAndKeyWhenAnotherPcBecomesVerified() {
        val lanA = LanClient.Endpoint("192.168.1.2", 8443, "A".repeat(64))
        var lan = lanA
        var pc = "https://a.example"
        var key = "test-a"
        val snapshot = Jarvis.captureCallTarget(key, null,
            readPc = { assertTrue(Thread.holdsLock(Jarvis)); pc },
            readKey = { assertTrue(Thread.holdsLock(Jarvis)); key },
            currentLan = { assertTrue(Thread.holdsLock(Jarvis)); lan },
        )
        pc = "https://b.example"
        key = "test-b"
        lan = LanClient.Endpoint("192.168.1.3", 8443, "B".repeat(64))

        val next = Jarvis.captureCallTarget(key, null, { pc }, { key }, { lan })
        assertEquals(pc, next.pc)
        assertSame(lan, next.lan)
        assertEquals("https://a.example", snapshot.pc)
        assertEquals("test-a", snapshot.key)
        assertSame(lanA, snapshot.lan)
    }

    @Test
    fun staleOrUnverifiableDeviceKeyIsRejectedBeforeLanSelection() {
        for (storedKey in listOf("test-b", null)) {
            try {
                Jarvis.captureCallTarget("test-a", null, { "https://b.example" }, { storedKey }) {
                    error("Unexpected LAN lookup")
                }
                fail("Accepted a key that did not match the stored key")
            } catch (error: IOException) {
                assertEquals("The PC address changed. Sign in again.", error.message)
            }
        }
    }

    @Test
    fun cookieAndAnonymousRequestsSkipLan() {
        val cookie = Jarvis.captureCallTarget("test-a", "cookie", { "https://a.example" }, { "test-a" }) {
            error("Unexpected LAN lookup")
        }
        assertNull(cookie.lan)
        val anonymous = Jarvis.captureCallTarget(null, null, { "https://a.example" }, { error("Unexpected key read") }) {
            error("Unexpected LAN lookup")
        }
        assertNull(anonymous.key)
        assertNull(anonymous.lan)
    }
}
