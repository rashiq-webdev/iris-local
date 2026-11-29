package com.jarvis.local

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ContinuityTest {
    @Test fun onlyPlainWebLinksBecomeANotification() {
        assertTrue(Continuity.webLink("https://example.com/a?b=1"))
        assertTrue(Continuity.webLink("HTTP://example.com"))
        for (bad in listOf("javascript:alert(1)", "intent://x#Intent;end", "file:///sdcard/x", "https://user:pw@example.com",
                "content://media/1", "not a link", "")) {
            assertFalse(bad, Continuity.webLink(bad))
        }
    }
}
