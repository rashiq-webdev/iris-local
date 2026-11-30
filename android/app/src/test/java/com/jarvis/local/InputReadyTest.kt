package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class InputReadyTest {
    @Test
    fun readyBodyUsesMeasuredPixelsInTheirCurrentOrientation() {
        for ((width, height) in listOf(1080 to 2400, 2400 to 1080)) {
            val display = InputDisplay(width, height, densityDpi = 420, rotation = 1)
            assertEquals(
                mapOf("session" to "abc", "version" to 1, "width" to width, "height" to height),
                display.readyBody("abc")
            )
        }
    }

    @Test
    fun halfTurnInvalidatesTheSessionGeometryEvenWhenDimensionsMatch() {
        val original = InputDisplay(1080, 2400, densityDpi = 420, rotation = 0)
        assertFalse(original == original.copy(rotation = 2))
    }

    @Test(expected = IllegalArgumentException::class)
    fun emptyDisplayCannotReportReady() {
        InputDisplay(0, 2400, densityDpi = 420, rotation = 0)
    }
}
