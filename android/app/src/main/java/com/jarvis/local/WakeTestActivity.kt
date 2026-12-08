package com.jarvis.local

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import kotlin.math.ln

/** Everything the screen shows, as one immutable snapshot. */
internal data class WakeTestUi(
    val micAllowed: Boolean = false,
    val listening: Boolean = false,       // chunks are arriving
    val problem: String? = null,
    val score: Float = 0f,
    val peakScore: Float = 0f,            // the highest score of the last 2 s
    val level: Float = 0f,                // microphone loudness 0..1 (log scale)
    val triggerFlash: Boolean = false,
    val phase: WakeTestSession.Phase = WakeTestSession.Phase.IDLE,
    val round: WakeTestRound? = null,
    val attempt: Int = 0,
    val remainingMs: Long = 0,
    val caught: Int = 0,
    val missed: Int = 0,
    val noAudio: Int = 0,
    val stray: Int = 0,
    val falseTriggers: Int = 0,
    val results: WakeTestResults = WakeTestResults(),
    val notice: String? = null,
    val licence: String = "",
    val modelOk: Boolean = true,
    /** SHA-256 of the bundled model (BuildConfig), shown in the header; null when this build has none. */
    val modelSha: String? = null,
)

/**
 * Settings > Wake word test. A self-check: it measures the bundled "Hey Iris" model with the owner's own
 * voice. It listens only while this screen is open and in front (onResume to onPause), keeps no recording, sends no audio
 * anywhere and starts no service. Leaving the screen stops the microphone and any running pass; finished rounds are kept
 * (in this app's private preferences, as counts and times only).
 */
class WakeTestActivity : ComponentActivity() {
    private var ui by mutableStateOf(WakeTestUi())
    private val main = Handler(Looper.getMainLooper())
    private var engine: WakeTestEngine? = null
    private var peaks = ArrayDeque<Pair<Long, Float>>()
    private var lastTriggerAt = Long.MIN_VALUE
    private val session = WakeTestSession(object : WakeTestSession.Sink {
        override fun roundFinished(result: RoundResult) = saveResults(ui.results.withRound(result))
        override fun listenFinished(result: ListenResult) = saveResults(ui.results.withListen(result))
    })

    private val askMic = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        ui = ui.copy(micAllowed = granted)
        if (granted && resumed) startEngine()
    }
    private var resumed = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        // A 5-minute pass must not be cut short by the screen turning off; the flag goes with the screen.
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        ui = ui.copy(
            results = WakeTestResults.fromJson(prefs().getString(KEY_RESULTS, null)),
            licence = HeyIrisModel.licenceText(this),
            modelOk = HeyIrisModel.present(this),
            modelSha = HeyIrisModel.buildSha(),
        )
        setContent {
            WakeTestScreen(
                ui = ui,
                onBack = ::finish,
                onAllowMic = { askMic.launch(Manifest.permission.RECORD_AUDIO) },
                onStartRound = ::startRound,
                onStartListen = ::startListen,
                onStop = ::stopSession,
                onCopy = ::copyResults,
                onClear = ::clearResults,
            )
        }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        val allowed = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        ui = ui.copy(micAllowed = allowed, notice = ui.notice)
        if (allowed) startEngine()
    }

    override fun onPause() {
        super.onPause()
        resumed = false
        val wasRunning = session.running
        stopEngine()
        session.cancel(SystemClock.elapsedRealtime(),
            if (isChangingConfigurations) "the screen was recreated (rotation or display setting)" else "the screen was left (onPause)")
        ui = ui.copy(
            listening = false, score = 0f, peakScore = 0f, level = 0f, triggerFlash = false,
            notice = if (wasRunning) "Stopped because you left the screen. Finished rounds are kept; an unfinished round was dropped."
            else ui.notice,
        )
        refresh(SystemClock.elapsedRealtime())
    }

    override fun onDestroy() {
        stopEngine()
        super.onDestroy()
    }

    private fun prefs() = getSharedPreferences("wake_test", Context.MODE_PRIVATE)

    private fun saveResults(results: WakeTestResults) {
        prefs().edit().putString(KEY_RESULTS, results.toJson()).apply()
        ui = ui.copy(results = results)
    }

    private fun startEngine() {
        if (engine != null) return
        peaks.clear()
        engine = WakeTestEngine(applicationContext,
            onChunk = { chunk -> main.post { onChunk(chunk) } },
            onProblem = { text -> main.post { onProblem(text) } }).also { it.start() }
    }

    private fun stopEngine() {
        engine?.stop()
        engine = null
    }

    private fun onProblem(text: String) {
        session.cancel(SystemClock.elapsedRealtime(), text)
        engine = null
        ui = ui.copy(problem = text, listening = false, modelOk = ui.modelOk && !text.contains("wake model"))
        refresh(SystemClock.elapsedRealtime())
    }

    private fun onChunk(chunk: WakeTestEngine.Chunk) {
        if (!resumed || engine == null) return
        session.tick(chunk.atMs)
        session.onLevel(chunk.atMs, chunk.rms)
        if (chunk.triggered) { lastTriggerAt = chunk.atMs; session.onTrigger(chunk.atMs) }
        peaks.addLast(chunk.atMs to chunk.score)
        while (peaks.isNotEmpty() && chunk.atMs - peaks.first().first > 2_000) peaks.removeFirst()
        ui = ui.copy(
            listening = true, problem = null, score = chunk.score, peakScore = peaks.maxOf { it.second },
            level = (ln(chunk.rms + 1.0) / ln(8000.0)).toFloat().coerceIn(0f, 1f),
            triggerFlash = chunk.atMs - lastTriggerAt < 1_500,
        )
        refresh(chunk.atMs)
    }

    private fun refresh(now: Long) {
        ui = ui.copy(
            phase = session.phase, round = session.round, attempt = session.attemptNumber,
            remainingMs = session.remainingMs(now), caught = session.caughtSoFar, missed = session.missedSoFar,
            noAudio = session.noAudioSoFar, stray = session.strayTriggers, falseTriggers = session.falseTriggers,
        )
    }

    private fun startRound(round: WakeTestRound) {
        if (session.running || !ui.listening) return
        ui = ui.copy(notice = null)
        session.startRound(round, SystemClock.elapsedRealtime())
        refresh(SystemClock.elapsedRealtime())
    }

    private fun startListen() {
        if (session.running || !ui.listening) return
        ui = ui.copy(notice = null)
        session.startListen(SystemClock.elapsedRealtime())
        refresh(SystemClock.elapsedRealtime())
    }

    private fun stopSession() {
        session.cancel(SystemClock.elapsedRealtime(), "Stop pressed")
        ui = ui.copy(notice = "Stopped. Finished rounds are kept; an unfinished round was dropped.")
        refresh(SystemClock.elapsedRealtime())
    }

    private fun copyResults() {
        val clip = ClipData.newPlainText("Hey Iris wake word check results", ui.results.report(BuildConfig.VERSION_NAME))
        (getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(clip)
        ui = ui.copy(notice = "Results copied as plain text (no audio, no personal data).")
    }

    private fun clearResults() {
        prefs().edit().remove(KEY_RESULTS).apply()
        ui = ui.copy(results = WakeTestResults(), notice = "Results cleared.")
    }

    private companion object {
        const val KEY_RESULTS = "results"
    }
}
