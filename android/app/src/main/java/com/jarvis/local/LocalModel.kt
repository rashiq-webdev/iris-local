package com.jarvis.local

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Qwen3 1.7B on the phone (the user's choice, 2026-11-26), through llama.cpp (src/main/cpp/jarvis_llm.cpp): turns a
 * command into one direct action (PhoneActions) in about a second, offline. Anything it can't map is "none" and goes
 * to the cloud brain (PhoneBrain). The model (Apache-2.0, ~1 GB) is downloaded once and checked against its SHA-256.
 */
class LocalModel private constructor(private val context: Context) {
    companion object {
        const val FILE = "qwen3-1.7b-q4_0.gguf"
        const val URL_ = "https://huggingface.co/unsloth/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_0.gguf"
        const val SIZE = 1_056_782_912L
        const val SHA256 = "c876f159707a4e4f70e045106c69db15bfc935a4981706fd4f65c6e7ea1e81c5"

        const val IDLE_MS = 5 * 60_000L  // unused this long, the model leaves the phone's memory (about 2 GB)

        private val idleTimer by lazy {
            java.util.concurrent.Executors.newSingleThreadScheduledExecutor { task ->
                Thread(task, "iris-model-idle").apply { isDaemon = true }
            }
        }

        @Volatile private var shared: LocalModel? = null
        fun get(context: Context): LocalModel =
            shared ?: synchronized(this) { shared ?: LocalModel(context.applicationContext).also { shared = it } }

        fun file(context: Context) = File(File(context.filesDir, "models"), FILE)
        fun downloaded(context: Context) = file(context).length() == SIZE

        /** Download progress for the phone-mode page (it runs in the other process): a small status file. */
        fun status(context: Context): JSONObject =
            try { JSONObject(File(context.filesDir, "model-status.json").readText()) } catch (_: Exception) { JSONObject() }

        private fun writeStatus(context: Context, json: JSONObject) {
            try { File(context.filesDir, "model-status.json").writeText(json.toString()) } catch (_: Exception) { }
        }

        val ACTIONS = listOf("open_app", "set_alarm", "set_timer", "call", "message", "flashlight", "volume", "media",
            "play_youtube", "navigate", "search_web", "open_settings", "tell_time", "tell_date", "battery", "none")

        // The reply must be exactly {"action": "...", "args": {...}} (string or number values): always parseable.
        private val GRAMMAR = """
root ::= "{\"action\": \"" action "\", \"args\": {" pairs? "}}"
action ::= ${ACTIONS.joinToString(" | ") { "\"$it\"" }}
pairs ::= pair (", " pair)*
pair ::= "\"" [a-z_]+ "\": " value
value ::= "\"" char* "\"" | "-"? [0-9]+
char ::= [^"\\\x00-\x1F] | "\\" ["\\/nt]
""".trim()

        private const val PREFIX = """<|im_start|>system
You turn the user's phone command into ONE action as JSON: {"action": "...", "args": {...}}.
Actions and args:
- open_app {"name": app name}
- set_alarm {"hour": 0-23, "minute": 0-59, "label": optional}
- set_timer {"seconds": number, "label": optional}
- call {"who": contact name or phone number}
- message {"app": "whatsapp" or "sms", "who": contact name or number, "text": the message}
- flashlight {"state": "on" or "off"}
- volume {"level": "up", "down", "mute" or "max"}
- media {"command": "play", "pause", "next" or "previous"}
- play_youtube {"query": what to play}
- navigate {"place": destination}
- search_web {"query": search words}
- open_settings {"page": "wifi", "bluetooth", "display", "sound", "battery", "location", "data" or "all"}
- tell_time {}  tell_date {}  battery {}
- none {} for anything else: questions, reading or doing things inside apps, several steps, or unclear requests.
Use 24-hour time (7 pm = 19). Copy names and message text exactly as said. Never guess: if unsure, use none.
Examples:
open youtube -> {"action": "open_app", "args": {"name": "YouTube"}}
wake me up at 6:30 tomorrow -> {"action": "set_alarm", "args": {"hour": 6, "minute": 30}}
timer for 5 minutes -> {"action": "set_timer", "args": {"seconds": 300}}
call mom -> {"action": "call", "args": {"who": "mom"}}
whatsapp Ali that I'm on my way -> {"action": "message", "args": {"app": "whatsapp", "who": "Ali", "text": "I'm on my way"}}
turn on the torch -> {"action": "flashlight", "args": {"state": "on"}}
play arijit singh songs on youtube -> {"action": "play_youtube", "args": {"query": "arijit singh songs"}}
take me to the airport -> {"action": "navigate", "args": {"place": "airport"}}
what is the capital of France -> {"action": "none", "args": {}}
open whatsapp and read my last message -> {"action": "none", "args": {}}
<|im_end|>
"""
    }

    external fun nativeLoad(path: String, threads: Int): Long
    external fun nativeSetPrefix(handle: Long, prefix: String): Boolean
    external fun nativeGenerate(handle: Long, suffix: String, grammar: String, maxTokens: Int): ByteArray
    external fun nativeFree(handle: Long)

    private val engine = OnDemand(IDLE_MS, load = ::loadNow,
        free = { h -> nativeFree(h); android.util.Log.i("JarvisLLM", "unused for a while: released") },
        later = { ms, task -> idleTimer.schedule(task, ms, java.util.concurrent.TimeUnit.MILLISECONDS) },
        now = android.os.SystemClock::elapsedRealtime)

    /** Whether the model loads (a few seconds when it isn't in memory). It is released again when nothing uses it. */
    fun load(): Boolean = engine.use { true } == true

    /** The model, then the fixed instructions into the cache; 0 when it couldn't be loaded. */
    private fun loadNow(): Long {
        if (!downloaded(context)) return 0L
        val started = System.currentTimeMillis()
        try {
            System.loadLibrary("jarvis_llm")
            // Snapdragon 7+ Gen 3: 1 prime + 4 performance cores; the 3 small cores would slow it down.
            val h = nativeLoad(file(context).path, 4)
            if (h == 0L) return 0L
            if (!nativeSetPrefix(h, PREFIX)) { nativeFree(h); return 0L }
            android.util.Log.i("JarvisLLM", "loaded in ${System.currentTimeMillis() - started} ms")
            return h
        } catch (error: Throwable) {
            android.util.Log.e("JarvisLLM", "load failed", error)
            return 0L
        }
    }

    /** The action for a command, or null when the model isn't ready or the answer is unusable. */
    fun decide(command: String): JSONObject? {
        val words = command.replace("<|", "").replace("|>", "").take(300)
        val suffix = "<|im_start|>user\n$words /no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        val started = System.currentTimeMillis()
        val raw = engine.use { String(nativeGenerate(it, suffix, GRAMMAR, 120), Charsets.UTF_8) } ?: return null
        android.util.Log.i("JarvisLLM", "decided in ${System.currentTimeMillis() - started} ms: $raw")
        return try { JSONObject(raw).takeIf { it.optString("action") in ACTIONS } } catch (_: Exception) { null }
    }

    /** Download the model (resumes a partial file), verify its SHA-256, then check that it loads. */
    fun download(): String {
        val target = file(context)
        if (downloaded(context)) return if (load()) "ready" else "couldn't load the model"
        target.parentFile?.mkdirs()
        val part = File(target.path + ".part")
        try {
            var have = if (part.exists()) part.length() else 0L
            val connection = (URL(URL_).openConnection() as HttpURLConnection).apply {
                connectTimeout = 20_000; readTimeout = 60_000; instanceFollowRedirects = true
                if (have > 0) setRequestProperty("Range", "bytes=$have-")
            }
            if (connection.responseCode == 200) have = 0L  // the server sent the whole file: start over
            else if (connection.responseCode != 206) return "download failed (${connection.responseCode})"
            connection.inputStream.use { input ->
                java.io.FileOutputStream(part, have > 0).use { output ->
                    val buffer = ByteArray(1 shl 16)
                    var done = have
                    var lastReport = 0L
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        output.write(buffer, 0, n)
                        done += n
                        if (System.currentTimeMillis() - lastReport > 1000) {
                            lastReport = System.currentTimeMillis()
                            writeStatus(context, JSONObject().put("state", "downloading").put("done", done).put("total", SIZE))
                        }
                    }
                }
            }
            writeStatus(context, JSONObject().put("state", "checking"))
            if (part.length() != SIZE || sha256(part) != SHA256) {
                part.delete()
                return "the download was damaged; try again"
            }
            if (!part.renameTo(target)) return "couldn't save the model"
            return if (load()) "ready" else "couldn't load the model"
        } catch (error: Exception) {
            return "download stopped: ${error.message?.take(80)} (it resumes next time)"
        }
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(1 shl 16)
            while (true) { val n = input.read(buffer); if (n < 0) break; digest.update(buffer, 0, n) }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    fun reportStatus(state: String, message: String = "") =
        writeStatus(context, JSONObject().put("state", state).put("message", message))
}
