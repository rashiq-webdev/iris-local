package com.jarvis.local

import org.json.JSONObject

/**
 * The pure parts of watching the PC's camera (no Android types, so unit tests run them). Protocol (jarvis_server/camera.py):
 * the PC sends one JSON text message {"type":"config","width","height","fps","camera"}, then one binary message per
 * picture, each a whole JPEG. The phone sends nothing at all (the PC treats any message from it as an error and closes).
 */
internal object PcCamCodec {
    const val MAX_FRAME = 400_000   // the PC's own limit (cam_stream.MAX_FRAME); anything bigger is not from the PC camera

    data class Config(val width: Int, val height: Int, val fps: Int, val camera: String)

    /** The PC's start message, or null when it is not a camera config with a sane picture size. */
    fun parseConfig(text: String): Config? = try {
        val o = JSONObject(text)
        val w = o.optInt("width"); val h = o.optInt("height"); val fps = o.optInt("fps")
        if (o.optString("type") == "config" && w in 1..4096 && h in 1..4096 && fps in 1..60)
            Config(w, h, fps, o.optString("camera").take(60)) else null
    } catch (_: Exception) { null }

    /** True for a binary message that looks like one whole JPEG (starts FF D8 FF, ends FF D9, within the size limit). */
    fun looksLikeJpeg(data: ByteArray): Boolean =
        data.size in 4..MAX_FRAME && data[0] == 0xFF.toByte() && data[1] == 0xD8.toByte() && data[2] == 0xFF.toByte() &&
            data[data.size - 2] == 0xFF.toByte() && data[data.size - 1] == 0xD9.toByte()

    /** The server's close text when it is plain and short, else a message by close code. Never raw error detail. */
    fun endMessage(code: Int, reason: String, heardPicture: Boolean): String {
        val plain = reason.trim().takeIf { it.isNotEmpty() && it.length <= 120 && it.none { c -> c.isISOControl() } }
        return when {
            code == 4401 -> "Pair this phone again."
            plain != null -> plain
            code == 4403 || code == 401 || code == 403 -> "This phone isn't allowed to watch the PC camera."
            code == 1013 -> "Another phone is watching."
            heardPicture -> "The PC camera stopped."
            else -> "Couldn't reach your PC."
        }
    }
}
