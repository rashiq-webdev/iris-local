package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject

/** One permission, question or plan prompt from Claude Code or Codex on the PC, waiting for the owner (status.claude_approvals). */
internal data class AgentPrompt(
    val id: String,
    val agent: String,
    val project: String,
    val tool: String,
    /** The full action text, never shortened here: the owner decides on exactly this. */
    val action: String,
    val kind: String,                 // "permission", "question" or "plan"
    val options: List<Option>,
    val questions: List<Question>,
    val plan: String,
) {
    data class Option(val id: String, val label: String)
    data class Question(val question: String, val header: String, val multiSelect: Boolean, val options: List<Choice>)
    data class Choice(val label: String, val description: String)
}

internal object ClaudeCodexModel {
    const val START_LIMIT = 3000
    private val promptId = Regex("[0-9a-f]{32}")

    /** The prompts waiting right now; anything without a valid request id is dropped (the PC would refuse it). */
    fun parseApprovals(status: JSONObject?): List<AgentPrompt> =
        status?.optJSONArray("claude_approvals").objects().mapNotNull { item ->
            val id = item.optString("id")
            if (!promptId.matches(id)) return@mapNotNull null
            val kind = item.optString("kind").ifBlank { "permission" }
            val options = item.optJSONArray("options").objects().mapNotNull { option ->
                val optionId = option.optString("id")
                if (optionId.isBlank()) null else AgentPrompt.Option(optionId, option.optString("label").ifBlank { optionId })
            }.ifEmpty { listOf(AgentPrompt.Option("allow", "Yes"), AgentPrompt.Option("deny", "No")) }
            AgentPrompt(
                id = id,
                agent = item.optString("agent").ifBlank { "Claude Code" },
                project = item.optString("project"),
                tool = item.optString("tool"),
                action = item.optString("action"),
                kind = kind,
                options = options,
                questions = item.optJSONArray("questions").objects().map { question ->
                    AgentPrompt.Question(
                        question = question.optString("question"),
                        header = question.optString("header"),
                        multiSelect = question.optBoolean("multiSelect"),
                        options = question.optJSONArray("options").objects().map {
                            AgentPrompt.Choice(it.optString("label"), it.optString("description"))
                        }.filter { it.label.isNotBlank() },
                    )
                }.filter { it.question.isNotBlank() },
                plan = item.optString("plan"),
            )
        }

    /** Body for POST /claude/approve answering a permission or plan prompt with one of its offered choices. */
    fun decisionBody(id: String, choice: String, note: String = ""): JSONObject {
        val body = JSONObject().put("id", id).put("decision", choice)
        note.trim().take(1000).takeIf { it.isNotEmpty() }?.let { body.put("message", it) }
        return body
    }

    /** Body for POST /claude/approve answering a question prompt: one pick per question (a list when it allows several). */
    fun answersBody(prompt: AgentPrompt, picks: Map<String, List<String>>): JSONObject {
        val answers = JSONObject()
        for (question in prompt.questions) {
            val chosen = picks[question.question].orEmpty()
            answers.put(question.question, if (question.multiSelect) JSONArray(chosen) else chosen.firstOrNull().orEmpty())
        }
        return JSONObject().put("id", prompt.id).put("answers", answers)
    }

    /** Every question has at least one pick (and exactly one unless it allows several). */
    fun answersComplete(prompt: AgentPrompt, picks: Map<String, List<String>>): Boolean =
        prompt.questions.isNotEmpty() && prompt.questions.all {
            val chosen = picks[it.question].orEmpty()
            chosen.isNotEmpty() && (it.multiSelect || chosen.size == 1)
        }

    /** Toggle a pick: single-choice replaces, multi-choice adds or removes. */
    fun toggled(picks: Map<String, List<String>>, question: AgentPrompt.Question, label: String): Map<String, List<String>> {
        val current = picks[question.question].orEmpty()
        val next = when {
            !question.multiSelect -> listOf(label)
            label in current -> current - label
            else -> current + label
        }
        return picks + (question.question to next)
    }

    /** Null when the text may be started as a task, else the reason it can't. */
    fun startProblem(text: String): String? {
        val task = text.trim()
        return when {
            task.isEmpty() -> "Describe the task first."
            task.length > START_LIMIT -> "Keep the task under $START_LIMIT characters."
            else -> null
        }
    }

    /** Only sent after the dialog that shows the task: without "confirmed" the PC refuses it ("Confirm first."). */
    fun startBody(text: String): JSONObject = JSONObject().put("task", text.trim()).put("confirmed", true)

    /** What the owner sees after POST /claude/start: the PC's own error or note, plainly. */
    fun startOutcome(status: Int?, body: String?): SendOutcome {
        val json = try { body?.let { JSONObject(it) } } catch (_: org.json.JSONException) { null }
        return when {
            status == null -> SendOutcome(false, message = "Couldn't reach the PC.")
            status in 200..299 && json?.optBoolean("ok") == true -> SendOutcome(true,
                message = json.optString("note").ifBlank { "Started. Claude Code is working on it on the PC." }.take(400))
            else -> SendOutcome(false, message = json?.optString("error")?.takeIf { it.isNotBlank() }?.take(600)
                ?: PcProblem.of(status))
        }
    }

    /** Working sessions first, then the ones that need you, quiet, idle (the Activity order puts needs-you first; here the ask is working first). */
    fun ordered(sessions: List<ActivityState.Session>): List<ActivityState.Session> =
        sessions.sortedBy { listOf("working", "needs_you", "quiet", "idle").indexOf(it.state).let { i -> if (i < 0) 4 else i } }

    private fun JSONArray?.objects(): List<JSONObject> =
        (0 until (this?.length() ?: 0)).mapNotNull { this?.optJSONObject(it) }
}
