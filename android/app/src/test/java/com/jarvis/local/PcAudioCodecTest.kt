package com.jarvis.local

import org.junit.Assert.*
import org.junit.Test

class PcAudioCodecTest {
    private val config = """{"type":"config","codec":"opus","sampleRate":48000,"numberOfChannels":2,"samples":960,"description":""}"""

    @Test fun acceptsTheOpusConfigTheServerSends() {
        assertEquals(PcAudioCodec.Config(48000, 2, 960), PcAudioCodec.parseConfig(config))
    }

    @Test fun refusesAnythingElse() {
        assertNull(PcAudioCodec.parseConfig(config.replace("opus", "mp4a.40.2")))   // AAC: the web page's fallback, not played here
        assertNull(PcAudioCodec.parseConfig(config.replace("48000", "44100")))
        assertNull(PcAudioCodec.parseConfig(config.replace("960", "1024")))
        assertNull(PcAudioCodec.parseConfig(config.replace("\"numberOfChannels\":2", "\"numberOfChannels\":1")))
        assertNull(PcAudioCodec.parseConfig(config.replace("config", "hello")))
        assertNull(PcAudioCodec.parseConfig("not json"))
    }

    @Test fun packetIsBigEndianSequenceThenOpus() {
        val p = PcAudioCodec.parsePacket(byteArrayOf(0, 0, 1, 2, 9, 8, 7))!!
        assertEquals(258L, p.seq)
        assertArrayEquals(byteArrayOf(9, 8, 7), p.opus)
        assertEquals("ack 258", PcAudioCodec.ack(p.seq))
    }

    @Test fun sequenceAboveTheSignedRangeStaysPositive() {
        val p = PcAudioCodec.parsePacket(byteArrayOf(-1, -1, -1, -1, 5))!!
        assertEquals(4294967295L, p.seq)
        assertEquals("ack 4294967295", PcAudioCodec.ack(p.seq))   // the server accepts digits only
    }

    @Test fun malformedPacketsAreRefused() {
        assertNull(PcAudioCodec.parsePacket(ByteArray(0)))
        assertNull(PcAudioCodec.parsePacket(byteArrayOf(0, 0, 0, 1)))                  // no Opus bytes
        assertNull(PcAudioCodec.parsePacket(ByteArray(4 + PcAudioCodec.MAX_PACKET + 1)))
        assertNotNull(PcAudioCodec.parsePacket(ByteArray(4 + PcAudioCodec.MAX_PACKET)))
    }

    @Test fun opusHeadIsTheRfc7845Header() {
        val head = PcAudioCodec.opusHead()
        assertEquals(19, head.size)
        assertEquals("OpusHead", String(head, 0, 8, Charsets.US_ASCII))
        assertEquals(1, head[8].toInt())                       // version
        assertEquals(2, head[9].toInt())                       // channels
        assertEquals(0, (head[10].toInt() and 0xFF) or ((head[11].toInt() and 0xFF) shl 8))   // pre-skip, little-endian
        val rate = (head[12].toInt() and 0xFF) or ((head[13].toInt() and 0xFF) shl 8) or ((head[14].toInt() and 0xFF) shl 16) or ((head[15].toInt() and 0xFF) shl 24)
        assertEquals(48000, rate)
        assertEquals(0, head[16].toInt()); assertEquals(0, head[17].toInt())   // output gain
        assertEquals(0, head[18].toInt())                      // mapping family 0: plain stereo
        assertEquals(312, (PcAudioCodec.opusHead(preSkip = 312)[10].toInt() and 0xFF) or ((PcAudioCodec.opusHead(preSkip = 312)[11].toInt() and 0xFF) shl 8))
    }

    @Test fun nanosAreLittleEndianLong() {
        assertArrayEquals(byteArrayOf(0, 0xB4.toByte(), 0xC4.toByte(), 0x04, 0, 0, 0, 0), PcAudioCodec.nanos(80_000_000L))   // 0x04C4B400
        assertArrayEquals(ByteArray(8), PcAudioCodec.nanos(0))
    }

    @Test fun serverReasonIsShownAsPlainWords() {
        assertEquals("Allow PC microphone on the PC first.", PcAudioCodec.endMessage(4403, "Allow PC microphone on the PC first.", "PC microphone", false))
        assertEquals("PC microphone ended after 30 minutes.", PcAudioCodec.endMessage(1000, "PC microphone ended after 30 minutes.", "PC microphone", true))
    }

    @Test fun missingOrUnsafeReasonFallsBackByCode() {
        assertEquals("Pair this phone again.", PcAudioCodec.endMessage(4401, "", "PC sound", false))
        assertEquals("This phone isn't allowed to hear the PC sound.", PcAudioCodec.endMessage(4403, "", "PC sound", false))
        assertEquals("This phone isn't allowed to hear the PC sound.", PcAudioCodec.endMessage(403, "", "PC sound", false))
        assertEquals("The PC sound stopped.", PcAudioCodec.endMessage(1006, "", "PC sound", true))
        assertEquals("Couldn't reach your PC.", PcAudioCodec.endMessage(-1, "", "PC sound", false))
        assertEquals("Couldn't reach your PC.", PcAudioCodec.endMessage(1011, "bad\u0000text", "PC sound", false))
        assertEquals("Couldn't reach your PC.", PcAudioCodec.endMessage(1011, "x".repeat(121), "PC sound", false))
    }
}
