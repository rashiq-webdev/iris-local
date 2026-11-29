package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CallsTest {
    @Test fun thePhoneChecksNumbersAgain() {
        for (good in listOf("+91 98765 43210", "100", "044 2345 6789")) assertTrue(good, Calls.validNumber(good))
        for (bad in listOf("*#06#", "**21*9876543210#", "*99#", "12", "abc", "+1+2", "98765#", ""))
            assertFalse(bad, Calls.validNumber(bad))
    }

    @Test fun aReplyIsOfferedOnlyWhenTheNotificationHasOne() {
        val own = "com.jarvis.local"
        val withReply = JarvisNotifications.describe(own, "com.whatsapp", "k", "WhatsApp", "Amma", "hi", false, false, false, canReply = true)!!
        assertEquals(true, withReply.getBoolean("reply"))
        val secret = JarvisNotifications.describe(own, "com.whatsapp", "k", "WhatsApp", "Amma", "hi", false, false, true, canReply = true)!!
        assertFalse(secret.optBoolean("reply"))
    }
}
