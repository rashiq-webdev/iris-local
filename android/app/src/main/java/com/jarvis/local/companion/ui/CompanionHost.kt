package com.jarvis.local.companion.ui

import com.jarvis.local.Branding

/**
 * What the overlay needs from the rest of the Companion. The overlay lane codes against these small interfaces; the
 * core lane's FeatureRegistry / CompanionPrefs / EventStore are adapted to them in one place (see CompanionOverlayController
 * `hostFor`). Nothing here performs an action by itself: every action goes through the existing service paths and the
 * PC permission broker, and the orb never grants itself anything.
 */

/** One shortcut tile. [needsConfirm] = consequential: the orb asks before running it. */
data class Shortcut(
    val id: String,
    val label: String,
    val glyph: String,
    val description: String,
    val needsConfirm: Boolean = false,
    /** Why it can't be used right now (needs the PC, a grant, a permission); null = usable. Shown, never bypassed. */
    val unavailableReason: String? = null,
) {
    val usable get() = unavailableReason == null
}

fun interface ShortcutSource {
    /** All shortcuts that can be offered now (the core registry decides availability and permissions). */
    fun shortcuts(): List<Shortcut>

    companion object {
        /** Built-ins used until (or without) the core registry. */
        val BUILT_IN = ShortcutSource {
            listOf(
                Shortcut("chat", "Ask", "?", "Type a request"),
                Shortcut("voice", "Talk", "●", "Talk to ${Branding.ASSISTANT}"),
                Shortcut("updates", "Updates", "↓", "Your updates"),
                Shortcut("open_app", "Open app", "↗", "Open the ${Branding.ASSISTANT} app"),
                Shortcut("customize", "Customize", "✎", "Change the orb"),
                Shortcut("hide", "Hide orb", "–", "Hide the orb until you turn it back on"),
            )
        }
    }
}

/** One update shown in the panel. Text is untrusted data: shown through [UntrustedText] only. */
data class UpdateItem(val id: String, val title: String, val body: String, val timeLabel: String = "", val read: Boolean = false)

interface UpdateSource {
    fun unreadCount(): Int
    fun items(limit: Int): List<UpdateItem>
    fun markRead(id: String)
    fun markAllRead()
    /** Called when the list changes (event sync). Returns a handle to stop listening. */
    fun observe(onChange: () -> Unit): AutoCloseable

    companion object {
        val EMPTY = object : UpdateSource {
            override fun unreadCount() = 0
            override fun items(limit: Int) = emptyList<UpdateItem>()
            override fun markRead(id: String) {}
            override fun markAllRead() {}
            override fun observe(onChange: () -> Unit) = AutoCloseable { }
        }
    }
}

/**
 * A Claude Code / Codex prompt waiting for the user (the PC feed's `approvals`; the same payload Notifier.approval reads).
 * [options] are the buttons (id to label, at most 4); empty = too complex for the orb, shown with "Open in Jarvis".
 * [question] is set for a simple one-question prompt: the answer is the option's label, not an id.
 */
data class AgentApproval(val id: String, val title: String, val detail: String, val options: List<Pair<String, String>>,
                         val question: String? = null) {
    companion object {
        const val MAX_OPTIONS = 4

        fun from(json: org.json.JSONObject): AgentApproval? {
            val id = json.optString("id").trim().takeIf { it.isNotEmpty() && it.length <= 120 } ?: return null
            val agent = json.optString("agent").ifBlank { "Claude Code" }
            val kind = json.optString("kind").ifBlank { "permission" }
            val project = json.optString("project")
            val where = if (project.isBlank()) "" else " · $project"
            if (kind == "question") {
                val questions = json.optJSONArray("questions")
                val first = questions?.optJSONObject(0)
                val labels = first?.optJSONArray("options")?.let { o -> (0 until o.length()).map { o.optJSONObject(it)?.optString("label").orEmpty() } }.orEmpty()
                val simple = (questions?.length() ?: 0) == 1 && first?.optBoolean("multiSelect") != true && labels.size in 1..MAX_OPTIONS && labels.all { it.isNotBlank() }
                val q = first?.optString("question").orEmpty()
                return AgentApproval(id, "$agent asks$where", q, if (simple) labels.map { it to it } else emptyList(), if (simple) q else null)
            }
            val what = (if (kind == "plan") json.optString("plan").ifBlank { json.optString("action") } else json.optString("action"))
            val title = if (kind == "plan") "$agent wants to start its plan$where" else "$agent wants to use ${json.optString("tool")}$where"
            val opts = json.optJSONArray("options")?.let { o -> (0 until o.length()).mapNotNull { i ->
                o.optJSONObject(i)?.let { it.optString("id") to it.optString("label") }?.takeIf { (a, b) -> a.isNotBlank() && b.isNotBlank() }
            } }.orEmpty()
            // Too many choices to show safely as buttons: open the app instead of guessing which one is "allow".
            return AgentApproval(id, title, what, if (opts.size in 1..MAX_OPTIONS) opts else emptyList())
        }

        fun parseAll(list: List<org.json.JSONObject>) = list.mapNotNull { from(it) }
    }
}

/** Where a typed request will be handled, shown before it is sent. Informational: routing itself is the service's. */
enum class Destination(val label: String) {
    PC("Handled on your Windows PC"),
    PHONE_THEN_CLOUD("Handled on this phone; your cloud brain only if the phone can't"),
    CLOUD("Handled by the cloud brain you set up"),
}

/** The same rule JarvisService.answer() applies, as a pure function: only used to LABEL where a request will go. */
object DestinationRouter {
    fun route(aboutPc: Boolean, strictLocalOnly: Boolean, localModelReady: Boolean): Destination = when {
        aboutPc || strictLocalOnly -> Destination.PC       // strict mode: nothing leaves for the cloud, it goes to the PC
        localModelReady -> Destination.PHONE_THEN_CLOUD
        else -> Destination.CLOUD
    }
}

/** Calls into the running JarvisService. All lambdas are thin: the service decides, the PC broker enforces. */
class ServiceBridge(
    /** Start one conversation on the existing microphone loop; returns why it can't (muted, busy...) or null. */
    val startVoice: () -> String?,
    /** Send a typed request to the service's normal request path (`ASK`). */
    val sendText: (String) -> Unit,
    /** Stop everything this phone started (cancelRequest) and tell the PC to stop this phone's request. */
    val stopAll: () -> Unit,
    /** Emergency stop on the PC (`/control pause`); true when the PC accepted. Never resumes. */
    val pausePc: () -> Boolean,
    /** Which place will handle [text]; null when unknown. Uses PcRouting / LocalOnly (pure). */
    val destination: (String) -> Destination,
    /** Open the Jarvis app window, optionally at a core feature id (an activity launch: only from a user tap). */
    val openApp: (String?) -> Unit,
    /** Is this phone paired (has a device key). */
    val paired: () -> Boolean,
    /** Mute / unmute the phone's microphone loop, using the service's own mute flag (never restarts the service). */
    val setMuted: (Boolean) -> Unit,
    /** Answer a Claude Code / Codex prompt through the existing ActionReceiver path (id + decision, or question + answer). */
    val answerAgent: (id: String, decision: String?, question: String?, answer: String?) -> Unit,
)

/**
 * The orb's Emergency stop, as plain steps so a unit test can prove them (TEST_PLAN T61). Everything on this phone happens
 * first and never waits for the network: the microphone loop is muted, then what this phone started is cancelled, then the PC
 * is asked to pause (the PC's own permission check decides). Each step is guarded, so a failure in one never skips the next,
 * and an unreachable PC leaves the phone stopped. Nothing here ever resumes anything.
 */
object EmergencyStop {
    enum class Outcome { PC_PAUSED, PHONE_ONLY }

    /** Mute and cancel on the calling thread; returns without touching the network. */
    fun stopPhone(stopAll: () -> Unit, setMuted: (Boolean) -> Unit) {
        try { setMuted(true) } catch (_: Exception) { }
        try { stopAll() } catch (_: Exception) { }
    }

    /** Ask the PC to pause (call off the main thread). */
    fun pausePc(pausePc: () -> Boolean): Outcome =
        if (try { pausePc() } catch (_: Exception) { false }) Outcome.PC_PAUSED else Outcome.PHONE_ONLY

    fun message(outcome: Outcome): String = when (outcome) {
        Outcome.PC_PAUSED -> "Everything stopped and listening is muted. Resume the PC on the PC."
        Outcome.PHONE_ONLY -> "Stopped on this phone. The PC didn't confirm a pause."
    }
}
