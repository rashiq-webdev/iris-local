package com.jarvis.local.companion.ui

import android.content.Context
import com.jarvis.local.Branding
import com.jarvis.local.Jarvis
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** A request to the PC, built as plain data so it can be tested. Body is JSON text or null. */
data class PcRequest(val path: String, val method: String = "GET", val body: String? = null, val timeoutMs: Int = 15_000)

/** The PC's answer (status 200..299 worked). */
data class PcReply(val status: Int, val body: String)

/**
 * The one way the Remote PC quick actions talk to the PC: the paired-device key and the PC's own permission broker decide
 * (nothing is granted from here). Pure apart from [phoneSend]; the HTTP call is a seam so every outcome is tested.
 */
object RemotePcCall {
    const val NOT_PAIRED = "This phone isn't paired."
    const val UNREACHABLE = "Couldn't reach the PC."
    const val UNREADABLE = "The PC answered, but the reply couldn't be read."

    fun execute(key: String?, request: PcRequest, send: (PcRequest, String) -> PcReply, parse: (PcReply) -> QuickResult): QuickResult {
        if (key.isNullOrEmpty()) return QuickResult(NOT_PAIRED)
        val reply = try { send(request, key) } catch (_: Exception) { return QuickResult(UNREACHABLE) }
        if (reply.status !in 200..299) return QuickResult(errorOf(reply.body, reply.status))
        return try { parse(reply) } catch (_: JSONException) { QuickResult(UNREADABLE) }
    }

    /** The PC's own refusal reason (shown as plain text), else a generic line with the status. */
    fun errorOf(body: String, status: Int): String {
        val reason = try { JSONObject(body.ifEmpty { "{}" }).optString("error") } catch (_: JSONException) { "" }
        val clean = QuickResult.clean(reason, 160)
        return clean.ifBlank { "The PC couldn't do it (error $status)." }
    }

    internal fun phoneSend(context: Context): (PcRequest, String) -> PcReply = { request, key ->
        val reply = Jarvis.call(request.path, request.method, request.body?.toByteArray(), deviceKey = key, timeoutMs = request.timeoutMs)
        PcReply(reply.status, reply.body)
    }

    /** Run on a worker thread inside the service. */
    fun run(context: Context, request: PcRequest, parse: (PcReply) -> QuickResult): QuickResult =
        execute(Jarvis.deviceKey(context), request, phoneSend(context), parse)
}

/** Remote PC group: status, Privacy Mode and lock. Remote desktop, camera, mic, sound, files, keyboard and trackpad need a full screen. */
object RemotePcActionLogic {
    const val STATUS_PATH = "/api/v1/status"        // GET: the HUD snapshot (needs the "assistant" grant)
    const val PRIVACY_PATH = "/api/v1/connect/privacy"  // POST {"on", "confirmed"}: "privacy" grant
    const val CONTROL_PATH = "/api/v1/control"      // POST {"action":"lock"}

    fun statusRequest() = PcRequest(STATUS_PATH, "GET", null, 20_000)
    fun privacyRequest(on: Boolean) =
        PcRequest(PRIVACY_PATH, "POST", JSONObject().put("on", on).put("confirmed", true).toString(), 30_000)
    fun lockRequest() = PcRequest(CONTROL_PATH, "POST", JSONObject().put("action", "lock").toString(), 15_000)

    private fun num(o: JSONObject?, key: String): Double? =
        o?.takeIf { it.has(key) && !it.isNull(key) }?.let { v -> (v.opt(key) as? Number)?.toDouble() ?: v.optString(key).trim().toDoubleOrNull() }
    private fun pct(v: Double) = "${Math.round(v)}%"
    private fun txt(s: String, n: Int) = QuickResult.clean(s, n)

    /** True when the snapshot has no load numbers yet (the PC measures only while someone is watching: ask again). */
    fun loadPending(reply: PcReply): Boolean = try { JSONObject(reply.body).isNull("pc") } catch (_: JSONException) { false }

    fun parseStatus(reply: PcReply): QuickResult {
        val s = JSONObject(reply.body)
        val lines = ArrayList<String>()
        val system = s.optJSONObject("pc")?.optJSONObject("system")
        if (system != null && !system.has("error")) {
            val bat = system.optJSONObject("battery")
            lines += if (bat == null) "Battery: none (plugged in)" else {
                val p = num(bat, "percent")
                val state = if (bat.optBoolean("charging")) "charging" else "on battery"
                "Battery: ${p?.let { pct(it) } ?: "unknown"}, $state"
            }
            val cpu = num(system, "cpu_percent"); val ram = num(system, "ram_percent")
            val used = num(system, "ram_used_gib"); val total = num(system, "ram_total_gib")
            lines += "CPU ${cpu?.let { pct(it) } ?: "?"}, RAM ${ram?.let { pct(it) } ?: "?"}" +
                if (used != null && total != null) " (${"%.1f".format(used)} of ${"%.1f".format(total)} GB)" else ""
            val gpus = system.optJSONArray("gpu")
            if (gpus != null) for (i in 0 until minOf(gpus.length(), 2)) {
                val g = gpus.optJSONObject(i) ?: continue
                val load = num(g, "utilization_percent"); val temp = num(g, "temperature_c")
                lines += "GPU ${txt(g.optString("name"), 24)}: ${load?.let { pct(it) } ?: "?"} load" +
                    (temp?.let { ", ${Math.round(it)} C" } ?: "")
            }
        } else lines += "Load numbers aren't available right now."
        if (s.optBoolean("locked")) lines += "The PC is locked."
        if (s.optBoolean("paused")) lines += "${Branding.ASSISTANT} is paused."
        lines += if (s.optBoolean("busy")) "${Branding.ASSISTANT} is working${s.optString("stage").takeIf { it.isNotBlank() }?.let { ": " + txt(it, 40) } ?: ""}." else "${Branding.ASSISTANT} is idle."
        if (!s.isNull("pending")) lines += "A request is waiting for your approval."
        sessionLine("Claude Code", s.optJSONArray("claude_code"))?.let { lines += it }
        sessionLine("Codex", s.optJSONArray("codex"))?.let { lines += it }
        return QuickResult("PC status", lines)
    }

    private fun sessionLine(name: String, rows: JSONArray?): String? {
        if (rows == null) return null
        var working = 0; var needs = 0
        for (i in 0 until rows.length()) when (rows.optJSONObject(i)?.optString("state")) { "working" -> working++; "needs_you" -> needs++ }
        if (working == 0 && needs == 0) return null
        return "$name: " + listOfNotNull(working.takeIf { it > 0 }?.let { "$it working" }, needs.takeIf { it > 0 }?.let { "$it need you" }).joinToString(", ")
    }

    fun parsePrivacy(wanted: Boolean, reply: PcReply): QuickResult {
        val o = JSONObject(reply.body)
        val on = o.optBoolean("on", wanted)
        return when {
            on != wanted -> QuickResult(if (on) "Privacy Mode is still on." else "Privacy Mode is still off.")
            on -> QuickResult("Privacy Mode is on: the PC's screens are dark.")
            else -> QuickResult("Privacy Mode is off. Windows is locking: sign in on the PC.")
        }
    }

    fun parseLock(reply: PcReply): QuickResult {
        val o = JSONObject(reply.body)
        return if (o.optBoolean("locked")) QuickResult("The PC is locked.") else QuickResult("The PC didn't confirm that it locked.")
    }
}

internal object PcStatusAction : QuickActionSpec {
    override val id = "qa_pc_status"; override val label = "PC status"; override val glyph = "▤"
    override val description = "Battery, load, and what the PC is doing"
    override val feature = "pc_status"
    override fun run(context: Context): QuickResult {
        val send = RemotePcCall.phoneSend(context)
        val key = Jarvis.deviceKey(context)
        val first = RemotePcCall.execute(key, RemotePcActionLogic.statusRequest(), send) { r ->
            if (RemotePcActionLogic.loadPending(r)) QuickResult(PENDING, listOf(r.body)) else RemotePcActionLogic.parseStatus(r)
        }
        if (first.message != PENDING) return first
        try { Thread.sleep(5_000) } catch (_: InterruptedException) { }   // the PC starts measuring when asked
        return RemotePcCall.execute(key, RemotePcActionLogic.statusRequest(), send, RemotePcActionLogic::parseStatus)
    }
    private const val PENDING = "\u0000pending"
}

internal class PrivacyAction(private val on: Boolean) : QuickActionSpec {
    override val id = if (on) "qa_privacy_on" else "qa_privacy_off"
    override val label = if (on) "Privacy on" else "Privacy off"
    override val glyph = if (on) "◼" else "◻"
    override val description = if (on) "Turn the PC's screens dark (Privacy Mode)" else "Bring the PC's screens back (Windows locks)"
    override val feature = "privacy_mode"
    override val confirm = if (on) "Tap again to turn Privacy Mode on (the PC's screens go dark)" else "Tap again to turn Privacy Mode off (Windows locks)"
    override fun run(context: Context) =
        RemotePcCall.run(context, RemotePcActionLogic.privacyRequest(on)) { RemotePcActionLogic.parsePrivacy(on, it) }
}

internal object LockPcAction : QuickActionSpec {
    override val id = "qa_pc_lock"; override val label = "Lock PC"; override val glyph = "🔒"
    override val description = "Lock Windows (only you can sign back in, at the PC)"
    override val feature = "power_controls"
    override val confirm = "Tap again to lock the PC"
    override fun run(context: Context) = RemotePcCall.run(context, RemotePcActionLogic.lockRequest(), RemotePcActionLogic::parseLock)
}
