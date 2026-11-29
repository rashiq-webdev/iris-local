package com.jarvis.local

import org.json.JSONObject
import java.nio.ByteBuffer

/** Small pure helpers for mirroring the phone's screen (Jarvis Connect C8); unit tested. */
object MirrorCodec {
    /** Even dimensions no larger than `longest` on the long side (H.264 encoders want even sizes). */
    fun scaledSize(width: Int, height: Int, longest: Int): Pair<Int, Int> {
        val scale = minOf(1.0, longest.toDouble() / maxOf(width, height))
        return (maxOf(2, (width * scale).toInt()) / 2 * 2) to (maxOf(2, (height * scale).toInt()) / 2 * 2)
    }

    /** WebCodecs' "avc1.PPCCLL" from the SPS in a codec-config buffer (Annex B), or "" without one. */
    fun codecString(config: ByteArray): String {
        var i = 0
        while (i + 4 < config.size) {
            val start = when {
                config[i] == 0.toByte() && config[i + 1] == 0.toByte() && config[i + 2] == 1.toByte() -> i + 3
                config[i] == 0.toByte() && config[i + 1] == 0.toByte() && config[i + 2] == 0.toByte() &&
                    config[i + 3] == 1.toByte() -> i + 4
                else -> -1
            }
            if (start >= 0 && start + 3 < config.size && (config[start].toInt() and 0x1F) == 7) {
                return "avc1.%02X%02X%02X".format(config[start + 1].toInt() and 0xFF, config[start + 2].toInt() and 0xFF,
                    config[start + 3].toInt() and 0xFF)
            }
            i++
        }
        return ""
    }

    /** One message to the PC: 4-byte big-endian header length, the JSON header, then the frame. */
    fun pack(header: JSONObject, payload: ByteArray): ByteArray {
        val head = header.toString().toByteArray(Charsets.UTF_8)
        return ByteBuffer.allocate(4 + head.size + payload.size).putInt(head.size).put(head).put(payload).array()
    }
}
