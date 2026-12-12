package com.jarvis.local

import org.junit.Assert.assertTrue
import org.junit.Test

class LiveNetCheckTest {
    private fun v(phone: Int?, pc: Int?, link: Int?, reached: Boolean = true, lag: Int? = null) =
        LiveNetCheck.verdict(LiveNetCheck.Reading(phone, pc, link, reached), lag)

    @Test fun aSlowPhoneIsBlamedFirst() = assertTrue(v(900, 900, 900).contains("this phone's internet"))
    @Test fun noPhoneInternetIsBlamed() = assertTrue(v(null, 50, 50).contains("this phone's internet"))
    @Test fun aSlowPcInternetIsBlamedWhenThePhoneIsFine() = assertTrue(v(60, 800, 60).contains("PC's internet"))
    @Test fun aSlowLinkIsBlamedWhenBothInternetsAreFine() = assertTrue(v(60, 60, 700).contains("link between"))
    @Test fun aBusyPcWhenEverythingIsFastButTheViewLags() = assertTrue(v(60, 60, 60, lag = 2_500).contains("PC is probably busy"))
    @Test fun anUncheckedPcIsNotBlamed() = assertTrue(v(60, null, null, reached = false).contains("not checked"))
}
