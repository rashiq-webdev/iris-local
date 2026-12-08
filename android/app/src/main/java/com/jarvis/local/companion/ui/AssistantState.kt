package com.jarvis.local.companion.ui

/** What the orb shows. Driven only by real service / backend signals. */
enum class OrbState(val label: String) {
    IDLE("Ready"), LISTENING("Listening"), THINKING("Thinking"), SPEAKING("Speaking"), EXECUTING("Working"),
    WAITING_APPROVAL("Needs your OK"), COMPLETED("Done"), DISCONNECTED("PC not reachable"), ERROR("Something went wrong"),
    SILENT("Not listening")
}

/** What the service is doing right now (the part of the state that comes from the request flow). */
enum class Phase { NONE, LISTENING, THINKING, EXECUTING, WAITING_APPROVAL }

/** The raw facts. [OrbStateMapper] turns them into one [OrbState]. */
data class AssistantSignals(
    val phase: Phase = Phase.NONE,
    val speaking: Boolean = false,
    val approvalPending: Boolean = false,
    /** A Claude Code / Codex prompt is waiting (from the PC feed). */
    val agentPending: Boolean = false,
    val paired: Boolean = true,
    /** The PC feed is failing (events loop errors); false until the service says so. */
    val pcUnreachable: Boolean = false,
    /** Listening is paused: "muted", "battery saver" or "screen off". Null = listening. */
    val silentReason: String? = null,
    val completedUntil: Long = 0,
    val errorUntil: Long = 0,
)

object OrbStateMapper {
    /** Priority: an approval always wins, then what Jarvis is saying/hearing/doing, then results, then connection. */
    fun map(s: AssistantSignals, now: Long): OrbState = when {
        s.approvalPending || s.agentPending || s.phase == Phase.WAITING_APPROVAL -> OrbState.WAITING_APPROVAL
        s.speaking -> OrbState.SPEAKING
        s.phase == Phase.LISTENING -> OrbState.LISTENING
        s.phase == Phase.EXECUTING -> OrbState.EXECUTING
        s.phase == Phase.THINKING -> OrbState.THINKING
        now < s.errorUntil -> OrbState.ERROR
        now < s.completedUntil -> OrbState.COMPLETED
        !s.paired || s.pcUnreachable -> OrbState.DISCONNECTED
        s.silentReason != null -> OrbState.SILENT
        else -> OrbState.IDLE
    }

    /** The next moment the mapped state can change by itself (a "done" or error fading), or null. */
    fun nextExpiry(s: AssistantSignals, now: Long): Long? =
        listOf(s.errorUntil, s.completedUntil).filter { it > now }.minOrNull()
}

/**
 * Turns the text of the existing card (Overlay.show) into a phase. The service reports its state to the card as text
 * plus a "working" flag; this is the single place that reads that text. Unknown working text counts as THINKING.
 */
object StatusInterpreter {
    /** A change to apply: [phase] new phase; [completed]/[error] mark a short-lived result. */
    data class Result(val phase: Phase, val completed: Boolean = false, val error: Boolean = false, val keep: Boolean = false)

    private val errorMarks = listOf("couldn't reach", "something went wrong", "isn't available", "recording failed",
        "isn't paired", "can't reach", "couldn't do that")

    fun interpret(status: String?, working: Boolean, reply: String?, previous: Phase): Result {
        val s = status?.trim().orEmpty()
        val low = s.lowercase()
        if (working) {
            return when {
                s.isEmpty() -> Result(if (previous == Phase.NONE) Phase.THINKING else previous, keep = true)
                low.startsWith("listening") || low.startsWith("get ready") || low.startsWith("● recording") ||
                    (low.startsWith("sorry") && low.contains("go ahead")) -> Result(Phase.LISTENING)
                low.startsWith("waiting for your ok") -> Result(Phase.WAITING_APPROVAL)
                low.startsWith("thinking") || low.startsWith("understanding") || low.startsWith("asking") ||
                    low.startsWith("sending") || low.startsWith("still working") -> Result(Phase.THINKING)
                low.contains(" — ") || s.endsWith("…") || s.endsWith("...") -> Result(Phase.EXECUTING)
                else -> Result(Phase.THINKING)
            }
        }
        return when {
            errorMarks.any { low.contains(it) } -> Result(Phase.NONE, error = true)
            !reply.isNullOrBlank() -> Result(Phase.NONE, completed = true)
            else -> Result(Phase.NONE)   // "Stopped", "Okay.", "Denied", "Sorry, I didn't catch that."
        }
    }
}

/**
 * How the eye moves. Continuous motion only while Iris is actively doing something and the user allows it.
 * [OrbAnimation.blink] (idle, done, thinking) is not continuous: the view wakes up only for a ~250 ms blink every 4 to 7 s.
 * [PULSE] (speaking) gently pulses the pupil, [GLANCE] (thinking) slowly looks left and right, [SPIN] (working) circles the pupil, [BREATHE] (needs your OK) pulses
 * the iris ring, [WAVE] (listening, speaking) lets the pupil follow the voice level.
 */
enum class OrbMotion { NONE, BREATHE, SPIN, WAVE, GLANCE, PULSE }

enum class AnimationIntensity(val label: String, val scale: Float) { OFF("Off", 0f), LOW("Low", 0.5f), MEDIUM("Medium", 1f), HIGH("High", 1.5f) }

data class OrbAnimation(val motion: OrbMotion, val periodMs: Long, val amplitude: Float, val blink: Boolean = false) {
    /** True when anything at all moves (a frame loop, level-driven drawing or blinking). */
    val moving get() = motion != OrbMotion.NONE || blink
    /** True when the motion needs a running frame loop (a ValueAnimator), as opposed to level-driven or blink-only. */
    val continuous get() = motion == OrbMotion.BREATHE || motion == OrbMotion.SPIN || motion == OrbMotion.GLANCE || motion == OrbMotion.PULSE
    /** True when the eye blinks now and then in this animation (idle, done, thinking). */
    val blinks get() = blink
}

object AnimationPolicy {
    /** True when the system animation scale is 0 (Settings > Developer options or "Remove animations") or the in-app switch is on. */
    fun reducedMotion(systemAnimatorScale: Float, inApp: Boolean) = inApp || systemAnimatorScale <= 0f

    fun decide(state: OrbState, visible: Boolean, reducedMotion: Boolean, intensity: AnimationIntensity): OrbAnimation {
        val none = OrbAnimation(OrbMotion.NONE, 0, 0f)
        if (!visible || reducedMotion || intensity == AnimationIntensity.OFF) return none
        val a = intensity.scale
        return when (state) {
            OrbState.LISTENING -> OrbAnimation(OrbMotion.WAVE, 120, 0.12f * a)     // the pupil breathes with the mic level
            OrbState.SPEAKING -> OrbAnimation(OrbMotion.PULSE, 1_200, 0.10f * a)   // no voice level is fed while speaking: a gentle pulse
            OrbState.THINKING -> OrbAnimation(OrbMotion.GLANCE, 3_200, 0.6f * a, blink = true)   // slow look left and right
            OrbState.EXECUTING -> OrbAnimation(OrbMotion.SPIN, 1_800, 0.35f * a)   // pupil circles
            OrbState.WAITING_APPROVAL -> OrbAnimation(OrbMotion.BREATHE, 1_800, 0.06f * a)
            OrbState.IDLE, OrbState.COMPLETED -> OrbAnimation(OrbMotion.NONE, 0, 0f, blink = true)   // calm eye; blink only
            else -> none                                                           // error, silent, offline: static (half closed / asleep)
        }
    }
}

/**
 * The one place the service's signals land (called from Overlay and JarvisService; any thread). It keeps the raw facts,
 * maps them to an [OrbState] and tells the (optional) listener. Holds the approval answer so the card and the orb
 * answer the same request exactly once.
 */
class CompanionSignalHub(private val clock: () -> Long = System::currentTimeMillis) {
    interface Listener {
        fun onState(state: OrbState, signals: AssistantSignals)
        fun onLevel(level: Float)
        fun onReply(you: String?, reply: String)
        fun onApproval(summary: String?)
        fun onAgentApprovals(items: List<AgentApproval>)
    }

    @Volatile var listener: Listener? = null
    private val lock = Any()
    private var signals = AssistantSignals()
    private var lastState = OrbState.IDLE
    private var approvalAnswer: ((Boolean) -> Unit)? = null
    private var approvalSummary: String? = null
    private var approvalToken: Any? = null
    @Volatile private var agentItems: List<AgentApproval> = emptyList()

    companion object {
        const val RESULT_VISIBLE_MS = 4_000L
        /** Process-wide hub (the service's process). */
        val shared = CompanionSignalHub()
    }

    val state: OrbState get() = synchronized(lock) { OrbStateMapper.map(signals, clock()) }
    val current: AssistantSignals get() = synchronized(lock) { signals }
    val pendingApproval: String? get() = synchronized(lock) { approvalSummary }
    val agentApprovals: List<AgentApproval> get() = agentItems
    /** Any question for the user, from the card flow or from Claude Code / Codex. */
    val anyApproval: Boolean get() = pendingApproval != null || agentItems.isNotEmpty()

    /** The full set of agent prompts now waiting (replaces the previous set; empty clears). */
    fun onAgentApprovals(items: List<AgentApproval>) {
        if (items == agentItems) return
        agentItems = items
        update { it.copy(agentPending = items.isNotEmpty()) }
        listener?.onAgentApprovals(items)
    }


    /** The card text changed (Overlay.show). */
    fun onShow(you: String?, status: String?, reply: String?, working: Boolean) {
        update {
            val r = StatusInterpreter.interpret(status, working, reply, it.phase)
            val now = clock()
            it.copy(
                phase = r.phase,
                completedUntil = if (r.completed) now + RESULT_VISIBLE_MS else if (working) 0 else it.completedUntil,
                errorUntil = if (r.error) now + RESULT_VISIBLE_MS else if (working) 0 else it.errorUntil,
            )
        }
        if (!reply.isNullOrBlank() && !working) listener?.onReply(you, reply)
    }

    fun onSpeaking(on: Boolean) = update { it.copy(speaking = on) }

    fun onHide() = update { it.copy(phase = Phase.NONE, speaking = false) }

    fun onLevel(level: Float) { listener?.onLevel(level.coerceIn(0f, 1f)) }

    /**
     * An approval question appeared ([summary] non-null) or went away (null). Returns the function that answers it: it
     * runs [answer] at most once whichever surface (the card or the orb) calls it, then runs [onAnswered] (the card
     * hides its own box) and clears the question. A late answer to an old question never clears a newer one.
     */
    fun onApproval(summary: String?, answer: ((Boolean) -> Unit)? = null, onAnswered: () -> Unit = {}): (Boolean) -> Unit {
        if (summary == null) {
            synchronized(lock) { approvalSummary = null; approvalAnswer = null; approvalToken = null }
            update { it.copy(approvalPending = false, phase = leaveWaiting(it.phase)) }
            listener?.onApproval(null)
            return { }
        }
        val token = Any()
        val done = java.util.concurrent.atomic.AtomicBoolean(false)
        val wrapper: (Boolean) -> Unit = { allow ->
            if (done.compareAndSet(false, true)) {
                answer?.invoke(allow)
                onAnswered()
                val mine = synchronized(lock) { (approvalToken === token).also { if (it) { approvalSummary = null; approvalAnswer = null; approvalToken = null } } }
                if (mine) { update { it.copy(approvalPending = false, phase = leaveWaiting(it.phase)) }; listener?.onApproval(null) }
            }
        }
        synchronized(lock) { approvalSummary = summary; approvalAnswer = wrapper; approvalToken = token }
        update { it.copy(approvalPending = true) }
        listener?.onApproval(summary)
        return wrapper
    }

    /** The orb's Allow / Deny: the same wrapper the card uses, so it cannot be answered twice. */
    fun answerApproval(allow: Boolean): Boolean {
        val answer = synchronized(lock) { approvalAnswer } ?: return false
        answer(allow)
        return true
    }

    /** The question went away: the request carries on (the next card text corrects this) rather than staying on "needs your OK". */
    private fun leaveWaiting(p: Phase) = if (p == Phase.WAITING_APPROVAL) Phase.THINKING else p

    fun setSilent(reason: String?) = update { it.copy(silentReason = reason) }
    fun setPaired(paired: Boolean) = update { it.copy(paired = paired) }
    fun setPcUnreachable(down: Boolean) = update { it.copy(pcUnreachable = down) }

    /** Re-evaluate time-based states (a fading "done"); the controller calls this at [nextExpiry]. */
    fun tick() = update { it }

    fun nextExpiry(): Long? = synchronized(lock) { OrbStateMapper.nextExpiry(signals, clock()) }

    fun reset() {
        synchronized(lock) { signals = AssistantSignals(paired = signals.paired); agentItems = emptyList(); approvalAnswer = null; approvalSummary = null; approvalToken = null; lastState = OrbState.IDLE }
    }

    private fun update(change: (AssistantSignals) -> AssistantSignals) {
        val notify: Pair<OrbState, AssistantSignals>? = synchronized(lock) {
            signals = change(signals)
            val s = OrbStateMapper.map(signals, clock())
            if (s != lastState) { lastState = s; s to signals } else null
        }
        if (notify != null) listener?.onState(notify.first, notify.second)
    }
}
