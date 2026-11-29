package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The phone hides one-time codes exactly like the PC: both run tests/fixtures/redaction.json. */
class NotifyRedactTest {
    private fun fixtures(): File {
        var dir: File? = File("").absoluteFile
        while (dir != null) {
            val candidate = File(dir, "tests/fixtures/redaction.json")
            if (candidate.isFile) return candidate
            dir = dir.parentFile
        }
        throw IllegalStateException("tests/fixtures/redaction.json not found")
    }

    @Test fun theSharedCases() {
        val cases = JSONObject(fixtures().readText(Charsets.UTF_8)).getJSONArray("cases")
        assertTrue(cases.length() >= 10)
        for (i in 0 until cases.length()) {
            val case = cases.getJSONObject(i)
            assertEquals(case.getString("in"), case.getString("out"), NotifyRedact.redact(case.getString("in")))
        }
    }

    @Test fun whatLeavesThePhone() {
        val own = "com.jarvis.local"
        assertNull(JarvisNotifications.describe(own, own, "k", "Jarvis", "t", "x", false, false, false))  // no loops
        assertNull(JarvisNotifications.describe(own, "com.x8bit.bitwarden", "k", "Bitwarden", "t", "x", false, false, false))
        assertNull(JarvisNotifications.describe(own, "com.spotify", "k", "Spotify", "t", "x", true, false, false))  // ongoing
        assertNull(JarvisNotifications.describe(own, "com.whatsapp", "k", "WhatsApp", "t", "x", false, true, false))  // summary
        val secret = JarvisNotifications.describe(own, "com.whatsapp", "k", "WhatsApp", "Amma", "hi", false, false, true)!!
        assertTrue(secret.getBoolean("hidden"))
        assertEquals("", secret.getString("text"))
        val normal = JarvisNotifications.describe(own, "com.bank", "k", "Bank", "OTP", "Your OTP is 482913.", false, false, false)!!
        assertEquals("Your OTP is ••••.", normal.getString("text"))
        assertFalse(normal.optBoolean("hidden"))
    }
}
