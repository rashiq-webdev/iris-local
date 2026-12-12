package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Test

class PcPanTest {
    @Test fun notZoomedMeansNoPan() {
        assertEquals(0f to 0f, PcPan.clamp(50f, -30f, 400f, 800f, 1920, 1080, 1f))
    }

    @Test fun zoomedPictureCannotBeDraggedPastItsEdges() {
        // 1920x1080 in a 400x800 view fits at 400/1920 = 0.2083: 400 x 225 at zoom 1, 1000 x 562.5 at zoom 2.5.
        val (x, y) = PcPan.clamp(900f, 900f, 400f, 800f, 1920, 1080, 2.5f)
        assertEquals(300f, x, 0.01f)   // (1000 - 400) / 2
        assertEquals(0f, y, 0.01f)     // 562.5 is shorter than the 800 high view: it stays centred
        val (x2, _) = PcPan.clamp(-900f, 0f, 400f, 800f, 1920, 1080, 2.5f)
        assertEquals(-300f, x2, 0.01f)
    }

    @Test fun anUnmeasuredViewIsLeftAlone() {
        assertEquals(0f to 0f, PcPan.clamp(10f, 10f, 0f, 0f, 1920, 1080, 3f))
    }
}
