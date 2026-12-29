package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PcProblemTest {
    @Test fun neverShowsANumber() {
        for (status in 0..999) for (text in listOf(PcProblem.of(status), geminiProblem(status))) {
            assertFalse("$status: $text", text.any(Char::isDigit))
            assertTrue("$status: $text", text.endsWith("."))
        }
    }

    @Test fun thePcsOwnReasonWins() {
        assertEquals("Disk is full", PcProblem.reason("""{"error":"Disk is full"}""", 500))
        assertEquals(10, PcProblem.reason("""{"error":"${"x".repeat(50)}"}""", 500, 10).length)
    }

    @Test fun aServerErrorPageIsNotShown() {
        for (body in listOf(null, "", "<html>boom</html>", "[1]", "{}", """{"error":""}""", """{"error":5}""", """{"error":null}"""))
            assertEquals("$body", PcProblem.of(502), PcProblem.reason(body, 502))
    }

    @Test fun commonOnesSayWhatToDo() {
        assertTrue(PcProblem.of(401).contains("Pair it again"))
        assertTrue(PcProblem.of(403).contains("Devices"))
        assertTrue(PcProblem.of(404).contains("Update"))
        assertEquals("The PC is locked.", PcProblem.of(423))
        assertTrue(geminiProblem(403).contains("Google key"))
        assertTrue(geminiProblem(429).contains("limit"))
    }
}
