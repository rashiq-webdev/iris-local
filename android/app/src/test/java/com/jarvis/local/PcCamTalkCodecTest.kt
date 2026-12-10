package com.jarvis.local

import org.junit.Assert.*
import org.junit.Test

class PcCamTalkCodecTest {
    private val camConfig = """{"type":"config","width":640,"height":480,"fps":8,"camera":"Integrated Camera"}"""
    private val jpeg = byteArrayOf(-1, -40, -1, -32, 1, 2, 3, -1, -39)

    @Test fun cameraConfigIsParsed() {
        assertEquals(PcCamCodec.Config(640, 480, 8, "Integrated Camera"), PcCamCodec.parseConfig(camConfig))
    }

    @Test fun cameraConfigRefusesNonsense() {
        assertNull(PcCamCodec.parseConfig(camConfig.replace("config", "hello")))
        assertNull(PcCamCodec.parseConfig(camConfig.replace("640", "0")))
        assertNull(PcCamCodec.parseConfig(camConfig.replace("\"fps\":8", "\"fps\":0")))
        assertNull(PcCamCodec.parseConfig("nope"))
    }

    @Test fun onlyWholeJpegsAreFrames() {
        assertTrue(PcCamCodec.looksLikeJpeg(jpeg))
        assertFalse(PcCamCodec.looksLikeJpeg(jpeg.copyOf(jpeg.size - 1)))   // cut off: no end marker
        assertFalse(PcCamCodec.looksLikeJpeg(byteArrayOf(1, 2, 3, 4, 5)))
        assertFalse(PcCamCodec.looksLikeJpeg(ByteArray(PcCamCodec.MAX_FRAME + 1) { -1 }))
    }

    @Test fun cameraCloseReasons() {
        assertEquals("Allow PC camera on the PC first.", PcCamCodec.endMessage(4403, "Allow PC camera on the PC first.", false))
        assertEquals("Pair this phone again.", PcCamCodec.endMessage(4401, "whatever", false))
        assertEquals("This phone isn't allowed to watch the PC camera.", PcCamCodec.endMessage(4403, "", false))
        assertEquals("Another phone is watching.", PcCamCodec.endMessage(1013, "", false))
        assertEquals("The PC camera stopped.", PcCamCodec.endMessage(1006, "", true))
        assertEquals("Couldn't reach your PC.", PcCamCodec.endMessage(-1, "", false))
        assertEquals("The PC camera stopped.", PcCamCodec.endMessage(1011, "x\ny", true))   // control characters are never shown
    }

    @Test fun talkConfigIsWhatThePcValidates() {
        val o = org.json.JSONObject(PcTalkCodec.configJson())
        assertEquals("config", o.getString("type")); assertEquals("opus", o.getString("codec"))
        assertEquals(48000, o.getInt("sampleRate")); assertEquals(1, o.getInt("numberOfChannels"))
    }

    @Test fun talkPacketIsBigEndianSequenceThenOpus() {
        assertArrayEquals(byteArrayOf(0, 0, 1, 2, 9, 8), PcTalkCodec.packet(258, byteArrayOf(9, 8)))
        assertArrayEquals(byteArrayOf(0, 0, 0, 0, 5), PcTalkCodec.packet(1L shl 32, byteArrayOf(5)))   // wraps at 2^32
        assertArrayEquals(byteArrayOf(-1, -1, -1, -1, 5), PcTalkCodec.packet(0xFFFFFFFFL, byteArrayOf(5)))
    }

    @Test fun talkRefusesEmptyOrOversizedPackets() {
        assertNull(PcTalkCodec.packet(0, ByteArray(0)))
        assertNull(PcTalkCodec.packet(0, ByteArray(PcTalkCodec.MAX_PACKET + 1)))
        assertNotNull(PcTalkCodec.packet(0, ByteArray(PcTalkCodec.MAX_PACKET)))
    }

    @Test fun talkDropsPacketsWhenTheBacklogIsTooBig() {
        assertTrue(PcTalkCodec.mayQueue(0)); assertTrue(PcTalkCodec.mayQueue(32_000)); assertFalse(PcTalkCodec.mayQueue(32_001))
    }

    @Test fun talkCloseReasons() {
        assertEquals("The PC's speakers are muted in Windows. Unmute them on the PC, then try again.",
            PcTalkCodec.endMessage(4403, "The PC's speakers are muted in Windows. Unmute them on the PC, then try again.", false))
        assertEquals("Pair this phone again.", PcTalkCodec.endMessage(4401, "", false))
        assertEquals("This phone isn't allowed to talk through the PC.", PcTalkCodec.endMessage(4403, "", false))
        assertEquals("Another phone is talking through the PC.", PcTalkCodec.endMessage(1013, "", false))
        assertEquals("Talking through the PC stopped.", PcTalkCodec.endMessage(1006, "", true))
        assertEquals("Couldn't reach your PC.", PcTalkCodec.endMessage(-1, "", false))
    }
}
