package com.jarvis.local

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.PersistableBundle
import org.json.JSONObject

/**
 * The phone's side of the shared clipboard (Jarvis Connect C7). Content never passes through the app's web page:
 * the page only asks, and gets back a short status. Copies from the PC are marked sensitive, so Android doesn't
 * show a preview of them on screen.
 */
object PhoneClipboard {
    private const val IS_SENSITIVE = "android.content.extra.IS_SENSITIVE"  // ClipDescription.EXTRA_IS_SENSITIVE

    fun put(context: Context, text: String) {
        val clip = ClipData.newPlainText("${Branding.ASSISTANT} PC", text)
        clip.description.extras = PersistableBundle().apply { putBoolean(IS_SENSITIVE, true) }
        context.getSystemService(ClipboardManager::class.java).setPrimaryClip(clip)
    }

    /** The phone's clipboard text (only works while the app is in front: Android's rule). */
    fun read(context: Context): String? {
        val clip = context.getSystemService(ClipboardManager::class.java).primaryClip ?: return null
        if (clip.itemCount == 0) return null
        return clip.getItemAt(0).coerceToText(context)?.toString()?.takeIf { it.isNotEmpty() }
    }

    /** Send text to the PC's clipboard. Returns a short status for the person (never the text). */
    fun sendToPc(context: Context, text: String): String {
        val key = Jarvis.deviceKey(context) ?: return "This phone isn't paired."
        val reply = Jarvis.call("/api/v1/connect/clipboard/pc", "POST",
            JSONObject().put("text", text.take(20_000)).toString().toByteArray(), deviceKey = key, timeoutMs = 15_000)
        return if (reply.status == 200) "Copied to the PC." else errorOf(reply.body, reply.status)
    }

    /** The PC's own reason when it refused or failed (a server error has no JSON body: that used to read as "Couldn't
     *  reach the PC" although the PC had answered, 2026-12-02). */
    internal fun errorOf(body: String, status: Int): String =
        try { JSONObject(body.ifEmpty { "{}" }).optString("error") } catch (_: org.json.JSONException) { "" }
            .ifBlank { "The PC couldn't do it (error $status)." }

    /** Copy the PC's clipboard onto the phone. Returns a short status (never the text). */
    fun getFromPc(context: Context): String {
        val key = Jarvis.deviceKey(context) ?: return "This phone isn't paired."
        val reply = Jarvis.call("/api/v1/connect/clipboard/pc", deviceKey = key, timeoutMs = 15_000)
        if (reply.status != 200) return errorOf(reply.body, reply.status)
        val body = JSONObject(reply.body.ifEmpty { "{}" })
        val text = body.optString("text")
        return when {
            text.isNotEmpty() -> { put(context, text); "Copied from the PC (${text.length} characters)." }
            body.has("held") -> "Not shared: ${body.optString("held")}."
            else -> "The PC's clipboard is empty."
        }
    }
}
