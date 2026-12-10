package com.jarvis.local

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import org.json.JSONException
import org.json.JSONObject

/**
 * The PC's shared folders, from the phone (Jarvis Connect C5), as plain calls for the native Files screen. Every call is
 * signed with this phone's device key (like the rest of the app); the PC checks the grant and the share again, and only
 * ever returns names, never paths. Call these off the main thread.
 */
internal object PcFilesClient {
    data class Share(val id: String, val name: String, val write: Boolean)
    data class Item(val name: String, val dir: Boolean, val size: Long, val cloud: Boolean)
    data class Listing(val items: List<Item>, val truncated: Boolean)

    sealed interface Preview {
        data class Text(val text: String, val truncated: Boolean) : Preview
        data class Image(val jpeg: ByteArray) : Preview
        data object None : Preview
    }

    sealed interface Result<out T> {
        data class Ok<T>(val value: T) : Result<T>
        data class Err(val message: String) : Result<Nothing>
    }

    /** A download bigger than this is not pulled into memory; the owner is told to use the PC or a smaller file. */
    const val MAX_DOWNLOAD_BYTES = 80L * 1024 * 1024

    private fun call(context: Context, path: String, binary: Boolean = false, timeoutMs: Int = 30_000): Jarvis.Reply? {
        val key = Jarvis.deviceKey(context) ?: return null
        return try { Jarvis.call(path, deviceKey = key, timeoutMs = timeoutMs, binary = binary) } catch (_: java.io.IOException) { null }
    }

    private fun query(share: String, path: String) =
        "share=${Uri.encode(share)}&path=${Uri.encode(path)}"

    private fun problem(reply: Jarvis.Reply?): String {
        if (reply == null) return "Couldn't reach your PC."
        val error = try { JSONObject(reply.body).optString("error") } catch (_: JSONException) { "" }
        return error.ifBlank { "Your PC couldn't do that (${reply.status})." }.take(200)
    }

    fun shares(context: Context): Result<List<Share>> {
        val reply = call(context, "/api/v1/connect/files")
        if (reply == null || reply.status != 200) return Result.Err(problem(reply))
        return try {
            val array = JSONObject(reply.body).getJSONArray("shares")
            Result.Ok((0 until array.length()).map { array.getJSONObject(it) }
                .filter { it.optBoolean("available", true) }
                .map { Share(it.getString("id"), it.optString("name", it.getString("id")), it.optBoolean("write")) })
        } catch (_: JSONException) { Result.Err("The PC's answer wasn't understood.") }
    }

    fun list(context: Context, share: String, path: String): Result<Listing> {
        val reply = call(context, "/api/v1/connect/files/list?" + query(share, path))
        if (reply == null || reply.status != 200) return Result.Err(problem(reply))
        return try {
            val json = JSONObject(reply.body)
            val array = json.getJSONArray("items")
            val items = (0 until array.length()).map { array.getJSONObject(it) }
                .filter { !it.optBoolean("hidden") }
                .map { Item(it.getString("name"), it.optBoolean("dir"), it.optLong("size"), it.optBoolean("cloud")) }
                .sortedWith(compareByDescending<Item> { it.dir }.thenBy { it.name.lowercase() })
            Result.Ok(Listing(items, json.optBoolean("truncated")))
        } catch (_: JSONException) { Result.Err("The PC's answer wasn't understood.") }
    }

    fun preview(context: Context, share: String, path: String): Result<Preview> {
        val reply = call(context, "/api/v1/connect/files/preview?" + query(share, path), binary = true)
        if (reply == null || reply.status != 200) return Result.Err(problem(reply))
        val bytes = reply.bytes
        if (bytes != null && bytes.size > 3 && bytes[0] == 0xFF.toByte() && bytes[1] == 0xD8.toByte()) return Result.Ok(Preview.Image(bytes))
        return try {
            val json = JSONObject(bytes?.toString(Charsets.UTF_8) ?: reply.body)
            if (json.optString("kind") == "text") Result.Ok(Preview.Text(json.optString("text"), json.optBoolean("truncated")))
            else Result.Ok(Preview.None)
        } catch (_: JSONException) { Result.Ok(Preview.None) }
    }

    /** Saves the file to the phone's Downloads folder; returns one sentence for the owner. */
    fun download(context: Context, share: String, path: String, rawName: String, size: Long): String {
        if (size > MAX_DOWNLOAD_BYTES) return "That file is too big to download here (over 80 MB)."
        val reply = call(context, "/api/v1/connect/files/download?" + query(share, path), binary = true, timeoutMs = 300_000)
        val bytes = reply?.bytes
        if (reply == null || reply.status !in 200..299 || bytes == null) return problem(reply)
        val name = ShareUpload.safeName(rawName)
        return try {
            if (Build.VERSION.SDK_INT >= 29) {
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, name)
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    ?: return "Couldn't create the file in Downloads."
                context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                    ?: return "Couldn't write the file."
                context.contentResolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            } else {
                val dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
                dir.mkdirs()
                java.io.File(dir, name).writeBytes(bytes)
            }
            "Saved $name to Downloads."
        } catch (e: Exception) { "Couldn't save the file: ${e.message ?: "unknown error"}" }
    }

    fun sizeText(n: Long): String = when {
        n >= 1_048_576 -> "%.1f MB".format(n / 1_048_576.0)
        n >= 1024 -> "${n / 1024} KB"
        else -> "$n B"
    }
}
