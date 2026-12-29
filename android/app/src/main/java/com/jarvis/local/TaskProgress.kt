package com.jarvis.local

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.json.JSONArray
import org.json.JSONObject

/** One step as the owner sees it. */
internal data class TaskStep(val title: String, val mark: Mark, val note: String? = null) {
    enum class Mark(val spoken: String) { Waiting("not started"), Working("working on it"), Done("done"), Failed("didn't work"), Skipped("not done") }
}

/** A multi-step task on the PC, from GET /api/v1/agent/tasks/{id}: its steps, its question, and how it ended. */
internal data class TaskView(
    val id: String, val title: String, val status: String, val ended: Boolean, val steps: List<TaskStep>,
    val approvalId: String?, val approvalText: String?, val answer: String?, val canRetry: Boolean, val missing: Boolean = false,
) {
    val done get() = steps.count { it.mark == TaskStep.Mark.Done }

    /** The one line that says where it is. */
    val headline: String get() = when {
        missing -> "This task isn't kept on your PC any more."
        status == "done" -> if (steps.size > 1) "Done, all ${steps.size} steps" else "Done"
        status == "cancelled" -> "Stopped"
        ended -> "Not finished: $done of ${steps.size} steps done"
        approvalId != null -> "Waiting for your OK"
        status == "paused" -> "Paused"
        steps.isEmpty() -> "Working out the steps\u2026"
        else -> "Step ${minOf(done + 1, steps.size)} of ${steps.size}"
    }

    companion object {
        /** "delete_file: not asked for" is told as "Not asked for". */
        private val TOOL_NAME = Regex("^[a-z]+(_[a-z]+)+: ")

        fun missing(id: String) = TaskView(id, "", "missing", true, emptyList(), null, null, null, false, missing = true)

        /** Null: not an answer about a task (the PC could not be reached, or said something else): keep what is shown. */
        fun parse(id: String, reply: JSONObject?): TaskView? {
            if (reply?.opt("enabled") == false) return missing(id)
            val task = reply?.optJSONObject("task") ?: return null
            val state = task.optString("state")
            val ended = state in setOf("done", "failed", "cancelled")
            val rows = task.optJSONObject("plan")?.optJSONArray("steps") ?: JSONArray()
            val steps = (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
                .filter { it.optString("status") != "skipped" && it.optString("title").isNotBlank() }   // skipped: replaced by another step
                .map { row ->
                    val mark = when (row.optString("status")) {
                        "done" -> TaskStep.Mark.Done
                        "failed", "blocked" -> TaskStep.Mark.Failed
                        "running" -> if (ended) TaskStep.Mark.Skipped else TaskStep.Mark.Working
                        else -> if (ended) TaskStep.Mark.Skipped else TaskStep.Mark.Waiting
                    }
                    val why = row.optString("note").removePrefix("retries used up: ").replace(TOOL_NAME, "").trim()
                    TaskStep(row.optString("title").trim(), mark, why.takeIf { mark == TaskStep.Mark.Failed && it.isNotEmpty() }?.replaceFirstChar(Char::uppercase))
                }
            val ask = task.optJSONObject("approval")?.takeIf { !ended && it.optString("id").isNotBlank() }
            return TaskView(id, task.optString("title").trim(), task.optString("status"), ended, steps, ask?.optString("id"),
                ask?.optString("summary")?.trim(), task.optString("answer").trim().ifEmpty { null }, state == "failed" || state == "cancelled")
        }
    }
}

/** What Iris is doing for an ordinary question right now: the tools used since that question was asked ("steps" of the status). */
internal object TurnSteps {
    fun parse(status: JSONObject?, asked: String?): List<TaskStep> {
        val rows = status?.optJSONArray("steps") ?: return emptyList()
        val all = (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
        val start = all.indexOfLast { it.optString("event") == "request" }
        // Another question's steps (an older one, or one asked at the PC) are never shown as this one's.
        if (start < 0 || asked.isNullOrBlank() || all[start].optString("details").trim() != asked.trim().take(200).trim()) return emptyList()
        val found = mutableListOf<TaskStep>()
        val tools = mutableListOf<String>()
        for (row in all.drop(start + 1)) {
            val tool = row.optString("tool")
            if (tool.isBlank()) continue
            val mark = when (row.optString("event")) {
                "done" -> TaskStep.Mark.Done
                "failed", "denied" -> TaskStep.Mark.Failed
                else -> TaskStep.Mark.Working
            }
            val open = found.indices.lastOrNull { tools[it] == tool && found[it].mark == TaskStep.Mark.Working }
            val step = TaskStep(tool.replace('_', ' ').replaceFirstChar(Char::uppercase), mark)
            if (open != null) found[open] = step else { found += step; tools += tool }
        }
        return found.takeLast(8)
    }
}

@Composable
internal fun StepRow(step: TaskStep) {
    Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) { contentDescription = "${step.title}: ${step.mark.spoken}" },
        horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.Top) {
        Box(Modifier.padding(top = 2.dp).size(18.dp), contentAlignment = Alignment.Center) {
            when (step.mark) {
                TaskStep.Mark.Working -> CircularProgressIndicator(Modifier.size(16.dp), color = JColors.Cyan, strokeWidth = 2.dp)
                TaskStep.Mark.Done -> Icon(Icons.Outlined.CheckCircle, null, tint = JColors.Cyan)
                TaskStep.Mark.Failed -> Icon(Icons.Outlined.ErrorOutline, null, tint = JColors.Red)
                else -> Icon(Icons.Outlined.RadioButtonUnchecked, null, tint = JColors.TextFaint)
            }
        }
        Column(Modifier.weight(1f)) {
            Text(step.title, style = JType.BodyMd,
                color = if (step.mark == TaskStep.Mark.Waiting || step.mark == TaskStep.Mark.Skipped) JColors.TextMuted else JColors.Text)
            step.note?.let { Text(it, style = JType.BodySm, color = JColors.TextMuted) }
        }
    }
}

/** What the card's buttons do; null [task]: a new one started by Retry isn't one of them. */
internal class TaskActions(
    val answer: (task: String, approval: String, allow: Boolean) -> Unit = { _, _, _ -> },
    val stop: (task: String) -> Unit = {},
    val retry: (task: String) -> Unit = {},
)

/** The task, live until it ends: every step with its state, the question it waits on, then its result. */
@Composable
internal fun TaskCard(id: String, view: TaskView?, actions: TaskActions, modifier: Modifier = Modifier) {
    var pressed by remember(id, view?.status, view?.approvalId) { mutableStateOf(false) }
    LaunchedEffect(pressed) { if (pressed) { delay(10_000); pressed = false } }   // not taken: the buttons come back
    val asking = view?.approvalId != null
    JCard(modifier.fillMaxWidth(), border = if (asking) JColors.Amber else JColors.LineStrong) {
        view?.title?.takeIf { it.isNotEmpty() }?.let { Text(it, style = JType.Label, color = JColors.TextMuted, maxLines = 2) }
        Text(view?.headline ?: "Working out the steps\u2026", style = JType.HeadlineMd, color = JColors.Text,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        if (view == null || !view.ended) {
            if (view == null || view.steps.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth(), color = JColors.Cyan, trackColor = JColors.CardHigh)
            else LinearProgressIndicator(progress = { view.done.toFloat() / view.steps.size }, modifier = Modifier.fillMaxWidth(),
                color = JColors.Cyan, trackColor = JColors.CardHigh)
        }
        view?.steps?.forEach { StepRow(it) }
        if (view?.approvalId != null) {
            Text(view.approvalText.orEmpty(), style = JType.BodyMd, color = JColors.Text)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PrimaryButton("Approve", { pressed = true; actions.answer(id, view.approvalId, true) }, Modifier.weight(1f), enabled = !pressed)
                SecondaryButton("Deny", { pressed = true; actions.answer(id, view.approvalId, false) }, Modifier.weight(1f), enabled = !pressed)
            }
        }
        view?.answer?.takeIf { view.ended }?.let { Text(it, style = JType.BodyLg, color = JColors.TextMuted) }
        if (view != null && !view.ended) SecondaryButton(if (pressed && !asking) "Stopping\u2026" else "Stop", { pressed = true; actions.stop(id) }, enabled = !pressed, danger = true)
        if (view?.canRetry == true) SecondaryButton("Try again", { pressed = true; actions.retry(id) }, enabled = !pressed)
    }
}

/** How often a task or an answer being worked on is looked at while the app is in front. */
internal const val TASK_TICK_MS = 1_200L
