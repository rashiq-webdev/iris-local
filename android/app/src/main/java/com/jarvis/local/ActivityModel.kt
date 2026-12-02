package com.jarvis.local

import java.time.Instant
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

internal data class ActivityState(
    val tasks: List<Task>,
    val steps: List<Entry>,
    val notifications: List<Entry>,
    val sessions: List<Session> = emptyList(),
) {
    /** A Claude Code session on the PC (owner, 2026-12-02: Activity didn't show the one working right now). */
    data class Session(
        val name: String,
        val project: String?,
        val state: String,       // "working", "needs_you", "idle" or "quiet"
        val doing: String?,      // working: the current step; otherwise what it waits for
        val updated: String?,
        /** The PC's id for it, sent back when the owner messages the session (never shown). Null: can't message. */
        val id: String? = null,
        val kind: String = "claude",  // "claude" or "codex": which send endpoint
    ) {
        val needsYou: Boolean get() = state == "needs_you"
        val working: Boolean get() = state == "working"
    }

    data class Task(
        val title: String,
        val state: String,
        val waitingForApproval: Boolean,
        val attempts: Int,
        val maxAttempts: Int?,
        val updated: String?,
        val summary: String?,
        val count: Int = 1,
    )

    data class Entry(val time: String?, val label: String, val detail: String?)
}

internal object ActivityModel {
    /**
     * Parse GET /api/v1/tasks and GET /api/v1/status responses (neither has a request body).
     * Pass the current Unix time in seconds when refreshing relative-time labels.
     */
    fun parse(tasks: JSONObject?, status: JSONObject?, nowEpochSeconds: Long): ActivityState {
        val taskRows = mutableListOf<ActivityState.Task>()
        for (task in tasks?.optJSONArray("tasks").objects()) {
            val rawState = (task.opt("state") as? String).orEmpty()
                .trim().lowercase(Locale.ROOT).replace('-', '_').replace(' ', '_')
            val waiting = rawState in setOf("waiting_approval", "awaiting_approval", "pending_approval",
                "waiting_for_approval", "awaiting_for_approval", "approval_required")
            val error = task.opt("error") as? String
            val summary = error?.takeIf { it.isNotBlank() } ?: task.opt("result")
            val row = ActivityState.Task(
                title = activityPreview(task.opt("title"), 120) ?: "Task",
                state = if (waiting) "Waiting for approval" else stateLabel(rawState),
                waitingForApproval = waiting,
                attempts = task.optInt("attempts").coerceAtLeast(0),
                maxAttempts = task.optInt("max_attempts").takeIf { it > 0 },
                updated = relativeTime(task.optDouble("updated"), nowEpochSeconds),
                summary = activityPreview(summary, 160),
            )
            val previous = taskRows.lastOrNull()
            if (previous != null && previous.title == row.title && previous.state == row.state) {
                taskRows[taskRows.lastIndex] = previous.copy(count = previous.count + 1)
            } else {
                taskRows.add(row)
            }
        }
        val steps = status?.optJSONArray("steps").objects().map { step ->
            val label = listOfNotNull(activityPreview(step.opt("tool"), 64), activityPreview(step.opt("event"), 64))
                .joinToString(" · ").ifBlank { "Step" }
            ActivityState.Entry(time(step.opt("time")), label, activityPreview(step.opt("details"), 80))
        }
        val notifications = status?.optJSONArray("notifications").objects().map { notification ->
            ActivityState.Entry(
                time(notification.opt("at")),
                activityPreview(notification.opt("source"), 64) ?: "Notification",
                activityPreview(notification.opt("message"), 160),
            )
        }
        val sessions = (status?.optJSONArray("claude_code").objects().map { session ->
            val state = (session.opt("state") as? String).orEmpty().ifBlank { "idle" }
            val tool = activityPreview(session.opt("tool"), 32)
            val detail = activityPreview(session.opt("detail"), 120)
            val needs = activityPreview(session.opt("needs"), 120)
            ActivityState.Session(
                name = activityPreview(session.opt("name"), 60) ?: activityPreview(session.opt("project"), 60) ?: "Claude Code",
                project = activityPreview(session.opt("project"), 40),
                state = state,
                doing = when {
                    state == "working" -> listOfNotNull(tool, detail).joinToString(" · ").ifBlank { null }
                    else -> needs
                },
                updated = (session.opt("seconds_ago") as? Number)?.let {
                    relativeTime(nowEpochSeconds - it.toDouble(), nowEpochSeconds)
                },
                id = sessionId(session.opt("session")),
            )
        } + status?.optJSONArray("codex").objects().map { session ->
            // Codex sessions on the PC (owner, 2026-12-02: messaging Claude and Codex was missing in the new design).
            val state = (session.opt("state") as? String).orEmpty().let { if (it == "unknown" || it.isBlank()) "idle" else it }
            ActivityState.Session(
                name = "Codex · " + (activityPreview(session.opt("project"), 40) ?: "session"),
                project = activityPreview(session.opt("model"), 40),
                state = state,
                doing = when (state) {
                    "working" -> activityPreview(session.opt("step"), 120)
                    "needs_you" -> activityPreview(session.opt("needs"), 120)
                    else -> activityPreview(session.opt("request"), 120)
                },
                updated = null,
                id = sessionId(session.opt("session")),
                kind = "codex",
            )
        }).sortedBy { listOf("needs_you", "working", "quiet", "idle").indexOf(it.state).let { i -> if (i < 0) 4 else i } }
        return ActivityState(taskRows, steps, notifications, sessions)
    }

    private fun sessionId(value: Any?): String? =
        (value as? String)?.trim()?.takeIf { it.matches(Regex("[A-Za-z0-9_.-]{1,80}")) }

    private fun stateLabel(state: String): String = state.takeIf { it.matches(Regex("[a-z_]{1,40}")) }
        ?.replace('_', ' ')?.trim()?.takeIf { it.isNotEmpty() }
        ?.replaceFirstChar { it.titlecase(Locale.ROOT) } ?: "Unknown"

    private fun relativeTime(updated: Double, now: Long): String? {
        if (!updated.isFinite() || updated <= 0) return null
        val seconds = (now - updated).coerceAtLeast(0.0).toLong()
        return when {
            seconds < 60 -> "Just now"
            seconds < 3_600 -> "${seconds / 60} min ago"
            seconds < 86_400 -> "${seconds / 3_600} h ago"
            else -> "${seconds / 86_400} d ago"
        }
    }

    private fun time(value: Any?): String? {
        val text = (value as? String)?.trim() ?: return null
        if (text.matches(Regex("\\d{1,2}:\\d{2}(:\\d{2})?"))) return text
        if (text.matches(Regex("\\d{4}-\\d{2}-\\d{2}[T ]\\d{2}:\\d{2}.*"))) {
            return text.substring(11, 16)
        }
        return runCatching { Instant.ofEpochSecond(text.toLong()).toString().substring(11, 16) }.getOrNull()
    }

    private fun JSONArray?.objects(): List<JSONObject> =
        (0 until (this?.length() ?: 0)).mapNotNull { this?.optJSONObject(it) }
}

private val pcPathOrLink = Regex("""[/\\]|(?i)\b[a-z]:|%[^%\s]+%""")
private val credentialMarker = Regex(
    """(?i)\b(?:api[ _-]?key|device[ _-]?key|access[ _-]?key|private[ _-]?key|key|authorization|bearer|credential|password|passwd|secret|token)\b""",
)
private val opaqueValue = Regex("""\b[A-Za-z0-9_+=-]{24,}\b""")

/** Suppress sensitive-looking server previews before applying the display limit. */
internal fun activityPreview(value: Any?, limit: Int): String? {
    val line = (value as? String)?.lineSequence()?.firstOrNull()?.trim()?.takeIf { it.isNotEmpty() }
        ?: return null
    if (pcPathOrLink.containsMatchIn(line) || credentialMarker.containsMatchIn(line) ||
        opaqueValue.containsMatchIn(line) || line.any(Char::isISOControl)
    ) return "Hidden"
    val end = line.offsetByCodePoints(0, minOf(limit, line.codePointCount(0, line.length)))
    return line.substring(0, end)
}
