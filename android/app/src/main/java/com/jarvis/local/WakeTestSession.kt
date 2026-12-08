package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.ceil

/**
 * "Hey Iris" TEST MODE (2026-12-07): the rules, the session state machine and the results maths. Pure Kotlin, no audio,
 * no Android classes (WakeTestSessionTest runs it on the JVM). The screen is WakeTestActivity; the audio loop is
 * WakeTestEngine. A self-check with a small sample: nothing here is a claim that "Hey Iris" is supported.
 */
object WakeTestRules {
    /** One guided round = 20 prompted attempts (docs/branding/HEY_IRIS_STATUS.md open item 1: about 20 per room). */
    const val ATTEMPTS_PER_ROUND = 20
    /** Rest before each prompt. Longer than the 2 s cooldown, so a catch never hides the next attempt. */
    const val READY_MS = 2_500L
    const val WINDOW_MS = 3_000L
    const val LISTEN_MS = 300_000L
    /** An interrupted listen-only pass shorter than this is dropped (nothing useful to count). */
    const val MIN_KEPT_LISTEN_MS = 30_000L

    // Owner's thresholds (HEY_IRIS_STATUS.md, WAKE_WORD_TEST_REPORT.md section 6).
    const val MAX_FALSE_REJECT = 0.10
    const val MAX_FALSE_PER_HOUR = 0.5
    const val MAX_LATENCY_MS = 400L

    /** RMS of 16-bit samples below which a window carries no signal at all (the microphone gave silence). */
    const val SILENT_RMS = 3.0
    /** A 100 ms chunk counts as speech above this and above 3x the room's level just before the prompt. */
    const val SPEECH_RMS_MIN = 400.0
    const val SPEECH_FACTOR = 3.0
    /** Above this room level the phrase end cannot be told from the noise: no phrase-end latency. */
    const val NOISY_FLOOR_RMS = 1_500.0
    const val CHUNK_MS = 100L
}

enum class WakeTestRound(val label: String) {
    NORMAL("Normal room"),
    MEDIA("With TV or music on"),
}

enum class AttemptOutcome { CAUGHT, MISSED, NO_AUDIO }

/**
 * One prompted attempt. [fromWindowMs]: window start to trigger (includes reaction time and saying the phrase).
 * [afterPhraseMs]: estimated phrase end to trigger (the reference point of the 400 ms target), null when the phrase end
 * could not be estimated. Both have the timing resolution of one 100 ms chunk plus one 80 ms model step.
 */
data class AttemptResult(val outcome: AttemptOutcome, val fromWindowMs: Long? = null, val afterPhraseMs: Long? = null)

/** One finished guided round. [stray]: triggers outside any prompt window (a late catch, or a false trigger). */
data class RoundResult(val round: WakeTestRound, val attempts: List<AttemptResult>, val stray: Int) {
    val caught get() = attempts.count { it.outcome == AttemptOutcome.CAUGHT }
    val missed get() = attempts.count { it.outcome == AttemptOutcome.MISSED }
    val noAudio get() = attempts.count { it.outcome == AttemptOutcome.NO_AUDIO }
    /** Attempts that count: those with a signal on the microphone. */
    val valid get() = attempts.size - noAudio
    val missRate: Double? get() = if (valid == 0) null else missed.toDouble() / valid
    private val fromWindow get() = attempts.mapNotNull { it.fromWindowMs }
    private val afterPhrase get() = attempts.mapNotNull { it.afterPhraseMs }
    val medianFromWindowMs get() = median(fromWindow)
    val worstFromWindowMs get() = fromWindow.maxOrNull()
    val medianAfterPhraseMs get() = median(afterPhrase)
    val p95AfterPhraseMs get() = percentile95(afterPhrase)
    val worstAfterPhraseMs get() = afterPhrase.maxOrNull()
    val complete get() = attempts.size == WakeTestRules.ATTEMPTS_PER_ROUND

    companion object {
        fun median(values: List<Long>): Long? {
            if (values.isEmpty()) return null
            val s = values.sorted()
            return if (s.size % 2 == 1) s[s.size / 2] else (s[s.size / 2 - 1] + s[s.size / 2]) / 2
        }

        /** Nearest rank: the ceil(0.95 n)-th smallest. */
        fun percentile95(values: List<Long>): Long? {
            if (values.isEmpty()) return null
            val s = values.sorted()
            return s[ceil(0.95 * s.size).toInt().coerceIn(1, s.size) - 1]
        }
    }
}

/** The listen-only pass: [elapsedMs] actually listened (shorter than 5 minutes when interrupted). */
data class ListenResult(val elapsedMs: Long, val falseTriggers: Int, val completed: Boolean, val stopReason: String? = null) {
    val perHour: Double? get() = if (elapsedMs <= 0) null else falseTriggers * 3_600_000.0 / elapsedMs
    /** 95% upper bound of the rate when nothing was heard (rule of three); null when something was. */
    val upperBoundWhenZero: Double? get() = if (falseTriggers == 0 && elapsedMs > 0) 3.0 * 3_600_000.0 / elapsedMs else null
}

enum class VerdictStatus { PASS, FAIL, NOT_RUN }

data class Verdict(val name: String, val status: VerdictStatus, val detail: String)

/** What the owner has collected so far: finished rounds and the listen-only pass. */
data class WakeTestResults(val rounds: Map<WakeTestRound, RoundResult> = emptyMap(), val listen: ListenResult? = null) {
    val isEmpty get() = rounds.isEmpty() && listen == null

    fun withRound(r: RoundResult) = copy(rounds = rounds + (r.round to r))
    fun withListen(l: ListenResult) = copy(listen = l)

    /** Pass or fail against the owner's thresholds. Always "indicative, small sample". */
    fun verdicts(): List<Verdict> {
        val normal = rounds[WakeTestRound.NORMAL]
        val reject = when {
            normal == null -> Verdict("False rejects (at most 10%, normal room)", VerdictStatus.NOT_RUN, "round not done")
            normal.valid < WakeTestRules.ATTEMPTS_PER_ROUND / 2 ->
                Verdict("False rejects (at most 10%, normal room)", VerdictStatus.NOT_RUN,
                    "only ${normal.valid} of ${normal.attempts.size} attempts had microphone signal")
            else -> {
                val rate = normal.missRate!!
                Verdict("False rejects (at most 10%, normal room)",
                    if (rate <= WakeTestRules.MAX_FALSE_REJECT + 1e-9) VerdictStatus.PASS else VerdictStatus.FAIL,
                    "${normal.missed} missed of ${normal.valid} (${percent(rate)})")
            }
        }
        val l = listen
        val falseTrig = if (l == null || l.perHour == null) {
            Verdict("False triggers (at most 0.5 per hour)", VerdictStatus.NOT_RUN, "listen-only pass not done")
        } else {
            val bound = l.upperBoundWhenZero
            Verdict("False triggers (at most 0.5 per hour)",
                if (l.perHour!! <= WakeTestRules.MAX_FALSE_PER_HOUR + 1e-9) VerdictStatus.PASS else VerdictStatus.FAIL,
                "${l.falseTriggers} in ${duration(l.elapsedMs)} = ${"%.1f".format(l.perHour)} per hour" +
                    (if (bound != null) "; this short pass cannot show it: 95% upper bound ${"%.0f".format(bound)} per hour" else ""))
        }
        val p95 = normal?.p95AfterPhraseMs
        val latency = if (p95 == null) {
            Verdict("Latency (at most 400 ms after the phrase ends)", VerdictStatus.NOT_RUN,
                "not comparable: the end of the phrase could not be estimated")
        } else {
            Verdict("Latency (at most 400 ms after the phrase ends)",
                if (p95 <= WakeTestRules.MAX_LATENCY_MS) VerdictStatus.PASS else VerdictStatus.FAIL,
                "95th percentile $p95 ms after the estimated end of the phrase (normal room, +/- 180 ms)")
        }
        return listOf(reject, falseTrig, latency)
    }

    /** Plain text for the Copy results button: no audio, no personal data. */
    fun report(appVersion: String, modelSha: String? = HeyIrisModel.buildSha()): String = buildString {
        appendLine("IRIS wake word check (Hey Iris): SELF-CHECK, SMALL SAMPLE, NOT A CLAIM THAT IT WORKS")
        appendLine("App $appVersion, model hey_iris.onnx sha256 ${modelSha?.take(12) ?: "unknown"}, threshold ${HeyIrisModel.THRESHOLD}, cooldown ${HeyIrisModel.COOLDOWN_MS / 1000} s")
        for (round in WakeTestRound.values()) {
            val r = rounds[round]
            if (r == null) { appendLine("${round.label}: not done"); continue }
            appendLine("${round.label}: caught ${r.caught} of ${r.attempts.size}, missed ${r.missed}, no microphone signal ${r.noAudio}, stray triggers ${r.stray}")
            appendLine("  latency from window start: median ${ms(r.medianFromWindowMs)}, worst ${ms(r.worstFromWindowMs)} (includes reaction and saying the phrase)")
            appendLine("  latency after phrase end (estimate): median ${ms(r.medianAfterPhraseMs)}, 95th percentile ${ms(r.p95AfterPhraseMs)}, worst ${ms(r.worstAfterPhraseMs)}")
        }
        val l = listen
        if (l == null) appendLine("Listen only: not done") else {
            appendLine("Listen only: ${l.falseTriggers} false triggers in ${duration(l.elapsedMs)}${if (l.completed) "" else " (stopped early${l.stopReason?.let { ": $it" } ?: ""})"}, ${"%.1f".format(l.perHour ?: 0.0)} per hour" +
                (l.upperBoundWhenZero?.let { ", 95% upper bound ${"%.0f".format(it)} per hour" } ?: ""))
        }
        appendLine("Against the thresholds (indicative, small sample):")
        for (v in verdicts()) appendLine("  ${v.status.name}: ${v.name}: ${v.detail}")
        append("Timing resolution about 180 ms (100 ms audio chunk + 80 ms model step).")
    }

    fun toJson(): String = JSONObject().apply {
        put("rounds", JSONArray(rounds.values.map { r ->
            JSONObject().put("round", r.round.name).put("stray", r.stray).put("attempts", JSONArray(r.attempts.map { a ->
                JSONObject().put("o", a.outcome.name).put("w", a.fromWindowMs ?: JSONObject.NULL).put("p", a.afterPhraseMs ?: JSONObject.NULL)
            }))
        }))
        listen?.let { put("listen", JSONObject().put("ms", it.elapsedMs).put("n", it.falseTriggers).put("done", it.completed).apply { it.stopReason?.let { r -> put("why", r) } }) }
    }.toString()

    companion object {
        fun fromJson(text: String?): WakeTestResults = try {
            val root = JSONObject(text ?: return WakeTestResults())
            val rounds = (0 until (root.optJSONArray("rounds")?.length() ?: 0)).map { i ->
                val r = root.getJSONArray("rounds").getJSONObject(i)
                val attempts = r.getJSONArray("attempts")
                RoundResult(WakeTestRound.valueOf(r.getString("round")), (0 until attempts.length()).map { j ->
                    val a = attempts.getJSONObject(j)
                    AttemptResult(AttemptOutcome.valueOf(a.getString("o")),
                        if (a.isNull("w")) null else a.getLong("w"), if (a.isNull("p")) null else a.getLong("p"))
                }, r.optInt("stray"))
            }
            val l = root.optJSONObject("listen")?.let { ListenResult(it.getLong("ms"), it.getInt("n"), it.optBoolean("done"), it.optString("why").ifEmpty { null }) }
            WakeTestResults(rounds.associateBy { it.round }, l)
        } catch (_: Exception) { WakeTestResults() }

        private fun percent(v: Double) = "%.0f%%".format(v * 100)
        fun ms(v: Long?) = if (v == null) "n/a" else "$v ms"
        fun duration(ms: Long): String = "%d:%02d".format(ms / 60_000, ms / 1000 % 60)
    }
}

/** The trigger rule of the test (the same as the offline evaluation): a step at or above the threshold, then a cooldown. */
class TriggerGate(private val threshold: Float = HeyIrisModel.THRESHOLD, private val cooldownMs: Long = HeyIrisModel.COOLDOWN_MS) {
    private var last = Long.MIN_VALUE

    fun offer(score: Float, nowMs: Long): Boolean {
        if (score < threshold) return false
        if (last != Long.MIN_VALUE && nowMs - last < cooldownMs) return false
        last = nowMs
        return true
    }

    fun reset() { last = Long.MIN_VALUE }
}

/**
 * The session: one guided round of 20 prompts, or the 5-minute listen-only pass. Driven by the clock the caller passes in
 * (milliseconds, any origin): [tick], [onLevel] (one per 100 ms chunk) and [onTrigger]. Not thread-safe: use it from one
 * thread. A finished round or listen pass goes to [sink]; leaving the screen calls [cancel], which drops an unfinished
 * round and keeps the time actually listened.
 */
class WakeTestSession(private val sink: Sink) {
    interface Sink {
        fun roundFinished(result: RoundResult)
        fun listenFinished(result: ListenResult)
    }

    enum class Phase { IDLE, GET_READY, WINDOW, ROUND_DONE, LISTENING, LISTEN_DONE }

    var phase = Phase.IDLE; private set
    var round: WakeTestRound? = null; private set
    /** 1-based number of the attempt in progress (or the last one when done). */
    var attemptNumber = 0; private set
    var falseTriggers = 0; private set
    var strayTriggers = 0; private set
    val caughtSoFar get() = attempts.count { it.outcome == AttemptOutcome.CAUGHT }
    val missedSoFar get() = attempts.count { it.outcome == AttemptOutcome.MISSED }
    val noAudioSoFar get() = attempts.count { it.outcome == AttemptOutcome.NO_AUDIO }

    private val attempts = ArrayList<AttemptResult>()
    private var phaseStartMs = 0L
    private var windowStartMs = 0L
    private var listenStartMs = 0L
    private val readyLevels = ArrayList<Pair<Long, Double>>()
    private val windowLevels = ArrayList<Pair<Long, Double>>()

    val running get() = phase == Phase.GET_READY || phase == Phase.WINDOW || phase == Phase.LISTENING

    /** Milliseconds left in the current rest, window or listen pass (for the countdown). */
    fun remainingMs(now: Long): Long = when (phase) {
        Phase.GET_READY -> phaseStartMs + WakeTestRules.READY_MS - now
        Phase.WINDOW -> windowStartMs + WakeTestRules.WINDOW_MS - now
        Phase.LISTENING -> listenStartMs + WakeTestRules.LISTEN_MS - now
        else -> 0L
    }.coerceAtLeast(0L)

    fun startRound(which: WakeTestRound, now: Long) {
        check(!running) { "a session is already running" }
        round = which; attempts.clear(); strayTriggers = 0; attemptNumber = 1
        phase = Phase.GET_READY; phaseStartMs = now; readyLevels.clear(); windowLevels.clear()
    }

    fun startListen(now: Long) {
        check(!running) { "a session is already running" }
        round = null; falseTriggers = 0; listenStartMs = now; phase = Phase.LISTENING
    }

    /** Back to idle after a finished round or pass (the buttons come back). */
    fun reset() { check(!running); phase = Phase.IDLE; round = null }

    fun tick(now: Long) {
        while (true) {
            when (phase) {
                Phase.GET_READY -> {
                    if (now < phaseStartMs + WakeTestRules.READY_MS) return
                    windowStartMs = phaseStartMs + WakeTestRules.READY_MS
                    windowLevels.clear(); phase = Phase.WINDOW
                }
                Phase.WINDOW -> {
                    val end = windowStartMs + WakeTestRules.WINDOW_MS
                    if (now < end) return
                    val silent = windowLevels.isEmpty() || windowLevels.all { it.second < WakeTestRules.SILENT_RMS }
                    finishAttempt(AttemptResult(if (silent) AttemptOutcome.NO_AUDIO else AttemptOutcome.MISSED), end)
                }
                Phase.LISTENING -> {
                    if (now < listenStartMs + WakeTestRules.LISTEN_MS) return
                    phase = Phase.LISTEN_DONE
                    sink.listenFinished(ListenResult(WakeTestRules.LISTEN_MS, falseTriggers, true))
                    return
                }
                else -> return
            }
        }
    }

    /** One 100 ms chunk of the microphone ended at [now] with this loudness (RMS of the 16-bit samples). */
    fun onLevel(now: Long, rms: Double) {
        when (phase) {
            Phase.GET_READY -> readyLevels.add(now to rms)
            Phase.WINDOW -> windowLevels.add(now to rms)
            else -> {}
        }
    }

    /** The detector fired at [now]. */
    fun onTrigger(now: Long) {
        tick(now)
        when (phase) {
            Phase.WINDOW -> finishAttempt(AttemptResult(AttemptOutcome.CAUGHT, now - windowStartMs, afterPhrase(now)), now)
            Phase.GET_READY -> strayTriggers++
            Phase.LISTENING -> falseTriggers++
            else -> {}
        }
    }

    /** The screen was left or the user pressed Stop. [reason] is kept in an interrupted listen result (shown in the report). */
    fun cancel(now: Long, reason: String? = null) {
        when (phase) {
            Phase.LISTENING -> {
                val elapsed = (now - listenStartMs).coerceIn(0L, WakeTestRules.LISTEN_MS)
                phase = Phase.IDLE
                if (elapsed >= WakeTestRules.MIN_KEPT_LISTEN_MS) sink.listenFinished(ListenResult(elapsed, falseTriggers, false, reason))
            }
            Phase.GET_READY, Phase.WINDOW -> { phase = Phase.IDLE; attempts.clear() }  // an unfinished round is dropped
            else -> {}
        }
    }

    private fun finishAttempt(result: AttemptResult, endAt: Long) {
        attempts.add(result)
        if (attempts.size >= WakeTestRules.ATTEMPTS_PER_ROUND) {
            phase = Phase.ROUND_DONE
            sink.roundFinished(RoundResult(round!!, attempts.toList(), strayTriggers))
        } else {
            attemptNumber++
            phase = Phase.GET_READY; phaseStartMs = endAt; readyLevels.clear()
        }
    }

    /** Estimated milliseconds from the end of the phrase to [now]: the last loud chunk before the trigger. */
    private fun afterPhrase(now: Long): Long? = estimatePhraseEnd(readyLevels, windowLevels, now)

    companion object {
        /**
         * The room's level is the median of the rest before the prompt; a chunk is speech when it is above
         * max(400, 3x that level). The phrase end is the end of the last speech chunk at or before the trigger. Null when
         * there was no speech chunk or the room is too loud to tell (TV, music).
         */
        fun estimatePhraseEnd(ready: List<Pair<Long, Double>>, window: List<Pair<Long, Double>>, triggerAt: Long): Long? {
            val floor = RoundResult.median(ready.map { (it.second * 1000).toLong() })?.let { it / 1000.0 } ?: 0.0
            if (floor > WakeTestRules.NOISY_FLOOR_RMS) return null
            val gate = maxOf(WakeTestRules.SPEECH_RMS_MIN, floor * WakeTestRules.SPEECH_FACTOR)
            val end = window.lastOrNull { it.first <= triggerAt && it.second > gate }?.first ?: return null
            return (triggerAt - end).coerceAtLeast(0L)
        }
    }
}
