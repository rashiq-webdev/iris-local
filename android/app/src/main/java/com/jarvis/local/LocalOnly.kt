package com.jarvis.local

import android.content.Context
import org.json.JSONObject
import java.io.File

/**
 * Strict local-only mode on the phone (docs/intelligence/LOCAL_ONLY.md). The PC owns the setting and publishes it in
 * /app/connect-info as `local_only_mode`. The phone keeps the last explicit true/false it heard in a file (both app
 * processes read it) and fails closed: a failed fetch or a missing field never changes it, so a phone that last heard
 * ON stays ON when the PC is out of reach. While it is ON the phone never builds a Claude or Gemini client and never
 * uses a key; requests go to the PC's local brain over the existing authenticated path.
 *
 * Everything that decides something is a pure function (tested in LocalOnlyTest); the Context parts only read, write
 * and fetch.
 */
object LocalOnly {
    const val SENTENCE = "Local-only mode is on: this stays on your PC."
    private const val FILE = "local-only.txt"

    /** Where the phone brain may send a request. */
    enum class BrainPath { REFUSED, PC_CLAUDE, GEMINI, PHONE_KEY, NONE }

    /** The phone brain's choice: strict mode refuses every cloud path before anything is built. */
    fun choosePath(strict: Boolean, pcUp: Boolean, hasGoogleKey: Boolean, hasPhoneKey: Boolean): BrainPath = when {
        strict -> BrainPath.REFUSED
        pcUp -> BrainPath.PC_CLAUDE
        hasGoogleKey -> BrainPath.GEMINI
        hasPhoneKey -> BrainPath.PHONE_KEY
        else -> BrainPath.NONE
    }

    /** A request not about the PC: in strict mode it must not go to the phone's cloud brain, so it goes to the PC. */
    fun sendToPcInstead(strict: Boolean, aboutPc: Boolean, handledOnPhone: Boolean): Boolean =
        aboutPc || (strict && !handledOnPhone)

    /** The stored value after hearing the PC: only an explicit boolean changes it. */
    fun merge(stored: Boolean, reported: Boolean?): Boolean = reported ?: stored

    /** `local_only_mode` from a connect-info body: null unless it is an explicit true or false. */
    fun parse(body: String): Boolean? = try {
        val json = JSONObject(body)
        if (json.has("local_only_mode") && json.get("local_only_mode") is Boolean) json.getBoolean("local_only_mode") else null
    } catch (_: Exception) { null }

    /** The PC's own refusal (relay 403 / key 403) carries the sentence: treat it as "ON" and remember it. */
    fun isRefusal(message: String?): Boolean = message?.contains(SENTENCE) == true

    /** File content -> value. Missing = off (nothing was ever learned); unreadable garbage = on (fail closed). */
    fun decode(content: String?): Boolean = when (content?.trim()) {
        null, "", "0" -> false
        else -> true
    }

    fun encode(on: Boolean) = if (on) "1" else "0"

    fun readFile(file: File): Boolean = try { if (file.exists()) decode(file.readText()) else false } catch (_: Exception) { file.exists() }

    fun writeFile(file: File, on: Boolean) { try { file.writeText(encode(on)) } catch (_: Exception) { } }

    private fun file(context: Context) = File(context.filesDir, FILE)

    /** The last value heard from the PC (off if the phone never heard one). */
    fun isOn(context: Context): Boolean = readFile(file(context))

    /** Remember an explicit value. Returns the stored value. */
    fun learn(context: Context, reported: Boolean?): Boolean {
        val now = merge(isOn(context), reported)
        if (reported != null) writeFile(file(context), now)
        return now
    }

    /** Remember what a connect-info body says (no change if it says nothing explicit). */
    fun learnFrom(context: Context, body: String): Boolean = learn(context, parse(body))

    /** Ask the PC now (a few seconds at most). On any failure the stored value stays. Returns the value to obey. */
    fun refresh(context: Context, deviceKey: String?): Boolean {
        if (deviceKey == null) return isOn(context)
        val turn = Iris.book(context).turn()
        return try {
            val reply = Iris.call("/app/connect-info", deviceKey = deviceKey, timeoutMs = 3_000)
            if (reply.status == 200) Iris.ifStill(context, turn) { learnFrom(context, reply.body) }
            isOn(context)
        } catch (_: Exception) { isOn(context) }
    }
}
