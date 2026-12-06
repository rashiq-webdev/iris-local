package com.jarvis.local.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * This phone's own PC permissions, as the PC told it in /app/connect-info ("grants"). Only used to grey out tiles the PC
 * would refuse anyway (Send file to PC needs files.read and files.write); the PC's broker still decides on every call
 * and nothing here grants anything. null = unknown (older PC, never synced): tiles then stay usable and the PC answers.
 * Written by the app process (ConnectSync), read by the orb's process, so it is a small file, replaced whole.
 */
object DeviceGrants {
    fun parse(body: String): Set<String>? = try {
        val array = JSONObject(body).opt("grants") as? JSONArray
        array?.let { a -> (0 until a.length()).mapNotNull { a.optString(it).takeIf { s -> s.isNotEmpty() } }.toSet() }
    } catch (_: Exception) { null }

    fun file(context: android.content.Context) = File(File(context.filesDir, "companion").apply { mkdirs() }, "grants.json")

    fun save(file: File, grants: Set<String>) {
        val temp = File(file.parentFile, file.name + ".tmp")
        temp.writeText(JSONObject().put("grants", JSONArray(grants.sorted())).toString())
        if (!temp.renameTo(file)) { file.delete(); temp.renameTo(file) }
    }

    fun load(file: File): Set<String>? = try { if (file.isFile) parse(file.readText()) else null } catch (_: Exception) { null }
}
