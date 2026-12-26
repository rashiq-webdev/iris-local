package com.jarvis.local

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Sending files from the phone to a shared folder on the PC (Jarvis Connect C5): the PC's checked, resumable upload
 * (jarvis_core/connect_files.py) from native code, so the share sheet works without the app's window. The file is
 * read twice (once for its SHA-256, once to send it in 4 MB chunks); the PC refuses it if anything arrives damaged.
 */
object ShareUpload {
    const val CHUNK = 4 * 1024 * 1024

    data class Target(val id: String, val name: String)

    const val NOT_PAIRED = "This phone isn't paired with your PC yet. Open ${Branding.ASSISTANT} and tap Pair with PC, then share the file again."

    /** Why nothing can be sent, and what to do. [error]: what asking the PC for its folders threw; null when the PC answered
     *  (so it is the folder that is missing, not the PC). A certificate refusal keeps its own warning. */
    fun noInboxText(error: Exception?): String = when {
        error == null -> "Your PC has no folder this phone may send files to. On your PC, open ${Branding.DESKTOP_APP}, go to Devices, " +
            "then Files, and share a folder, then allow this phone to upload in My devices. Then share the file again."
        notTrusted(error) -> error.message ?: NOT_TRUSTED
        neverConnected(error) -> "Couldn't reach your PC. Check that it is on and connected, then share the file again."
        else -> "Couldn't check your PC's shared folders. Share the file again in a moment."
    }

    private const val NOT_TRUSTED = "Your PC's certificate was not trusted, so nothing was sent."

    private fun chain(error: Throwable) = generateSequence(error) { it.cause }.take(8)

    /** The PC's identity failed its check (the pinned certificate changed, or TLS refused it). Never worded as a dropped connection. */
    private fun notTrusted(error: Throwable) = chain(error).any {
        it is Jarvis.PinMismatch || it is javax.net.ssl.SSLException || it is java.security.cert.CertificateException
    }

    /** The network kind of failure: no connection, a timeout, an unknown name. */
    private fun neverConnected(error: Throwable) = chain(error).any {
        it is java.net.ConnectException || it is java.net.SocketTimeoutException || it is java.net.UnknownHostException ||
            it is java.net.NoRouteToHostException || it is java.net.SocketException
    }

    /** The title over the list of results: never "Done" when a file did not arrive. */
    fun doneTitle(sent: Int, failed: Int): String = when {
        failed == 0 -> if (sent == 1) "Sent to your PC" else "$sent files sent to your PC"
        sent == 0 -> "Not sent"
        else -> "$sent sent, $failed not sent"
    }

    /** One failed file's reason in plain words. Only a network failure is called a lost connection; a certificate refusal
     *  keeps its own warning, and a file this phone can't read is not blamed on the PC. */
    fun failureText(error: Exception): String = when {
        notTrusted(error) -> error.message ?: NOT_TRUSTED
        error is java.io.FileNotFoundException -> "this phone couldn't read the file."
        neverConnected(error) -> "the connection to your PC was lost. Check that the PC is on and connected, then share it again."
        else -> error.message ?: "it couldn't be sent."
    }

    /** Where shared files land: the folder the owner marked "phone inbox", else the first writable one. */
    fun chooseInbox(shares: JSONArray): Target? {
        var fallback: Target? = null
        for (i in 0 until shares.length()) {
            val share = shares.getJSONObject(i)
            if (!share.optBoolean("write") || !share.optBoolean("available", true)) continue
            val target = Target(share.getString("id"), share.optString("name"))
            if (share.optBoolean("inbox")) return target
            if (fallback == null) fallback = target
        }
        return fallback
    }

    /** A name the PC accepts: no path parts or characters Windows refuses, at most 200 characters. */
    fun safeName(raw: String?): String {
        val cleaned = (raw ?: "").substringAfterLast('/').substringAfterLast('\\')
            .replace(Regex("[\\\\/:*?\"<>|\\x00-\\x1f]"), "_").trim().trimEnd('.', ' ')
        return cleaned.ifEmpty { "shared-file" }.take(200)
    }

    fun describe(context: Context, uri: Uri): Pair<String, Long> {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)
            ?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val name = cursor.getString(0)
                    val size = if (cursor.isNull(1)) -1L else cursor.getLong(1)
                    return safeName(name) to size
                }
            }
        return safeName(uri.lastPathSegment) to -1L
    }

    private fun sha256(context: Context, uri: Uri): Pair<String, Long> {
        val digest = MessageDigest.getInstance("SHA-256")
        var total = 0L
        context.contentResolver.openInputStream(uri)?.use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
                total += read
            }
        } ?: throw IllegalStateException("The file can't be read.")
        return digest.digest().joinToString("") { "%02x".format(it) } to total
    }

    fun inbox(): Target? {
        val key = Jarvis.appContext?.let { Jarvis.deviceKey(it) } ?: return null
        val reply = Jarvis.call("/api/v1/connect/files", deviceKey = key, timeoutMs = 15_000)
        if (reply.status != 200) return null
        return chooseInbox(JSONObject(reply.body).getJSONArray("shares"))
    }

    /** Upload one file; progress(sent, total). Returns the name it got on the PC, or throws with the reason. */
    fun upload(context: Context, uri: Uri, target: Target, progress: (Long, Long) -> Unit): String {
        val key = Jarvis.deviceKey(context) ?: throw IllegalStateException("This phone isn't paired.")
        val (name, _) = describe(context, uri)
        val (hash, size) = sha256(context, uri)
        val start = Jarvis.call("/api/v1/connect/files/upload", "POST", JSONObject().put("share", target.id)
            .put("dir", "").put("name", name).put("size", size).put("sha256", hash).toString().toByteArray(),
            deviceKey = key, timeoutMs = 30_000)
        val begun = JSONObject(start.body.ifEmpty { "{}" })
        if (start.status != 200) throw IllegalStateException(begun.optString("error", "The PC said ${start.status}."))
        val id = begun.getString("id")
        var offset = begun.optLong("offset", 0L)  // a retry of the same file continues where the PC is
        fun giveUp(why: String): Nothing {
            try {
                Jarvis.call("/api/v1/connect/files/upload/$id/cancel", "POST", "{}".toByteArray(), deviceKey = key,
                    timeoutMs = 15_000)
            } catch (_: Exception) { }
            throw IllegalStateException(why)
        }
        context.contentResolver.openInputStream(uri)?.use { input ->
            var skipped = 0L
            while (skipped < offset) {
                val n = input.skip(offset - skipped)
                if (n <= 0) giveUp("The file can't be read.")
                skipped += n
            }
            val buffer = ByteArray(CHUNK)
            while (offset < size) {
                var filled = 0
                while (filled < CHUNK) {
                    val read = input.read(buffer, filled, CHUNK - filled)
                    if (read < 0) break
                    filled += read
                }
                if (filled == 0) break
                val reply = Jarvis.call("/api/v1/connect/files/upload/$id/chunk?offset=$offset", "POST",
                    buffer.copyOf(filled), "application/octet-stream", deviceKey = key, timeoutMs = 120_000)
                if (reply.status != 200) {
                    giveUp(JSONObject(reply.body.ifEmpty { "{}" }).optString("error", "The PC said ${reply.status}."))
                }
                offset = JSONObject(reply.body).getLong("offset")
                progress(offset, size)
            }
        } ?: throw IllegalStateException("The file can't be read.")
        val finish = Jarvis.call("/api/v1/connect/files/upload/$id/finish", "POST",
            JSONObject().put("conflict", "rename").toString().toByteArray(), deviceKey = key, timeoutMs = 120_000)
        val done = JSONObject(finish.body.ifEmpty { "{}" })
        if (finish.status != 200) giveUp(done.optString("error", "The PC said ${finish.status}."))
        return done.optString("name", name)
    }
}
