package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test
import java.nio.ByteBuffer

class MirrorCodecTest {
    @Test fun sizesStayEvenAndWithinTheLimit() {
        assertEquals(580 to 1280, MirrorCodec.scaledSize(1264, 2780, 1280))   // the realme's screen (581.98, even)
        assertEquals(720 to 1280, MirrorCodec.scaledSize(720, 1280, 1280))
        assertEquals(1280 to 720, MirrorCodec.scaledSize(1920, 1080, 1280))
    }

    @Test fun theCodecStringComesFromTheSps() {
        // A Baseline SPS as the PC's x264 writes it (profile 0x42, constraints 0xC0, level 0x1E).
        val config = byteArrayOf(0, 0, 0, 1, 0x67, 0x42, 0xC0.toByte(), 0x1E, 0x11, 0, 0, 0, 1, 0x68, 0x01)
        assertEquals("avc1.42C01E", MirrorCodec.codecString(config))
        assertEquals("", MirrorCodec.codecString(byteArrayOf(0, 0, 1, 0x65, 0x01)))
    }

    @Test fun messagesMatchThePcsFormat() {
        val packed = MirrorCodec.pack(JSONObject().put("key", true), byteArrayOf(9, 8, 7))
        val buffer = ByteBuffer.wrap(packed)
        val size = buffer.int
        val head = String(packed, 4, size, Charsets.UTF_8)
        assertEquals(true, JSONObject(head).getBoolean("key"))
        assertEquals(listOf<Byte>(9, 8, 7), packed.takeLast(3))
    }
}
