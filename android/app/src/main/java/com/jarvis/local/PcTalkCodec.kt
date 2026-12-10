package com.jarvis.local

import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The pure parts of talking through the PC's speakers (no Android types, so unit tests run them). Protocol
 * (jarvis_server/speak.py): the phone opens the socket and sends one JSON config, then binary messages, each a 4-byte
 * big-endian sequence number followed by one Opus packet (48 kHz, mono, 20 ms). There is no "ready" and no acknowledgement:
 * the PC never sends anything but its close code and reason, so the phone limits its own backlog ([MAX_QUEUED_BYTES]).
 */
internal object PcTalkCodec {
    const val RATE = 48_000
    const val CHANNELS = 1
    const val SAMPLES = 960              // per packet: 20 ms
    const val BITRATE = 64_000           // like the web page
    const val MAX_PACKET = 1_500         // the PC drops anything bigger
    const val MAX_QUEUED_BYTES = 32_000L // the web page's limit: never build up delay

    /** The first message, exactly what the PC's validator accepts. */
    fun configJson(): String = JSONObject().put("type", "config").put("codec", "opus")
        .put("sampleRate", RATE).put("numberOfChannels", CHANNELS).toString()

    /** One binary message: 4-byte big-endian sequence (wraps at 2^32), then the Opus packet. Null when the packet is empty or too big. */
    fun packet(seq: Long, opus: ByteArray): ByteArray? {
        if (opus.isEmpty() || opus.size > MAX_PACKET) return null
        val out = ByteBuffer.allocate(4 + opus.size).order(ByteOrder.BIG_ENDIAN)
        out.putInt((seq and 0xFFFFFFFFL).toInt()).put(opus)
        return out.array()
    }

    /** False when the socket already holds more than the allowed backlog: this packet is dropped, not queued. */
    fun mayQueue(queuedBytes: Long): Boolean = queuedBytes <= MAX_QUEUED_BYTES

    /** The server's close text when it is plain and short, else a message by close code. Never raw error detail. */
    fun endMessage(code: Int, reason: String, wasTalking: Boolean): String {
        val plain = reason.trim().takeIf { it.isNotEmpty() && it.length <= 120 && it.none { c -> c.isISOControl() } }
        return when {
            code == 4401 -> "Pair this phone again."
            plain != null -> plain
            code == 4403 || code == 401 || code == 403 -> "This phone isn't allowed to talk through the PC."
            code == 1013 -> "Another phone is talking through the PC."
            wasTalking -> "Talking through the PC stopped."
            else -> "Couldn't reach your PC."
        }
    }
}
