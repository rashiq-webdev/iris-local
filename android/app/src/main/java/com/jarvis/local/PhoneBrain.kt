package com.jarvis.local

import android.content.Context
import android.content.Intent
import com.anthropic.client.AnthropicClient
import com.anthropic.client.okhttp.AnthropicOkHttpClient
import com.anthropic.core.JsonValue
import com.anthropic.errors.AnthropicServiceException
import com.anthropic.models.messages.ContentBlockParam
import com.anthropic.models.messages.Message
import com.anthropic.models.messages.MessageCreateParams
import com.anthropic.models.messages.MessageParam
import com.anthropic.models.messages.OutputConfig
import com.anthropic.models.messages.StopReason
import com.anthropic.models.messages.Tool
import com.anthropic.models.messages.ToolResultBlockParam
import org.json.JSONObject

/**
 * Jarvis's own brain on the phone, for when the PC can't be reached (the user's choice, 2026-11-26): Claude, called
 * directly with the user's API key (Secrets.kt), with tools that act on the phone through PhoneControl. Short spoken
 * answers. Taps on anything that sends, pays, deletes or calls are confirmed by the user first (confirm()).
 */
class PhoneBrain(
    private val context: Context,
    private val confirm: (String) -> Boolean,
    private val progress: (String) -> Unit = {},
    private val stopped: () -> Boolean = { false },  // Stop / X on the card: no further steps
) {
    companion object {
        // The user's voice model on the PC (settings voice_claude_model): fast for spoken replies.
        const val DEFAULT_MODEL = "claude-haiku-5-5"
        const val MAX_STEPS = 15
        private val RISKY = Regex("\\b(send|pay|payment|buy|order|purchase|delete|remove|call|transfer|post|share|" +
            "uninstall|confirm|place order|book|subscribe|reply)\\b", RegexOption.IGNORE_CASE)
        private val history = mutableListOf<MessageParam>()  // the conversation so far (cleared after a quiet spell)
        private var lastTurn = 0L
        private val geminiHistory = mutableListOf<JSONObject>()  // the same, in Gemini's format
        private var lastGeminiTurn = 0L
        private const val FORGET_AFTER_MS = 10 * 60_000L

        private val MODELS = setOf("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")

        /** The chosen model, in a file: the app's window sets it, the listener's process reads it. */
        fun model(context: Context): String =
            try { java.io.File(context.filesDir, "brain-model.txt").readText().trim().takeIf { it in MODELS } }
            catch (_: Exception) { null } ?: DEFAULT_MODEL

        fun setModel(context: Context, model: String) {
            if (model in MODELS) java.io.File(context.filesDir, "brain-model.txt").writeText(model)
        }
    }

    private val system = """You are Jarvis, the user's personal assistant, running on their Android phone.
Your answers are spoken aloud: reply in one to three short sentences, no lists, no markdown.
You can act on the phone with your tools. To do something in an app: open_app, then read_screen, then tap or type by
the element numbers from the latest read_screen, reading again after each step that changes the screen. Prefer
doing over explaining. If phone control is off, say the user can turn on "Jarvis phone control" in Settings →
Accessibility. Never invent what is on screen: read it. If the user declines an action, stop and say so.""".trimIndent()

    /** One phone action, described once for both engines (Claude tools, Gemini function declarations). */
    private class Spec(val name: String, val description: String, val properties: Map<String, Map<String, Any>>,
                       val required: List<String>)

    private fun tool(name: String, description: String, properties: Map<String, Map<String, Any>>, required: List<String>) =
        Spec(name, description, properties, required)

    private fun claudeTool(spec: Spec) = Tool.builder().name(spec.name).description(spec.description)
            .inputSchema(Tool.InputSchema.builder()
                .properties(Tool.InputSchema.Properties.builder().apply {
                    spec.properties.forEach { (key, schema) -> putAdditionalProperty(key, JsonValue.from(schema)) }
                }.build())
                .required(spec.required)
                .build())
            .build()

    private val specs = listOf(
        tool("read_screen", "Read what is on the phone screen now: numbered elements with their words and whether they " +
            "can be tapped, typed into or scrolled.", emptyMap(), emptyList()),
        tool("tap", "Tap element n from the latest read_screen.",
            mapOf("n" to mapOf("type" to "integer", "minimum" to 1)), listOf("n")),
        tool("type_text", "Type text into text field n from the latest read_screen (0 = the field that has focus). " +
            "Replaces what is in the field.",
            mapOf("n" to mapOf("type" to "integer", "minimum" to 0), "text" to mapOf("type" to "string", "maxLength" to 2000)),
            listOf("n", "text")),
        tool("scroll", "Scroll the screen (or scrollable element n) up or down.",
            mapOf("direction" to mapOf("type" to "string", "enum" to listOf("up", "down")),
                "n" to mapOf("type" to "integer", "minimum" to 0)), listOf("direction")),
        tool("press_key", "Press a system key.",
            mapOf("key" to mapOf("type" to "string", "enum" to listOf("back", "home", "recents", "notifications", "quick_settings"))),
            listOf("key")),
        tool("open_app", "Open an installed app by its name (for example WhatsApp, YouTube, Chrome, Settings).",
            mapOf("name" to mapOf("type" to "string", "maxLength" to 80)), listOf("name")),
    )

    /**
     * Answer one request (doing it on the phone if needed). Returns the spoken reply. The brain (the user's choices,
     * 2026-11-26): Claude through the PC while it answers (the PC's own Claude access); otherwise Gemini with the
     * Google key copied from the PC; otherwise Claude with an Anthropic key saved on the phone.
     */
    fun ask(request: String): String {
        val device = Jarvis.deviceKey(context)
        val pcUp = device != null && try { Jarvis.call("/", timeoutMs = 3_000).status in 200..499 } catch (_: Exception) { false }
        if (pcUp) return askClaude(request, AnthropicOkHttpClient.builder()
            .baseUrl(Jarvis.base + "/brain")
            .apiKey("via-pc")  // not a key: the PC adds its own Claude access
            .putHeader("X-Jarvis-Device", device!!)
            .build())
        Secrets.get(context, Secrets.GOOGLE)?.let { return askGemini(request, it) }
        Secrets.apiKey(context)?.let { return askClaude(request, AnthropicOkHttpClient.builder().apiKey(it).build()) }
        return "I can't reach your PC, and no Google key is saved on the phone yet. In Jarvis phone mode, tap Use the PC's Google key while the PC is on."
    }

    private fun askClaude(request: String, client: AnthropicClient): String {
        synchronized(history) {
            if (System.currentTimeMillis() - lastTurn > FORGET_AFTER_MS) history.clear()
            lastTurn = System.currentTimeMillis()
        }
        val messages = synchronized(history) { history.toMutableList() }
        messages += MessageParam.ofUser(request)
        try {
            repeat(MAX_STEPS) {
                if (stopped()) return "Stopped."
                val params = MessageCreateParams.builder()
                    .model(model(context))
                    .maxTokens(4096L)
                    .system(system)
                    .outputConfig(OutputConfig.builder().effort(OutputConfig.Effort.LOW).build())
                    .messages(messages)
                    .apply { specs.forEach { addTool(claudeTool(it)) } }
                    .build()
                val response: Message = client.messages().create(params)
                messages += response.toParam()  // as returned (thinking blocks included), for the next request
                if (response.stopReason().orElse(null) != StopReason.TOOL_USE) {
                    val text = response.content().mapNotNull { block -> block.text().orElse(null)?.text() }
                        .joinToString(" ").trim().ifBlank { "Done." }
                    synchronized(history) { history.clear(); history.addAll(messages.takeLast(20)) }
                    return text
                }
                val results = response.content().mapNotNull { block -> block.toolUse().orElse(null) }.map { use ->
                    val input = JSONObject(use._input().convert(Map::class.java)?.let { JSONObject(it as Map<*, *>).toString() } ?: "{}")
                    progress(use.name().replace('_', ' '))
                    val result = if (stopped()) "Stopped by the user." else try { run(use.name(), input) } catch (error: Exception) { "Error: ${error.message}" }
                    ContentBlockParam.ofToolResult(ToolResultBlockParam.builder().toolUseId(use.id()).content(result).build())
                }
                messages += MessageParam.ofUserOfContentBlockParams(results)
            }
            return "That took too many steps, so I stopped. Tell me what to do next."
        } catch (error: AnthropicServiceException) {
            return "Claude couldn't answer: ${error.message?.take(120)}"
        } catch (error: Exception) {
            return "I couldn't reach Claude: ${error.message?.take(120)}"
        } finally {
            client.close()
        }
    }

    // ------------------------------------------------------------------ Gemini (Google key) ------------------------
    private val geminiModels = listOf("gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.1-flash-lite")  // 503 = busy: next

    /** Gemini's function declarations: the same actions (only the schema keywords its API takes). */
    private fun geminiTools(): org.json.JSONArray {
        val declarations = org.json.JSONArray()
        specs.forEach { spec ->
            val properties = JSONObject()
            spec.properties.forEach { (key, schema) ->
                properties.put(key, JSONObject(schema.filterKeys { it in setOf("type", "enum", "description") }))
            }
            declarations.put(JSONObject().put("name", spec.name).put("description", spec.description)
                .put("parameters", JSONObject().put("type", "object").put("properties", properties)
                    .put("required", org.json.JSONArray(spec.required))))
        }
        return org.json.JSONArray().put(JSONObject().put("functionDeclarations", declarations))
    }

    private fun gemini(key: String, body: JSONObject): JSONObject {
        var last = "no answer"
        for (model in geminiModels) {
            val url = java.net.URL("https://generativelanguage.googleapis.com/v1beta/models/$model:generateContent")
            val connection = (url.openConnection() as java.net.HttpURLConnection).apply {
                requestMethod = "POST"; doOutput = true; connectTimeout = 15_000; readTimeout = 90_000
                setRequestProperty("content-type", "application/json"); setRequestProperty("x-goog-api-key", key)
            }
            try {
                connection.outputStream.use { it.write(body.toString().toByteArray()) }
                val status = connection.responseCode
                val text = (if (status < 400) connection.inputStream else connection.errorStream)?.bufferedReader()?.readText() ?: ""
                if (status == 200) return JSONObject(text)
                last = "Gemini error $status"
                if (status != 503 && status != 429 && status != 404) break  // only "busy"/"gone" tries the next model
            } finally {
                connection.disconnect()
            }
        }
        throw RuntimeException(last)
    }

    private fun askGemini(request: String, key: String): String {
        synchronized(geminiHistory) {
            if (System.currentTimeMillis() - lastGeminiTurn > FORGET_AFTER_MS) geminiHistory.clear()
            lastGeminiTurn = System.currentTimeMillis()
        }
        val contents = org.json.JSONArray(synchronized(geminiHistory) { geminiHistory.toList() })
        contents.put(JSONObject().put("role", "user").put("parts", org.json.JSONArray().put(JSONObject().put("text", request))))
        val tools = geminiTools()
        try {
            repeat(MAX_STEPS) {
                if (stopped()) return "Stopped."
                val reply = gemini(key, JSONObject()
                    .put("systemInstruction", JSONObject().put("parts", org.json.JSONArray().put(JSONObject().put("text", system))))
                    .put("contents", contents).put("tools", tools))
                val content = reply.optJSONArray("candidates")?.optJSONObject(0)?.optJSONObject("content")
                    ?: return "Gemini gave no answer."
                contents.put(content)  // as returned (with its thought signatures), for the next request
                val parts = content.optJSONArray("parts") ?: org.json.JSONArray()
                val calls = (0 until parts.length()).mapNotNull { parts.optJSONObject(it)?.optJSONObject("functionCall") }
                if (calls.isEmpty()) {
                    val text = (0 until parts.length()).mapNotNull { parts.optJSONObject(it)?.optString("text")?.takeIf { s -> s.isNotBlank() } }
                        .joinToString(" ").trim().ifBlank { "Done." }
                    synchronized(geminiHistory) {
                        geminiHistory.clear()
                        (maxOf(0, contents.length() - 20) until contents.length()).forEach { geminiHistory += contents.getJSONObject(it) }
                    }
                    return text
                }
                val responses = org.json.JSONArray()
                calls.forEach { call ->
                    val name = call.optString("name")
                    progress(name.replace('_', ' '))
                    val result = if (stopped()) "Stopped by the user." else
                        try { run(name, call.optJSONObject("args") ?: JSONObject()) } catch (error: Exception) { "Error: ${error.message}" }
                    responses.put(JSONObject().put("functionResponse", JSONObject().put("name", name)
                        .apply { if (call.has("id")) put("id", call.getString("id")) }
                        .put("response", JSONObject().put("result", result))))
                }
                contents.put(JSONObject().put("role", "user").put("parts", responses))
            }
            return "That took too many steps, so I stopped. Tell me what to do next."
        } catch (error: Exception) {
            return "I couldn't reach Gemini: ${error.message?.take(120)}"
        }
    }

    private fun control(): PhoneControl? = PhoneControl.instance

    private fun run(name: String, input: JSONObject): String {
        val hands = control()
        if (name != "open_app" && hands == null)
            return "Phone control is off: the user can turn on \"Jarvis phone control\" in Settings → Accessibility."
        return when (name) {
            "read_screen" -> hands!!.readScreen().toString().take(12_000)
            "tap" -> {
                val n = input.optInt("n")
                val words = hands!!.words(n)
                if (RISKY.containsMatchIn(words) && !confirm("Tap \"${words.take(80)}\"?")) "The user said no: not tapped."
                else hands.tap(n).also { Thread.sleep(900) }
            }
            "type_text" -> hands!!.type(input.optInt("n"), input.optString("text"))
            "scroll" -> hands!!.scroll(input.optInt("n", 0), input.optString("direction") != "up").also { Thread.sleep(500) }
            "press_key" -> hands!!.press(input.optString("key")).also { Thread.sleep(700) }
            "open_app" -> openApp(input.optString("name")).also { Thread.sleep(1500) }
            else -> "Unknown tool $name"
        }
    }

    /** Launch the installed app whose name matches best (exact, then starts with, then contains). */
    private fun openApp(name: String): String {
        val pm = context.packageManager
        val apps = pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .map { it.loadLabel(pm).toString() to it.activityInfo.packageName }
        val wanted = name.trim().lowercase()
        val match = apps.firstOrNull { it.first.lowercase() == wanted }
            ?: apps.firstOrNull { it.first.lowercase().startsWith(wanted) }
            ?: apps.firstOrNull { wanted in it.first.lowercase() }
            ?: return "No installed app called $name"
        val launch = pm.getLaunchIntentForPackage(match.second) ?: return "Can't open ${match.first}"
        context.startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return "opened ${match.first}"
    }
}
