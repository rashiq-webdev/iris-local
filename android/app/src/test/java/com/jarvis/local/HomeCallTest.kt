package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException

class HomeCallTest {
    private var tries = 0
    private var checks = 0
    private val late = SocketTimeoutException("read timed out")

    private fun run(method: String, there: Boolean, vararg answers: Any): Any =
        HomeCall.run(method, { checks++; there }) { answers[tries++].let { if (it is IOException) throw it else it } }

    @Test fun anAnswerInTimeNeedsNoCheck() {
        assertEquals("ok", run("GET", true, "ok"))
        assertEquals(1 to 0, tries to checks)
    }

    @Test fun aLateReadIsAskedAgainOnTheSameRouteWhenThePcIsThere() {
        assertEquals("ok", run("GET", true, late, "ok"))
        assertEquals(2 to 1, tries to checks)
    }

    @Test fun twiceLateMeansABusyPcNotABrokenWifi() {
        val error = assertThrows(HomeCall.SlowPc::class.java) { run("GET", true, late, late) }
        assertSame(late, error.timeout)
        assertEquals(2, tries)
    }

    @Test fun aLateReadWithoutASignOfLifeIsARouteFailure() {
        assertSame(late, assertThrows(SocketTimeoutException::class.java) { run("GET", false, late) })
        assertEquals(1, tries)
    }

    @Test fun aPostIsNeverSentTwice() {
        for (method in listOf("POST", "PUT", "DELETE")) {
            tries = 0
            assertThrows(HomeCall.SlowPc::class.java) { run(method, true, late, "ran twice") }
            assertEquals(method, 1, tries)
        }
        tries = 0
        assertThrows(SocketTimeoutException::class.java) { run("POST", false, late, "ran twice") }
        assertEquals(1, tries)
    }

    @Test fun otherErrorsAreRouteFailuresAtOnce() {
        val unreachable = Jarvis.LanUnreachable(SocketTimeoutException("connect timed out"))
        assertSame(unreachable, assertThrows(IOException::class.java) { run("GET", true, unreachable) })
        tries = 0
        val reset = ConnectException("reset")
        assertSame(reset, assertThrows(IOException::class.java) { run("GET", true, reset) })
        tries = 0
        assertSame(reset, assertThrows(IOException::class.java) { run("GET", true, late, reset) })  // broke in between
        assertEquals(1, checks)
    }
}
