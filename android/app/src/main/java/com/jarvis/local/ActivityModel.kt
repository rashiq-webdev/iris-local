package com.jarvis.local

import java.time.Instant
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

internal data class ActivityState(
    val tasks: List<Task>,
    val steps: List<Entry>,
    val notifications: List<Entry>,
) {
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
        return ActivityState(taskRows, steps, notifications)
    }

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
