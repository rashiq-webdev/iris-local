package com.jarvis.local.companion.ui

import android.content.Context
import com.jarvis.local.Branding
import com.jarvis.local.Jarvis
import com.jarvis.local.activityPreview
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * One-tap Productivity + Intelligence actions of the Companion panel (what Claude Code and Codex are doing, running tasks,
 * approvals waiting, recent chats, reminders, model downloads, the active brain). Each is one explicit tap that makes one
 * call to the PC with the paired-device key, so the PC's permission broker decides (this file never grants anything), and
 * ends in a short bounded [QuickResult]. Everything the PC sends back (task names, agent output, chat titles, reminders)
 * is untrusted text: cleaned and shown as plain lines, never acted on.
 *
 * Requests and replies are pure functions ([ProductivityQueries], [ProductivityParsers], [QuickPc.run]); only [runLive]
 * touches the network, so the whole path is tested with a fake sender.
 */

/** One request to the PC: path, method and an optional JSON body. */
internal class PcQuery(val path: String, val method: String = "GET", val body: String? = null, val timeoutMs: Int = 15_000)

internal object QuickPc {
    const val NOT_PAIRED = "This phone isn't paired."
    const val UNREACHABLE = "Couldn't reach the PC."
    const val UNREADABLE = "The PC's answer couldn't be read."

    /**
     * Pure: not paired (no key) / unreachable (the sender threw) / the PC's own refusal (non-200) / unreadable reply /
     * parsed lines. [send] is the HTTP seam.
     */
    fun run(deviceKey: String?, query: PcQuery, send: (PcQuery) -> Jarvis.Reply, parse: (JSONObject) -> QuickResult): QuickResult {
        if (deviceKey.isNullOrEmpty()) return QuickResult(NOT_PAIRED)
        val reply = try { send(query) } catch (_: Exception) { return QuickResult(UNREACHABLE) }
        if (reply.status !in 200..299) return QuickResult(refusal(reply.body, reply.status)).bounded()
        val json = try { JSONObject(reply.body.ifBlank { "{}" }) } catch (_: JSONException) { return QuickResult(UNREADABLE) }
        return try { parse(json).bounded() } catch (_: Exception) { QuickResult(UNREADABLE) }
    }

    /** The PC's own reason (its "error" field) when it refused or failed; otherwise a short generic sentence. */
    fun refusal(body: String, status: Int): String {
        val reason = try { JSONObject(body.ifBlank { "{}" }).opt("error") as? String ?: "" } catch (_: JSONException) { "" }
        val clean = QuickResult.clean(UntrustedText.sanitize(reason, 160), 160)
        return clean.ifBlank { "The PC couldn't do it (error $status)." }
    }

    fun runLive(context: Context, query: PcQuery, parse: (JSONObject) -> QuickResult): QuickResult {
        val key = Jarvis.deviceKey(context)
        return run(key, query, { q ->
            Jarvis.call(q.path, q.method, q.body?.toByteArray(), deviceKey = key, timeoutMs = q.timeoutMs)
        }, parse)
    }
}

/** The exact PC route each action uses (the broker decides; see the report for the capability each needs). */
internal object ProductivityQueries {
    val status = PcQuery("/api/v1/status", timeoutMs = 20_000)   // snapshot can wait on `claude agents --json`
    val tasks = PcQuery("/api/v1/tasks")
    val chats = PcQuery("/api/v1/chat/sessions")
    val reminders = PcQuery("/api/v1/reminders")
    val downloads = PcQuery("/api/v1/ai-hub/downloads")
    val modelChoice = PcQuery("/api/v1/models/choice")

    const val REMINDER_LABEL = "Reminder from the orb"

    /** [when] is words the PC's own reminder parser reads ("in 30 minutes", "tomorrow 9:00"); the PC does the date arithmetic. */
    fun addReminder(`when`: String) = PcQuery(
        "/api/v1/reminders/add", "POST",
        JSONObject().put("when", `when`).put("message", REMINDER_LABEL).put("repeat", "none").toString(),
    )
}

internal object ProductivityParsers {
    private val MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    private val STAMP = Regex("""(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})""")

    /** Untrusted text -> one clean bounded line, or null when absent. Paths, keys and opaque tokens become "Hidden". */
    fun safe(raw: Any?, limit: Int): String? {
        val text = raw as? String ?: return null
        val clean = UntrustedText.sanitize(text, limit * 2)
        return activityPreview(clean, limit)
    }

    /** Plain chat/reminder text: control and bidi characters removed, bounded; no secret filter (owner-typed words). */
    private fun plain(raw: Any?, limit: Int): String? =
        (raw as? String)?.let { UntrustedText.sanitize(it, limit).ifBlank { null } }

    /** "2026-12-07T09:30:00+05:30" -> "7 Dec 09:30" (as the PC wrote it); null when it isn't a timestamp. */
    fun shortStamp(iso: Any?): String? {
        val m = STAMP.find(iso as? String ?: return null) ?: return null
        val month = m.groupValues[2].toIntOrNull()?.let { MONTHS.getOrNull(it - 1) } ?: return null
        return "${m.groupValues[3].trimStart('0').ifEmpty { "0" }} $month ${m.groupValues[4]}:${m.groupValues[5]}"
    }

    private fun JSONArray?.objects(): List<JSONObject> = (0 until (this?.length() ?: 0)).mapNotNull { this?.optJSONObject(it) }

    private fun stateWords(state: String?) = when (state) {
        "working" -> "working"; "needs_you" -> "waiting for you"; "quiet" -> "quiet"; else -> "idle"
    }

    private fun sessionLine(label: String, state: String?, doing: String?) =
        "$label: ${stateWords(state)}" + (doing?.let { " - $it" } ?: "")

    fun claudeActivity(status: JSONObject): QuickResult {
        val rows = status.optJSONArray("claude_code").objects().filter { it.opt("state") != "closed" }
        if (rows.isEmpty()) return QuickResult("Claude Code isn't running on the PC.")
        val lines = rows.map { row ->
            val state = row.opt("state") as? String
            val label = safe(row.opt("name"), 40) ?: safe(row.opt("project"), 40) ?: "Claude Code"
            val doing = if (state == "working") listOfNotNull(safe(row.opt("tool"), 24), safe(row.opt("detail"), 80)).joinToString(" · ").ifBlank { null }
            else safe(row.opt("needs"), 90)
            sessionLine(label, state, doing)
        }
        return QuickResult(countSentence("Claude Code", rows.size, rows.count { it.opt("state") == "working" }), lines)
    }

    fun codexActivity(status: JSONObject): QuickResult {
        val rows = status.optJSONArray("codex").objects()
        if (rows.isEmpty()) return QuickResult("Codex isn't running on the PC.")
        val lines = rows.map { row ->
            val raw = row.opt("state") as? String
            val state = if (raw == null || raw == "unknown" || raw.isBlank()) "idle" else raw
            val label = safe(row.opt("project"), 40) ?: "Codex session"
            val doing = when (state) {
                "working" -> safe(row.opt("step"), 90)
                "needs_you" -> safe(row.opt("needs"), 90)
                else -> safe(row.opt("request"), 90)
            }
            sessionLine(label, state, doing)
        }
        return QuickResult(countSentence("Codex", rows.size, rows.count { (it.opt("state") as? String) == "working" }), lines)
    }

    private fun countSentence(who: String, sessions: Int, working: Int) =
        "$who: $sessions session${if (sessions == 1) "" else "s"}, ${if (working == 0) "none" else "$working"} working."

    /** Counts and kinds only. The command or file a prompt names is not shown (it can hold paths or secrets) and nothing is answered here. */
    fun approvals(status: JSONObject): QuickResult {
        val claude = status.optJSONArray("claude_approvals").objects()
        val codex = status.optJSONArray("codex").objects().filter { (it.opt("state") as? String) == "needs_you" }
        val total = claude.size + codex.size
        if (total == 0) return QuickResult("Nothing is waiting for your approval.")
        val lines = claude.map { row ->
            val kind = (row.opt("kind") as? String)?.takeIf { it in setOf("permission", "question", "plan") } ?: "request"
            val tool = safe(row.opt("tool"), 24)
            val project = safe(row.opt("project"), 30)
            "Claude Code $kind" + listOfNotNull(tool, project).joinToString("") { " · $it" }
        } + codex.map { row -> "Codex needs you" + (safe(row.opt("project"), 30)?.let { " · $it" } ?: "") }
        val parts = listOfNotNull(
            claude.size.takeIf { it > 0 }?.let { "$it from Claude Code" },
            codex.size.takeIf { it > 0 }?.let { "$it from Codex" },
        )
        return QuickResult("$total waiting: ${parts.joinToString(", ")}. Answer from the orb's approvals.", lines)
    }

    private val LIVE_TASK_STATES = setOf("queued", "running", "waiting_approval")

    fun runningTasks(tasks: JSONObject): QuickResult {
        val live = tasks.optJSONArray("tasks").objects().filter { (it.opt("state") as? String) in LIVE_TASK_STATES }
        if (live.isEmpty()) return QuickResult("No tasks are running.")
        val lines = live.map { row ->
            val title = safe(row.opt("title"), 80) ?: "Task"
            val state = when (row.opt("state") as? String) {
                "waiting_approval" -> "waiting for approval"; "queued" -> "queued"; else -> "running"
            }
            val attempts = row.optInt("attempts").takeIf { it > 1 }?.let { n ->
                row.optInt("max_attempts").takeIf { it > 0 }?.let { " (try $n of $it)" } ?: " (try $n)"
            } ?: ""
            "$title - $state$attempts"
        }
        val waiting = live.count { (it.opt("state") as? String) == "waiting_approval" }
        return QuickResult("${live.size} task${if (live.size == 1) "" else "s"} on the PC" +
            (if (waiting > 0) ", $waiting waiting for approval." else "."), lines)
    }

    fun recentChats(reply: JSONObject): QuickResult {
        if (reply.opt("enabled") == false) return QuickResult("Chat history is off on the PC.")
        val chats = reply.optJSONArray("sessions").objects()
            .sortedByDescending { (it.opt("updated") as? String).orEmpty() }.take(6)
        if (chats.isEmpty()) return QuickResult("No chats from this phone yet.")
        val lines = chats.map { row ->
            val count = row.optInt("count")
            val details = listOfNotNull(shortStamp(row.opt("updated")), if (count > 0) "$count message${if (count == 1) "" else "s"}" else null)
            (plain(row.opt("title"), 70) ?: "Chat") + if (details.isEmpty()) "" else " · " + details.joinToString(", ")
        }
        return QuickResult("Your last ${chats.size} chat${if (chats.size == 1) "" else "s"} on this PC.", lines)
    }

    fun upcomingReminders(reply: JSONObject): QuickResult {
        val upcoming = reply.optJSONArray("reminders").objects().filter { it.opt("delivered") != true }
            .sortedBy { (it.opt("due") as? String).orEmpty() }
        if (upcoming.isEmpty()) return QuickResult("No upcoming reminders.")
        val lines = upcoming.take(8).map { row ->
            val repeat = (row.opt("repeat") as? String)?.takeIf { it != "none" && it.matches(Regex("[a-z_]{1,20}")) }
            (shortStamp(row.opt("due")) ?: "?") + " · " + (plain(row.opt("message"), 90) ?: "Reminder") +
                (repeat?.let { " (repeats $it)" } ?: "") + if (row.opt("paused") == true) " (paused)" else ""
        }
        return QuickResult("${upcoming.size} upcoming reminder${if (upcoming.size == 1) "" else "s"}.", lines)
    }

    fun reminderAdded(reply: JSONObject): QuickResult {
        if (reply.opt("ok") != true) return QuickResult(QuickPc.UNREADABLE)
        val due = shortStamp((reply.opt("reminder") as? JSONObject)?.opt("due"))
        return QuickResult(if (due != null) "Reminder set for $due." else "Reminder set.")
    }

    fun downloads(reply: JSONObject): QuickResult {
        val d = reply.opt("download") as? JSONObject
        val running = d?.opt("running") == true
        if (d != null && running) {
            val name = safe(d.opt("name"), 50) ?: safe(d.opt("model"), 50) ?: "A model"
            val completed = (d.opt("completed") as? Number)?.toLong()?.coerceAtLeast(0) ?: 0L
            val total = (d.opt("total") as? Number)?.toLong()?.coerceAtLeast(0) ?: 0L
            val percent = (d.opt("percent") as? Number)?.toDouble()?.takeIf { it.isFinite() }
                ?: if (total > 0) completed * 100.0 / total else null
            val lines = mutableListOf<String>()
            if (percent != null) lines += "${percent.coerceIn(0.0, 100.0).toInt()}%" +
                if (total > 0) " · ${gb(completed)} of ${gb(total)} GB" else ""
            (d.opt("speed_bps") as? Number)?.toDouble()?.takeIf { it.isFinite() && it >= 0 }?.let { lines += "${(it / 1e6).let { mb -> if (mb < 10) "%.1f".format(java.util.Locale.ROOT, mb) else mb.toLong().toString() }} MB/s" }
            (d.opt("eta_s") as? Number)?.toLong()?.takeIf { it >= 0 }?.let { lines += "about ${etaWords(it)} left" }
            return QuickResult("Downloading $name.", lines)
        }
        val last = reply.optJSONArray("history").objects().firstOrNull()
        val error = safe(d?.opt("error"), 100)
        return when {
            error != null && (d?.opt("state") as? String) == "failed" -> QuickResult("The last download failed.", listOf(error))
            last != null -> {
                val outcome = when (last.opt("outcome") as? String) {
                    "done" -> "finished"; "failed" -> "failed"; "cancelled" -> "was cancelled"; "already_installed" -> "was already installed"; else -> "ended"
                }
                QuickResult("No download is running.", listOf("Last: ${safe(last.opt("name"), 50) ?: safe(last.opt("model"), 50) ?: "a model"} $outcome"))
            }
            else -> QuickResult("No download is running.")
        }
    }

    private fun gb(bytes: Long) = (bytes / 1e9).let { if (it >= 100) it.toLong().toString() else "%.1f".format(java.util.Locale.ROOT, it) }

    private fun etaWords(seconds: Long) = when {
        seconds < 90 -> "${seconds.coerceAtLeast(1)} s"
        seconds < 5_400 -> "${(seconds + 30) / 60} min"
        else -> "${seconds / 3_600} h ${(seconds % 3_600) / 60} min"
    }

    fun currentModel(reply: JSONObject): QuickResult {
        val selected = safe(reply.opt("selected"), 60)
        val options = reply.optJSONArray("options").objects().mapNotNull { safe(it.opt("name"), 50) }.distinct()
        val lines = mutableListOf<String>()
        if (options.isNotEmpty()) {
            lines += "Installed: ${options.size}"
            lines += options.take(6).map { (if (it == selected) "• $it (in use)" else "• $it") }
            if (options.size > 6) lines += "and ${options.size - 6} more"
        }
        lines += "Change it in AI Hub."
        return QuickResult(if (selected != null) "Active brain: $selected." else "No everyday brain is chosen on the PC.", lines)
    }
}

object ProductivityActions {
    private abstract class Pc(
        final override val id: String, final override val label: String, final override val glyph: String,
        final override val description: String, final override val feature: String?,
        private val query: PcQuery, private val parse: (JSONObject) -> QuickResult,
    ) : QuickActionSpec {
        override fun run(context: Context) = QuickPc.runLive(context, query, parse)
    }

    private object ClaudeNow : Pc("qa_claude_now", "Claude Code now", "C", "What Claude Code is doing on the PC",
        "claude_activity", ProductivityQueries.status, ProductivityParsers::claudeActivity)
    private object CodexNow : Pc("qa_codex_now", "Codex now", "X", "What Codex is doing on the PC",
        "codex_activity", ProductivityQueries.status, ProductivityParsers::codexActivity)
    private object Tasks : Pc("qa_running_tasks", "Running tasks", "▶", "Tasks working on the PC right now",
        "running_tasks", ProductivityQueries.tasks, ProductivityParsers::runningTasks)
    private object Approvals : Pc("qa_approvals", "Approvals waiting", "?", "How many approvals Claude Code and Codex are waiting for",
        "developer_approvals", ProductivityQueries.status, ProductivityParsers::approvals)
    private object Chats : Pc("qa_recent_chats", "Recent chats", "…", "Your last few chats on this PC",
        "chat_history", ProductivityQueries.chats, ProductivityParsers::recentChats)
    private object RemindersList : Pc("qa_reminders", "Reminders", "⏰", "Your upcoming reminders",
        "reminders", ProductivityQueries.reminders, ProductivityParsers::upcomingReminders)
    private object Downloads : Pc("qa_downloads", "Model downloads", "⇩", "Progress of the model download on the PC",
        "download_progress", ProductivityQueries.downloads, ProductivityParsers::downloads)
    private object CurrentModel : Pc("qa_current_model", "Current brain", "◎", "Which model ${Branding.ASSISTANT} is using now",
        "model_selection", ProductivityQueries.modelChoice, ProductivityParsers::currentModel)

    /** Creating a reminder only posts a note that fires on the PC (no capability, refused while Jarvis is paused): runs on the first tap. */
    private class RemindIn(id: String, label: String, `when`: String) : Pc(
        id, label, "+", "Add a reminder \"${ProductivityQueries.REMINDER_LABEL}\" ($label)", "reminders",
        ProductivityQueries.addReminder(`when`), ProductivityParsers::reminderAdded,
    )

    val all: List<QuickActionSpec> = listOf(
        ClaudeNow, CodexNow, Tasks, Approvals, Chats, RemindersList,
        RemindIn("qa_remind_30m", "Remind me in 30 minutes", "in 30 minutes"),
        RemindIn("qa_remind_1h", "Remind me in 1 hour", "in 1 hour"),
        RemindIn("qa_remind_tomorrow", "Remind me tomorrow morning", "tomorrow 9:00"),
        Downloads, CurrentModel,
    )
}
