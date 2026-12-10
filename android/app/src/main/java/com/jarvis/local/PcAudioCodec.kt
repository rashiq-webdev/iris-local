package com.jarvis.local

import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The pure parts of listening to the PC's microphone or system sound (no Android types, so unit tests run them):
 * the PC's start message, the packets, the Opus headers MediaCodec needs, the acknowledgement text, and the plain
 * words for why a stream ended. Protocol: the PC sends a JSON config, this phone answers "ready", then each binary
 * message is a 4-byte big-endian sequence number followed by one Opus packet (20 ms, 48 kHz stereo), and each is
 * answered with "ack <sequence>" (the PC keeps at most [WINDOW] unacknowledged).
 */
internal object PcAudioCodec {
    const val RATE = 48_000
    const val CHANNELS = 2
    const val SAMPLES = 960          // per packet: 20 ms
    const val WINDOW = 16            // the PC's limit of packets in flight
    const val MAX_PACKET = 4_000     // an Opus packet is far smaller; anything bigger is not from the PC
    const val PRE_SKIP = 0           // the PC's encoder output is decoded from its first packet, like the web page does
    const val SEEK_PREROLL_NS = 80_000_000L

    data class Config(val sampleRate: Int, val channels: Int, val samples: Int)
    class Packet(val seq: Long, val opus: ByteArray)

    /** The PC's start message, or null when it is not the Opus 48 kHz stereo 20 ms stream this screen plays. */
    fun parseConfig(text: String): Config? = try {
        val o = JSONObject(text)
        if (o.optString("type") == "config" && o.optString("codec") == "opus" && o.optInt("sampleRate") == RATE &&
            o.optInt("numberOfChannels") == CHANNELS && o.optInt("samples") == SAMPLES) Config(RATE, CHANNELS, SAMPLES) else null
    } catch (_: Exception) { null }

    /** One binary message: 4-byte big-endian sequence, then a non-empty Opus packet. Null when malformed. */
    fun parsePacket(data: ByteArray): Packet? {
        if (data.size <= 4 || data.size - 4 > MAX_PACKET) return null
        val seq = ByteBuffer.wrap(data, 0, 4).order(ByteOrder.BIG_ENDIAN).int.toLong() and 0xFFFFFFFFL
        return Packet(seq, data.copyOfRange(4, data.size))
    }

    fun ack(seq: Long): String = "ack $seq"

    /** The 19-byte OpusHead identification header (RFC 7845): version 1, channels, pre-skip, rate, gain 0, mapping family 0. */
    fun opusHead(channels: Int = CHANNELS, preSkip: Int = PRE_SKIP, rate: Int = RATE): ByteArray =
        ByteBuffer.allocate(19).order(ByteOrder.LITTLE_ENDIAN)
            .put("OpusHead".toByteArray(Charsets.US_ASCII)).put(1).put(channels.toByte())
            .putShort(preSkip.toShort()).putInt(rate).putShort(0).put(0).array()

    /** MediaCodec's csd-1 and csd-2 for Opus: a nanosecond count as a native-order (little-endian) 64-bit integer. */
    fun nanos(value: Long): ByteArray = ByteBuffer.allocate(8).order(ByteOrder.LITTLE_ENDIAN).putLong(value).array()

    /** The server's close text when it is plain and short, else a message by close code. Never raw error detail. */
    fun endMessage(code: Int, reason: String, what: String, heardAudio: Boolean): String {
        val plain = reason.trim().takeIf { it.isNotEmpty() && it.length <= 120 && it.none { c -> c.isISOControl() } }
        return when {
            code == 4401 -> "Pair this phone again."
            plain != null -> plain
            code == 4403 || code == 401 || code == 403 -> "This phone isn't allowed to hear the $what."
            heardAudio -> "The $what stopped."
            else -> "Couldn't reach your PC."
        }
    }
}
