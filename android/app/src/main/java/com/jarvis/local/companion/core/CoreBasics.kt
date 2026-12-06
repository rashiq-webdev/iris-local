package com.jarvis.local.companion

import android.content.SharedPreferences
import java.io.File
import java.time.OffsetDateTime

/** Time source, replaceable in tests (epoch milliseconds). */
fun interface Clock {
    fun now(): Long

    companion object {
        val SYSTEM = Clock { System.currentTimeMillis() }
    }
}

/** A tiny string key/value store: SharedPreferences on the phone, memory in tests. Never holds secrets. */
interface KeyValueStore {
    fun get(key: String): String?
    fun put(key: String, value: String?)
}

class MemoryStore : KeyValueStore {
    private val map = HashMap<String, String>()
    @Synchronized override fun get(key: String): String? = map[key]
    @Synchronized override fun put(key: String, value: String?) { if (value == null) map.remove(key) else map[key] = value }
}

class SharedPrefsStore(private val prefs: SharedPreferences) : KeyValueStore {
    override fun get(key: String): String? = prefs.getString(key, null)
    override fun put(key: String, value: String?) {
        prefs.edit().apply { if (value == null) remove(key) else putString(key, value) }.apply()
    }
}

/** One small text file (app-private storage on the phone, memory in tests). */
interface TextFile {
    fun read(): String?
    fun write(text: String)
    fun delete()
}

class MemoryTextFile : TextFile {
    @Volatile var text: String? = null
    override fun read() = text
    override fun write(text: String) { this.text = text }
    override fun delete() { text = null }
}

/** Written to a temporary file and renamed, so a crash never leaves half a file. */
class DiskTextFile(private val file: File) : TextFile {
    override fun read(): String? = try { if (file.isFile) file.readText() else null } catch (_: Exception) { null }
    override fun write(text: String) {
        file.parentFile?.mkdirs()
        val temp = File(file.path + ".tmp")
        temp.writeText(text)
        if (!temp.renameTo(file)) { file.delete(); temp.renameTo(file) }
    }
    override fun delete() { file.delete(); File(file.path + ".tmp").delete() }
}

internal object Iso {
    /** ISO-8601 (with Z or an offset) to epoch milliseconds, or null when it can't be read. */
    fun parse(text: String?): Long? {
        if (text.isNullOrBlank()) return null
        return try { OffsetDateTime.parse(text.trim()).toInstant().toEpochMilli() } catch (_: Exception) { null }
    }

    fun format(ms: Long): String = java.time.Instant.ofEpochMilli(ms).toString()
}
