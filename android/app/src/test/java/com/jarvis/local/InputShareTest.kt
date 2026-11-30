package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class InputShareTest {
    @Test fun decodesNetworkOrderAndUnsignedFields() {
        assertEquals(InputFrame(0xfedcba98L, 1, 0xabcd, 0x1234), InputFrame.decode("FEDCBA9801abcd1234"))
        assertEquals(InputFrame(1, 2, 231, 1), InputFrame.decode("000000010200e70001"))
        assertEquals(InputFrame(0xffffffffL, 5, 0, 0), InputFrame.decode("ffffffff0500000000"))
    }

    @Test fun rejectsMalformedEncodingAndInvalidPayloads() {
        val invalid = listOf(
            null, "", "00000001010000000", "+00000010100000000", "00000001010000000g",
            "000000000100000000", "000000010600000000", "000000010200740000",
            "000000010200040002", "000000010300000001", "000000010300040000",
            "000000010400100000", "000000010400010002", "000000010500000001")
        for (wire in invalid) assertNull(wire, InputFrame.decode(wire))
    }

    @Test fun interruptionReleasesOnceAndLaterFramesCannotReviveTheStream() {
        for (bad in listOf("000000020300010001", "000000010100000000",
            "000000040300010000", "broken")) {
            var releases = 0
            val receiver = InputReceiver(10, 10) { releases++ }
            assertEquals(1L, receiver.accept("000000010100090009", 10)?.seq)
            assertEquals(2L, receiver.accept("000000020300010001", 11)?.seq)
            assertNull(receiver.accept(bad, 12))
            assertTrue(receiver.closed)
            assertNull(receiver.accept("000000030300010000", 13))
            receiver.close()
            assertEquals(1, releases)
        }
    }

    @Test fun absoluteMovesShareTheCurrentDiscreteSequence() {
        var releases = 0
        val receiver = InputReceiver(10, 10) { releases++ }
        assertEquals(8, receiver.accept("000000010100080000", 0)?.a)
        assertEquals(4, receiver.accept("000000010100040003", 17)?.a)
        assertEquals(2L, receiver.accept("000000020300010001", 18)?.seq)
        assertEquals(9, receiver.accept("000000020100090000", 35)?.a)
        assertEquals(3L, receiver.accept("000000030300010000", 36)?.seq)
        assertNull(receiver.accept("000000050200040001", 37))
        assertTrue(receiver.closed)
        assertEquals(1, releases)
    }

    @Test fun requiresAnEntryMoveInsideBothPixelBounds() {
        for (frame in listOf("000000020100000000", "000000010200040001", "0000000101000a0000", "00000001010000000a")) {
            val receiver = InputReceiver(10, 10) {}
            assertNull(receiver.accept(frame, 0))
            assertTrue(receiver.closed)
        }
    }

    @Test fun idleDeadlineAndExplicitReleaseBothClose() {
        var releases = 0
        val receiver = InputReceiver(1, 1) { releases++ }
        assertEquals(1L, receiver.accept("000000010100000000", 10)?.seq)
        receiver.poll(IDLE_MS + 9)
        assertFalse(receiver.closed)
        assertNull(receiver.accept("000000020200040001", IDLE_MS + 10))
        assertTrue(receiver.closed)
        receiver.close()
        assertEquals(1, releases)
        val second = InputReceiver(1, 1) { releases++ }
        assertNull(second.accept("000000010500000000", 0))
        second.close()
        assertEquals(2, releases)
    }

    @Test fun burstLimitRefillAndUnbudgetedRelease() {
        val move = "000000010100000000"
        fun burst(): InputReceiver {
            val receiver = InputReceiver(1, 1) {}
            repeat(32) { assertEquals(1L, receiver.accept(move, 0)?.seq) }
            return receiver
        }
        val full = burst()
        assertNull(full.accept(move, 8))
        assertTrue(full.closed)
        val refilled = burst()
        assertEquals(1L, refilled.accept(move, 9)?.seq)
        val released = burst()
        assertNull(released.accept("000000020500000000", 0))
        assertTrue(released.closed)
    }
}
