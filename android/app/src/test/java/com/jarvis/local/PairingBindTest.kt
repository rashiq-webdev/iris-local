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
        val snapshot = Iris.captureCallTarget(key, null,
            readPc = { assertTrue(Thread.holdsLock(Iris)); pc },
            readKey = { assertTrue(Thread.holdsLock(Iris)); key }, readSaved = { null },
            currentLan = { assertTrue(Thread.holdsLock(Iris)); lan },
        )
        pc = "https://b.example"
        key = "test-b"
        lan = LanClient.Endpoint("192.168.1.3", 8443, "B".repeat(64))

        val next = Iris.captureCallTarget(key, null, { pc }, { key }, { null }, { lan })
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
                Iris.captureCallTarget("test-a", null, { "https://b.example" }, { storedKey }) {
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
        val cookie = Iris.captureCallTarget("test-a", "cookie", { "https://a.example" }, { "test-a" }) {
            error("Unexpected LAN lookup")
        }
        assertNull(cookie.lan)
        val anonymous = Iris.captureCallTarget(null, null, { "https://a.example" }, { error("Unexpected key read") }) {
            error("Unexpected LAN lookup")
        }
        assertNull(anonymous.key)
        assertNull(anonymous.lan)
    }

    /** A is off, and the phone switches to B while A's home Wi-Fi is still timing out: A's key never goes to B's other addresses. */
    @Test
    fun fallbackAddressesStayWithThePcTheKeyBelongsTo() {
        fun told(vararg addresses: String) = org.json.JSONObject().put("known", org.json.JSONArray(addresses.toList()))
        var saved = told("https://a.tail1.ts.net", "https://a.example")
        val target = Iris.captureCallTarget("test-a", null, { "https://a.example" }, { "test-a" }, { saved }) { null }
        saved = told("https://b.tail1.ts.net", "https://b.example")
        assertEquals(listOf("https://a.example", "https://a.tail1.ts.net"), target.plan(null, true, "https://b.tail1.ts.net", 1_000, 2_000))
        assertEquals(listOf("https://a.example"), target.plan(null, false, null, 0, 0))
    }
}
