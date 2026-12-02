package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Test

/** A PC that answered with an error is reported as such, never as "Couldn't reach the PC" (2026-12-02). */
class PhoneClipboardTest {
    @Test
    fun thePcsOwnReasonIsShown() {
        assertEquals("Clipboard sharing is off for this phone.",
            PhoneClipboard.errorOf("""{"error":"Clipboard sharing is off for this phone."}""", 409))
    }

    @Test
    fun aServerErrorWithoutJsonStillSaysThePcAnswered() {
        assertEquals("The PC couldn't do it (error 500).", PhoneClipboard.errorOf("Internal Server Error", 500))
        assertEquals("The PC couldn't do it (error 502).", PhoneClipboard.errorOf("", 502))
        assertEquals("The PC couldn't do it (error 403).", PhoneClipboard.errorOf("{}", 403))
    }
}
