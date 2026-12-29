package com.jarvis.local

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.graphics.Matrix
import android.media.ExifInterface
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import java.io.ByteArrayOutputStream
import org.json.JSONArray
import org.json.JSONObject

/** One picture as it goes to the PC: a small JPEG, and for a still of a video its time in it (seconds). */
internal class ChatStill(val jpeg: ByteArray, val at: Double?)

/** A photo or a video put on a chat message. A video is sent as [stills]; its sound is not. */
internal class ChatAttachment(val video: Boolean, val thumb: ByteArray, val stills: List<ChatStill>) {
    /** For a message that is already answered: the small picture stays in the chat, the large ones leave the phone's memory. */
    fun light() = if (stills.isEmpty()) this else ChatAttachment(video, thumb, emptyList())
}

/**
 * Photos and a video in the chat (2026-12-28). They are made small on the phone, sent to the PC with the question
 * (POST /api/v1/chat/pictures) and looked at by the AI model on that PC. Nothing is saved on either side.
 */
internal object ChatPictures {
    const val PATH = "/api/v1/chat/pictures"
    const val MAX_ITEMS = 4
    const val MAX_STILLS = 8   // the PC takes no more pictures in one message
    const val TOO_MANY = "Up to $MAX_ITEMS photos or videos in one message. The rest were left out."
    const val UPDATE_PC = "Iris on your PC needs an update before it can look at pictures."
    private const val PHOTO_SIDE = 1280
    private const val STILL_SIDE = 640
    private const val THUMB_SIDE = 160

    class CantUse(message: String) : Exception(message)

    /** "a photo", "3 photos", "a video", "2 photos and a video": the same words the PC keeps in the chat history. */
    fun label(items: List<ChatAttachment>): String {
        val photos = items.count { !it.video }
        return listOfNotNull(
            when (photos) { 0 -> null; 1 -> "a photo"; else -> "$photos photos" },
            "a video".takeIf { items.any { it.video } },
        ).joinToString(" and ")
    }

    /** What is asked when the owner sends a picture without writing anything. */
    fun question(text: String, items: List<ChatAttachment>): String = text.trim().ifEmpty {
        when {
            items.isEmpty() -> ""
            items.all { it.video } -> "What happens in this video?"
            items.size == 1 -> "What is in this photo?"
            items.none { it.video } -> "What is in these photos?"
            else -> "What do these show?"
        }
    }

    /** [new] added to [now]: at most [MAX_ITEMS], one video. The sentence says what was left out, if anything. */
    fun add(now: List<ChatAttachment>, new: List<ChatAttachment>): Pair<List<ChatAttachment>, String?> {
        val out = now.toMutableList()
        var why: String? = null
        for (item in new) when {
            item.video && out.any { it.video } -> why = "One video at a time. The other one was left out."
            out.size >= MAX_ITEMS -> why = TOO_MANY
            else -> out += item
        }
        return out to why
    }

    /** Every photo, and as many of the video's stills as still fit, spread evenly over it. */
    fun chosen(items: List<ChatAttachment>): List<ChatStill> {
        val room = MAX_STILLS - items.filter { !it.video }.sumOf { it.stills.size }
        return items.flatMap { if (it.video) spread(it.stills, room) else it.stills }
    }

    fun <T> spread(all: List<T>, room: Int): List<T> =
        if (all.size <= room) all else List(maxOf(room, 0)) { all[((it + 0.5) * all.size / room).toInt()] }

    /** The middle of each of [count] equal parts, in microseconds: never the black first or last frame. */
    fun times(durationMs: Long, count: Int = MAX_STILLS): List<Long> =
        List(count) { ((it + 0.5) * durationMs * 1000 / count).toLong() }

    fun body(text: String, chatId: String, items: List<ChatAttachment>): JSONObject {
        val pictures = JSONArray()
        for (still in chosen(items)) pictures.put(JSONObject()
            .put("data", java.util.Base64.getEncoder().encodeToString(still.jpeg))
            .put("at", still.at ?: JSONObject.NULL))
        return JSONObject().put("text", text).put("lang", "en").put("chat_id", chatId).put("pictures", pictures)
    }

    /** Read one picked item. Slow (decodes pictures): not on the main thread. */
    fun load(context: Context, uri: Uri): ChatAttachment {
        val type = context.contentResolver.getType(uri).orEmpty()
        try {
            return if (type.startsWith("video/")) video(context, uri) else {
                val picture = photo(context, uri)
                ChatAttachment(false, jpeg(fit(picture, THUMB_SIDE), 80), listOf(ChatStill(jpeg(fit(picture, PHOTO_SIDE), 85), null)))
            }
        } catch (error: CantUse) {
            throw error
        } catch (_: Exception) {   // a cloud photo that isn't downloaded, a damaged file, an unknown format
            throw CantUse(if (type.startsWith("video/")) "That video couldn't be opened. Try another one." else "That photo couldn't be opened. Try another one.")
        } catch (_: OutOfMemoryError) {
            throw CantUse("That one is too large for this phone to open.")
        }
    }

    private fun photo(context: Context, uri: Uri): Bitmap {
        val resolver = context.contentResolver
        if (Build.VERSION.SDK_INT >= 28) return ImageDecoder.decodeBitmap(ImageDecoder.createSource(resolver, uri)) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val scale = PHOTO_SIDE.toFloat() / maxOf(info.size.width, info.size.height)
            if (scale < 1f) decoder.setTargetSize(maxOf(1, (info.size.width * scale).toInt()), maxOf(1, (info.size.height * scale).toInt()))
        }
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        resolver.openInputStream(uri).use { BitmapFactory.decodeStream(it, null, bounds) }
        val options = BitmapFactory.Options().apply {
            inSampleSize = 1
            while (maxOf(bounds.outWidth, bounds.outHeight) / (inSampleSize * 2) >= PHOTO_SIDE) inSampleSize *= 2
        }
        val picture = resolver.openInputStream(uri).use { BitmapFactory.decodeStream(it, null, options) }
            ?: throw CantUse("That photo couldn't be opened. Try another one.")
        val turn = when (resolver.openInputStream(uri)?.use { ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, 0) }) {
            ExifInterface.ORIENTATION_ROTATE_90 -> 90f
            ExifInterface.ORIENTATION_ROTATE_180 -> 180f
            ExifInterface.ORIENTATION_ROTATE_270 -> 270f
            else -> return picture
        }
        return Bitmap.createBitmap(picture, 0, 0, picture.width, picture.height, Matrix().apply { postRotate(turn) }, true)
    }

    private fun video(context: Context, uri: Uri): ChatAttachment {
        val reader = MediaMetadataRetriever()
        try {
            reader.setDataSource(context, uri)
            val length = reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull()?.takeIf { it > 0 }
                ?: throw CantUse("That video couldn't be opened. Try another one.")
            // An exact frame needs everything since the last full one decoded: worth it for a short clip, slow for a long one.
            val option = if (length <= 60_000) MediaMetadataRetriever.OPTION_CLOSEST else MediaMetadataRetriever.OPTION_CLOSEST_SYNC
            var thumb: ByteArray? = null
            val stills = times(length).mapNotNull { at ->
                val frame = (if (Build.VERSION.SDK_INT >= 27) reader.getScaledFrameAtTime(at, option, STILL_SIDE, STILL_SIDE)
                    else reader.getFrameAtTime(at, option)) ?: return@mapNotNull null
                if (thumb == null) thumb = jpeg(fit(frame, THUMB_SIDE), 80)
                ChatStill(jpeg(fit(frame, STILL_SIDE), 80), Math.round(at / 100_000.0) / 10.0)
            }
            return ChatAttachment(true, thumb ?: throw CantUse("That video couldn't be opened. Try another one."), stills)
        } finally {
            reader.release()
        }
    }

    private fun fit(picture: Bitmap, side: Int): Bitmap {
        val scale = side.toFloat() / maxOf(picture.width, picture.height)
        return if (scale >= 1f) picture else Bitmap.createScaledBitmap(picture,
            maxOf(1, (picture.width * scale).toInt()), maxOf(1, (picture.height * scale).toInt()), true)
    }

    private fun jpeg(picture: Bitmap, quality: Int): ByteArray =
        ByteArrayOutputStream().also { picture.compress(Bitmap.CompressFormat.JPEG, quality, it) }.toByteArray()
}
