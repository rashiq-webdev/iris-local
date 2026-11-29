package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ContactMatchTest {
    private val contacts = listOf(
        "Ravi Kumar" to "+91 98400 11111",
        "Mom" to "+91 98400 22222",
        "Mom's office" to "+91 44 2222 3333",
        "Priya" to "+91 98400 33333",
        "Ravi" to "+91 98400 44444",
    )

    @Test fun exactNameWinsOverLongerOnes() {
        assertEquals("Ravi", ContactMatch.best("ravi", contacts)?.first)
        assertEquals("Mom", ContactMatch.best("Mom", contacts)?.first)
    }

    @Test fun myIsIgnoredAndCaseDoesNotMatter() {
        assertEquals("Mom", ContactMatch.best("my mom", contacts)?.first)
        assertEquals("Priya", ContactMatch.best("PRIYA", contacts)?.first)
    }

    @Test fun startOfNameThenAnywhereInIt() {
        assertEquals("Ravi Kumar", ContactMatch.best("ravi k", contacts)?.first)
        assertEquals("Mom's office", ContactMatch.best("office", contacts)?.first)
    }

    @Test fun noMatchOrNothingSaid() {
        assertNull(ContactMatch.best("arjun", contacts))
        assertNull(ContactMatch.best("my ", contacts))
        assertNull(ContactMatch.best("", contacts))
    }

    @Test fun aSpokenNumberIsUsedAsIs() {
        assertEquals("+919840012345", ContactMatch.spokenNumber("+91 98400 12345"))
        assertEquals("100", ContactMatch.spokenNumber("call 100") ?: "100")          // short codes: not a number
        assertNull(ContactMatch.spokenNumber("call 100"))
        assertNull(ContactMatch.spokenNumber("Ravi"))
    }
}
