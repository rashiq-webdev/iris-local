package com.jarvis.local

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import android.os.IBinder
import android.os.ParcelFileDescriptor
import android.os.PowerManager
import android.os.SystemClock
import android.util.Base64
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineName
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Iris in the background: listens for "Hey Iris" (even with the screen off), sends what you say to the PC,
 * plays the spoken answer, and shows Iris's notifications (with Allow / Deny on Claude and Codex approvals).
 *
 * Speech detection here only decides when to send a sentence; the PC checks the wake word, the voice lock and noise.
 */
class JarvisService : Service() {
    /**
     * Everything the service runs in the background (the microphone loop, the PC's event feed, requests, wake
     * checks, model loads) is a job in this one scope (Iris 2.0 milestone 3.8), so stopping the service ends all
     * of it together. A failing job is logged; it never takes the app down with it.
     */
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO + CoroutineName("iris-service"))

    private fun work(name: String, block: () -> Unit): Job = scope.launch(CoroutineName(name)) {
        try {
            block()
        } catch (error: CancellationException) {
            throw error
        } catch (error: Throwable) {
            android.util.Log.e("Iris", "$name failed", error)
        }
    }

    /** Wait for a job from blocking code, at most `ms` (like Thread.join(ms)). */
    private fun Job.joinFor(ms: Long) {
        runBlocking { withTimeoutOrNull(ms) { join() } }
    }

    companion object {
        const val START = "start"
        const val STOP = "stop"
        const val MUTE = "mute"
        const val UNMUTE = "unmute"
        const val TALK = "talk"
        const val APP_OPEN = "app_open"
        const val APP_CLOSED = "app_closed"
        const val PAGE_MIC_ON = "page_mic_on"
        const val CLOSED_ID = 7  // "stopped listening" after Android restarted it
        const val CARD_TEST = "card_test"  // MainActivity with extra card_test=1: shows a sample card (testing)
        // The wake word is "Hey Iris" (owner's decision 2026-12-08); see HeyIrisModel for the measured threshold.
        const val REQUEST_START_MS = 4_000L  // after "Hey Iris" (was 6 s: background talk got in, 2026-11-25)
        const val CONVERSATION_MS = 8_000L    // after each answer: the next request without "Hey Iris"
        // Instant card only for a clear "Hey Iris" (the user's scored 0.54-0.997 on 2026-11-25; 0.03 let room
        // sounds open the card). Weaker scores wait for the PC to hear "Iris" in the words (~0.5 s).
        const val WAKE_SHOW = 0.5f   // open the card and start listening for the request
        const val WAKE_SURE = 0.8f   // the user's clear "Hey Iris" scores 0.88-0.99: then the PC checks only the voice
        const val WAKE_ASK = 0.1f    // half-heard (the user's soft "Hey Iris" scored 0.22-0.30): ask the PC
        const val WAKE_HINT = 0.01f   // below this, a sentence without the card isn't sent to the PC at all
        const val PAGE_MIC_OFF = "page_mic_off"
        const val ASK = "ask"  // extra "text": a request for the phone's own brain (the PC can't be reached)
        const val DOWNLOAD_MODEL = "download_model"  // fetch (and then load) the on-phone model
        // Phone-first voice (the user's rule, 2026-11-26): wake word, speech recognition and answers on the phone.
        const val PHONE_FIRST = true
        // The user's clear "Hey Iris" scored 0.75-0.99, soft ones 0.25-0.50; room sounds up to ~0.15.
        // 0.3 missed tries at 0.18-0.23 (2026-11-26 15:23-15:25); room sounds stayed under ~0.15.
        const val PHONE_WAKE = 0.2f
        private const val RATE = 16000
    }

    @Volatile private var running = false
    @Volatile private var muted = false
    @Volatile private var batterySaver = false
    @Volatile private var screenOff = false
    @Volatile private var charging = false
    private var powerSaveReceiverRegistered = false
    // Battery Saver, the screen and the charger decide when listening pauses and the phone may sleep (ListenPolicy).
    private val powerSaveReceiver = object : android.content.BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                PowerManager.ACTION_POWER_SAVE_MODE_CHANGED -> refreshBatterySaver()
                Intent.ACTION_SCREEN_OFF -> screenOff = true
                Intent.ACTION_SCREEN_ON -> screenOff = false
                Intent.ACTION_POWER_CONNECTED -> charging = true
                Intent.ACTION_POWER_DISCONNECTED -> charging = false
            }
            asleepAt = 0L  // decide again now
            applyAwake()
        }
    }
    @Volatile private var appOpen = false
    @Volatile private var pageMic = false  // the window's own call (or voice teaching) is using the microphone
    @Volatile private var speaking = false
    private var lastReply = ""
    private var lastHeard = ""
    private val overlay: Overlay by lazy {
        Overlay(this,
            onClosed = { cancelRequest() },  // ✕: stop everything for this request, end the conversation, card gone
            onStop = {  // Stop: the same, but keep the card a moment to read
                cancelRequest()
                overlay.show(status = "Stopped", working = false, hideAfterMs = 5_000)
            })
    }
    /** Bumped by Stop / ✕: a request started before it is not shown or spoken, whenever its answer arrives. */
    @Volatile private var cancelGen = 0
    @Volatile private var requestInFlight = false
    private val abortListening = java.util.concurrent.atomic.AtomicBoolean(false)

    /** Stop / ✕ on the card: silence Iris, drop a request still being said, and tell the PC to stop working on
     *  one in progress (its pending approval is declined, no further actions run, no answer is spoken). */
    private fun cancelRequest() {
        cancelGen++
        followUpUntil = 0L
        abortListening.set(true)
        stopSpeaking()
        overlay.approval(null)
        if (requestInFlight) work("iris-cancel") { pc.cancel() }
    }

    /** The phone's calls to the PC (PcClient). */
    private val pc by lazy { PcClient({ Iris.deviceKey(this) }) }

    // ------------------------------------------------------------------ Iris Companion orb (optional, off by default)
    @Volatile private var companionOrb: com.jarvis.local.companion.ui.CompanionOverlayController? = null

    /** The orb's controller: it only reads this service's state and calls the same paths the card and voice use. */
    private fun companion(): com.jarvis.local.companion.ui.CompanionOverlayController =
        companionOrb ?: synchronized(this) {
            companionOrb ?: com.jarvis.local.companion.ui.CompanionOverlayController(
                this, com.jarvis.local.companion.ui.CompanionSignalHub.shared,
                com.jarvis.local.companion.ui.ServiceBridge(
                    startVoice = { companionTalk() },
                    sendText = { text -> askPhone(text) },
                    stopAll = { cancelRequest() },
                    pausePc = { pcPause() },
                    destination = { text ->
                        com.jarvis.local.companion.ui.DestinationRouter.route(
                            PcRouting.isPcCommand(text), LocalOnly.isOn(this), LocalModel.downloaded(this))
                    },
                    openApp = { feature -> companionOpenApp(feature) },
                    paired = { pc.paired },
                    setMuted = { on -> muted = on; WakeSetting.setOff(filesDir, on); companionSilent(); updateStatus() },
                    answerAgent = { id, decision, question, answer ->
                        // Exactly what the notification buttons send: ActionReceiver (app process) calls /claude/approve.
                        sendBroadcast(Intent(ActionReceiver.ANSWER).setClass(this, ActionReceiver::class.java)
                            .putExtra("id", id).apply {
                                if (decision != null) putExtra("decision", decision)
                                else { putExtra("question", question); putExtra("answer", answer) }
                            })
                    },
                ),
                { config -> com.jarvis.local.companion.ui.CoreAdapters.shortcutSource(this, config) },
                com.jarvis.local.companion.ui.CoreAdapters.updateSource(this),
                com.jarvis.local.companion.ui.CompanionOverlayController.configFile(this),
            ).also { companionOrb = it }
        }

    /** One conversation on the existing microphone loop (the same queue as the Talk action); the reason it can't, or null. */
    private fun companionTalk(): String? = synchronized(talkRequested) {
        val reason = talkBlockedReason()
        if (reason != null) { logIgnoredTalk(reason); reason }
        else if (!talkRequested.compareAndSet(false, true)) { logIgnoredTalk("already queued"); "already listening" }
        else null
    }

    /** The PC's emergency stop (`/control pause`); the PC's own permission check decides. Never resumes. */
    private fun pcPause(): Boolean {
        val key = Iris.deviceKey(this) ?: return false
        return try {
            Iris.call("/control", "POST", JSONObject().put("action", "pause").toString().toByteArray(),
                deviceKey = key, timeoutMs = 6_000).status in 200..299
        } catch (_: Exception) { false }
    }

    /** Opens the Iris app (only from a tap on the orb; the overlay window exempts it from background-start limits). */
    private fun companionOpenApp(feature: String?) {
        try {
            val intent = if (feature == "companion_settings") Intent(this, com.jarvis.local.companion.ui.CompanionSetupActivity::class.java)
            else (feature?.let { com.jarvis.local.companion.FeatureRegistry.get(it) }
                ?.let { com.jarvis.local.companion.FeatureIntents.intentFor(this, it.target) })  // the feature's own tab or screen
                ?: packageManager.getLaunchIntentForPackage(packageName)
            intent?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)?.let { startActivity(it) }
        } catch (error: Exception) { android.util.Log.w("IrisCompanion", "open app failed", error) }
    }

    /** Muted / Battery Saver: the orb shows "Not listening". (The screen being off needs no orb.) */
    private fun companionSilent() {
        com.jarvis.local.companion.ui.CompanionSignalHub.shared.setSilent(ListenPolicy.pauseReason(muted, batterySaver, false, noWakeModel))
    }
    @Volatile private var replyCancelled = false
    @Volatile private var currentPlayer: MediaPlayer? = null
    @Volatile private var currentDone: Object? = null

    // ------------------------------------------------------------------ the phone's own brain (no PC) -------------
    private var tts: android.speech.tts.TextToSpeech? = null
    private val modelJob = java.util.concurrent.atomic.AtomicBoolean(false)
    private val brainBusy = java.util.concurrent.atomic.AtomicBoolean(false)

    /** Answer a request with the phone's brain (PhoneBrain: Claude + phone control), in the card, spoken aloud. */
    private fun askPhone(request: String) {
        if (!brainBusy.compareAndSet(false, true)) {
            overlay.show(status = "Still working on the previous request…", working = true)
            return
        }
        overlay.show(you = request, status = "Thinking on the phone…", reply = "", working = true, fresh = true)
        work("iris-phone-brain") {
            try {
                if (answer(request, cancelGen) != null) overlay.hide(afterMs = 10_000)
            } finally {
                brainBusy.set(false)
            }
        }
    }

    /**
     * Answer one request and speak the reply (blocks until spoken). The user's rule (2026-11-26): only requests
     * about the PC go to the PC; everything else is handled on the phone: the on-phone model first (a direct
     * Android action, offline), then the phone's cloud brain. Null when stopped (Stop / ✕).
     */
    private fun answer(request: String, gen: Int): String? {
        val started = System.currentTimeMillis()
        val toPc = PcRouting.isPcCommand(request)
        android.util.Log.i("IrisWake", "request \"${request.take(80)}\" -> ${if (toPc) "PC" else "phone"}")
        val reply = if (toPc) askPc(request, gen) else {
            var direct: String? = null
            if (LocalModel.downloaded(this)) {
                val decision = LocalModel.get(this).decide(request)
                if (gen != cancelGen) return null
                val clock = decision?.optString("action") in setOf("tell_time", "tell_date")
                if (decision != null && decision.optString("action") != "none" &&
                    !(clock && PcRouting.asksAboutAnotherPlace(request))) {
                    overlay.show(status = "${decision.optString("action").replace('_', ' ')}…", working = true)
                    direct = PhoneActions(this) { summary -> askApproval(summary) }.run(decision)
                }
            }
            // Strict local-only mode: a request the on-phone model didn't handle goes to the PC's local brain, never
            // to the phone's cloud brain (PhoneBrain refuses on its own as well).
            direct ?: if (LocalOnly.sendToPcInstead(LocalOnly.isOn(this), false, false)) askPc(request, gen)
            else PhoneBrain(this, confirm = { summary -> askApproval(summary) },
                progress = { step -> if (gen == cancelGen) overlay.show(status = "$step…", working = true) },
                stopped = { gen != cancelGen }).ask(request)
        } ?: return null
        android.util.Log.i("IrisWake", "reply in ${System.currentTimeMillis() - started} ms (${reply.length} chars): ${reply.take(80)}")
        saveLastAnswer(request, reply)
        if (gen != cancelGen) return null  // Stop / ✕: not shown, not spoken
        overlay.show(you = request, status = "", reply = reply, working = false)
        speakAndWait(reply)
        return reply
    }

    /** A request about the PC: sent to the PC as text (small, quick even over a slow link); its reply is spoken here. */
    private fun askPc(request: String, gen: Int): String? {
        if (!pc.paired) return "This phone isn't paired with your PC yet."
        overlay.show(status = "Asking your PC…", working = true)
        requestInFlight = true
        // While the PC works: its progress, and any Allow / Deny it needs, right in the card (2026-11-26: the
        // phone-first path had no watcher, so approvals never showed and the request just waited).
        val waiting = java.util.concurrent.atomic.AtomicBoolean(true)
        val watcher = work("iris-progress") { watchProgress { waiting.get() && gen == cancelGen } }
        return try {
            pc.ask(request).takeIf { gen == cancelGen }
        } finally {
            waiting.set(false)
            watcher.joinFor(2_000)
            overlay.approval(null)
            requestInFlight = false
        }
    }

    /** Speak with the phone's voice and wait until it's done (or stopped), so listening can continue after. */
    private fun speakAndWait(text: String) {
        val done = java.util.concurrent.CountDownLatch(1)
        speakLocal(text) { done.countDown() }
        done.await(60, java.util.concurrent.TimeUnit.SECONDS)
    }

    /**
     * Hear one request with Android's speech recognition (the microphone is handed over by the caller). Shows the
     * words live in the card. Returns the text, or "" when nothing was said. Must not run on the main thread.
     */
    private fun recognize(timeoutMs: Long = 15_000, quiet: Boolean = false): String =
        recognizeAttempt(timeoutMs, quiet).orEmpty()

    @android.annotation.TargetApi(33)
    private fun recognizeWithPreroll(preroll: List<ShortArray>, quiet: Boolean): String {
        val replay = selectWakeReplayFrames(preroll)
        val pipe = try {
            ParcelFileDescriptor.createPipe()
        } catch (error: java.io.IOException) {
            android.util.Log.w("IrisWake", "could not create speech audio pipe", error)
            return recognize(quiet = quiet)
        }
        val writer = Thread({ writeRecognitionAudio(pipe[1], replay) }, "iris-speech-audio")
        val heard = try {
            writer.start()
            recognizeAttempt(15_000, quiet, pipe[0])
        } finally {
            writer.interrupt()
            try {
                pipe[0].close()
            } finally {
                // The writer releases the microphone before a live-mic retry can start.
                writer.join()
                pipe[1].close()
            }
        }
        return heard ?: recognize(quiet = quiet)
    }

    // A null result requests one retry with the recognizer's own microphone.
    private val WAKE_ONLY = WAKE_ONLY_PHRASE

    private fun recognizeAttempt(
        timeoutMs: Long,
        quiet: Boolean,
        audioSource: ParcelFileDescriptor? = null
    ): String? {
        val done = java.util.concurrent.CountDownLatch(1)
        var heard = ""
        var retryLive = false
        var ready = false
        var gotText = false
        // The on-device recognizer keeps listening after you stop and sends only partial words, never a final result
        // (seen 2026-12-04). So: the latest partial words, and when the last sound/word event was.
        val lastPartial = java.util.concurrent.atomic.AtomicReference("")
        val lastEvent = java.util.concurrent.atomic.AtomicLong(SystemClock.elapsedRealtime())
        val inSpeech = java.util.concurrent.atomic.AtomicBoolean(false)
        val finished = java.util.concurrent.CopyOnWriteArrayList<String>()  // earlier segments of this request
        val segmentText = java.util.concurrent.atomic.AtomicReference("")   // text from onSegmentResults, if any
        var startedAt = 0L
        var recognizer: android.speech.SpeechRecognizer? = null
        val main = android.os.Handler(mainLooper)
        main.post {
            try {
                val active = android.speech.SpeechRecognizer.createSpeechRecognizer(this)
                recognizer = active
                active.apply {
                    setRecognitionListener(object : android.speech.RecognitionListener {
                        override fun onResults(results: android.os.Bundle?) {
                            android.util.Log.i("IrisWake", "recognizer onResults: ${results?.getStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION)?.size}")
                            heard = results?.getStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION)
                                ?.firstOrNull().orEmpty(); done.countDown()
                        }
                        override fun onPartialResults(partial: android.os.Bundle?) {
                            partial?.getStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION)
                                ?.firstOrNull()?.takeIf { it.isNotBlank() }
                                ?.also { gotText = true; lastPartial.set(it.trim()); lastEvent.set(SystemClock.elapsedRealtime()); android.util.Log.i("IrisWake", "recognizer partial: ${it.take(40)}") }
                                ?.let { overlay.show(you = it, status = "Listening…", fresh = quiet) }  // quiet wake: the card appears now
                        }
                        override fun onError(error: Int) {
                            android.util.Log.w("IrisWake", "recognizer onError $error after ${SystemClock.elapsedRealtime() - startedAt} ms (ready=$ready)")
                            retryLive = audioSource != null && SystemClock.elapsedRealtime() - startedAt <= 500 &&
                                (!ready || error == android.speech.SpeechRecognizer.ERROR_CLIENT ||
                                    error == android.speech.SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE)
                            done.countDown()
                        }
                        override fun onSegmentResults(segmentResults: android.os.Bundle) {
                            val text = segmentResults.getStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
                            android.util.Log.i("IrisWake", "recognizer onSegmentResults: \"${text.take(60)}\"")
                            if (text.isNotBlank()) segmentText.set(text.trim())
                        }
                        override fun onEndOfSegmentedSession() { android.util.Log.i("IrisWake", "recognizer onEndOfSegmentedSession") }
                        override fun onRmsChanged(rms: Float) { overlay.level(((rms + 2f) / 12f).coerceIn(0f, 1f)) }
                        override fun onReadyForSpeech(params: android.os.Bundle?) { ready = true; android.util.Log.i("IrisWake", "recognizer ready") }
                        override fun onBeginningOfSpeech() { inSpeech.set(true)
                            lastPartial.getAndSet("").takeIf { it.isNotBlank() && !it.matches(WAKE_ONLY) }?.let { finished.add(it) }; lastEvent.set(SystemClock.elapsedRealtime()); android.util.Log.i("IrisWake", "recognizer: speech began") }
                        override fun onBufferReceived(buffer: ByteArray?) {}
                        override fun onEndOfSpeech() { inSpeech.set(false); lastEvent.set(SystemClock.elapsedRealtime()); android.util.Log.i("IrisWake", "recognizer: speech ended") }
                        override fun onEvent(type: Int, params: android.os.Bundle?) {}
                    })
                    val intent = Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                        .putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                            android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                        .putExtra(android.speech.RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                        .putExtra(android.speech.RecognizerIntent.EXTRA_CALLING_PACKAGE, packageName)
                        // 2026-12-04: the online result never came back to the app (the recognizer heard the words but its
                        // cloud call ended in a gRPC error); the on-device recognizer answers without the network.
                        .putExtra(android.speech.RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                    if (Build.VERSION.SDK_INT >= 33 && audioSource != null) {
                        intent.putExtra(android.speech.RecognizerIntent.EXTRA_AUDIO_SOURCE, audioSource)
                            .putExtra(android.speech.RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
                            .putExtra(android.speech.RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, 1)
                            .putExtra(android.speech.RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, RATE)
                    }
                    startedAt = SystemClock.elapsedRealtime()
                    startListening(intent)
                }
            } catch (error: Exception) {
                android.util.Log.e("IrisWake", "speech recognition unavailable", error); done.countDown()
            }
        }
        return try {
            // Audio handed over through the pipe can leave the recognizer listening but silent (seen 2026-12-04: 15 s,
            // no words, no error). Nothing heard within 6 s -> give up on the pipe and let it use its own microphone.
            val began = SystemClock.elapsedRealtime()
            var result: String? = ""
            while (true) {
                if (done.await(100, java.util.concurrent.TimeUnit.MILLISECONDS)) {
                    result = if (retryLive) null else heard.trim(); break
                }
                val now = SystemClock.elapsedRealtime()
                val words = lastPartial.get()
                if (!inSpeech.get() && words.isNotBlank() && now - lastEvent.get() > 1_400 &&
                    !words.matches(WAKE_ONLY)) {
                    main.post { try { recognizer?.stopListening() } catch (_: Exception) { } }  // asks for the final text
                    done.await(900, java.util.concurrent.TimeUnit.MILLISECONDS)
                    val joined = (finished + (if (done.count == 0L && heard.isNotBlank()) heard else words)).joinToString(" ").trim()
                    android.util.Log.i("IrisWake", "recognizer settled: \"${joined.take(80)}\" (final result ${done.count == 0L})")
                    result = joined; break
                }
                if (audioSource != null && !gotText && now - began > 6_000) {
                    android.util.Log.w("IrisWake", "speech recognizer silent on the audio pipe: retrying with its own microphone")
                    retryLive = true; result = null; break
                }
                if (now - began > timeoutMs) {
                    result = (finished + words.takeUnless { it.matches(WAKE_ONLY) }.orEmpty()).joinToString(" ").trim(); break
                }
            }
            result
        } finally {
            main.post { try { recognizer?.destroy() } catch (_: Exception) { } }
        }
    }

    @SuppressLint("MissingPermission")  // The wake loop already has microphone permission.
    private fun writeRecognitionAudio(output: ParcelFileDescriptor, replay: List<ShortArray>) {
        val worker = Thread.currentThread()
        var recorder: AudioRecord? = null
        try {
            val fd = output.fileDescriptor
            // A provider can leave the read end open without consuming audio.
            android.system.Os.fcntlInt(fd, android.system.OsConstants.F_SETFL, android.system.OsConstants.O_NONBLOCK)
            val encoding = AudioFormat.ENCODING_PCM_16BIT
            val channel = AudioFormat.CHANNEL_IN_MONO
            val bufferSize = AudioRecord.getMinBufferSize(RATE, channel, encoding)
            if (worker.isInterrupted) return
            val mic = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, channel, encoding, max(bufferSize, RATE * 2))
            recorder = mic
            mic.startRecording()  // Capture live audio while the pipe drains the replay.
            val samples = ShortArray(RATE / 10)
            val pcm = ByteArray(samples.size * 2)
            fun write(frame: ShortArray, count: Int) {
                for (i in 0 until count) {
                    val sample = frame[i].toInt()
                    pcm[2 * i] = sample.toByte()
                    pcm[2 * i + 1] = (sample shr 8).toByte()
                }
                var offset = 0
                while (offset < count * 2 && !worker.isInterrupted) {
                    try {
                        offset += android.system.Os.write(fd, pcm, offset, count * 2 - offset)
                    } catch (error: android.system.ErrnoException) {
                        if (error.errno != android.system.OsConstants.EAGAIN) throw error
                        Thread.sleep(5)
                    }
                }
            }
            for (frame in replay) {
                if (worker.isInterrupted) return
                write(frame, frame.size)
            }
            while (!worker.isInterrupted) {
                val count = mic.read(samples, 0, samples.size, AudioRecord.READ_NON_BLOCKING)
                if (count < 0) break
                if (count == 0) Thread.sleep(5) else write(samples, count)
            }
        } catch (_: InterruptedException) {
            // Recognition finished.
        } catch (error: Exception) {
            if (!worker.isInterrupted) android.util.Log.w("IrisWake", "speech audio stopped", error)
        } finally {
            try {
                recorder?.release()
            } finally {
                output.close()
            }
        }
    }

    /**
     * After "Hey Iris" on the phone: hear the request, answer it, then keep the conversation going (no "Hey
     * Iris" needed) until the user is quiet, says "stop", or taps Stop / ✕. Runs on the listening thread while
     * its own microphone is stopped.
     */
    /** Returns whether anything was said after the wake (false = a false wake: nobody spoke). */
    private fun phoneConversation(quietStart: Boolean = false, preroll: List<ShortArray> = emptyList()): Boolean {
        val gen = cancelGen
        var first = true
        var spoke = false
        while (running && gen == cancelGen) {
            if (!first) overlay.show(status = "Listening… (say \"stop\" to finish)", working = true)
            val listening = System.currentTimeMillis()
            val quiet = first && quietStart
            val heard = if (first && preroll.isNotEmpty() && Build.VERSION.SDK_INT >= 33) {
                recognizeWithPreroll(preroll, quiet)
            } else {
                recognize(quiet = quiet)
            }
            if (first && quietStart && heard.isBlank()) {
                android.util.Log.i("IrisWake", "quiet wake: nothing said, nothing shown")
                return false
            }
            android.util.Log.i("IrisWake", "heard in ${System.currentTimeMillis() - listening} ms: \"${heard.take(80)}\"")
            if (gen != cancelGen) return spoke
            if (heard.isBlank()) {
                if (first) overlay.show(status = "Sorry, I didn't catch that.", working = false, hideAfterMs = 2_500)
                else overlay.hide(afterMs = 500)
                return spoke
            }
            spoke = true
            if (PcRouting.isEnd(heard)) { overlay.show(you = heard, status = "Okay.", working = false, hideAfterMs = 1_500); return true }
            overlay.show(you = heard, status = "Thinking…", reply = "", working = true)
            if (answer(heard, gen) == null) return true
            first = false
        }
        return spoke
    }

    /** This build has no usable Hey Iris model (a public build, or the file would not load): no wake listening at all. */
    @Volatile private var noWakeModel = false

    /** "Iris needs your OK" in the card; waits for the tap (no answer in a minute = no). */
    private fun askApproval(summary: String): Boolean {
        val answered = java.util.concurrent.CountDownLatch(1)
        var allowed = false
        overlay.approval(summary) { allow -> allowed = allow; answered.countDown() }
        val tapped = answered.await(60, java.util.concurrent.TimeUnit.SECONDS)
        if (!tapped) overlay.approval(null)
        return tapped && allowed
    }

    /** Speak with the phone's own voice; onDone runs when it finishes, is stopped, or can't speak. */
    private fun speakLocal(text: String, onDone: () -> Unit = {}) {
        val finished = java.util.concurrent.atomic.AtomicBoolean(false)
        val end = { if (finished.compareAndSet(false, true)) { overlay.speaking(false); onDone() } }
        val say = { engine: android.speech.tts.TextToSpeech ->
            overlay.speaking(true)
            engine.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
                override fun onStart(id: String?) {}
                override fun onDone(id: String?) { end() }
                override fun onStop(id: String?, interrupted: Boolean) { end() }
                @Deprecated("Deprecated in Java") override fun onError(id: String?) { end() }
            })
            if (engine.speak(text, android.speech.tts.TextToSpeech.QUEUE_FLUSH, null, "iris-reply")
                != android.speech.tts.TextToSpeech.SUCCESS) end()
        }
        tts?.let { say(it); return }
        var engine: android.speech.tts.TextToSpeech? = null
        engine = android.speech.tts.TextToSpeech(this) { status ->
            if (status == android.speech.tts.TextToSpeech.SUCCESS) engine?.let { tts = it; say(it) } else end()
        }
    }

    /** The last phone-brain exchange, for the app's own screen (it runs in the other process). */
    private fun saveLastAnswer(request: String, reply: String) {
        try {
            java.io.File(filesDir, "phone-brain-last.json").writeText(JSONObject().put("you", request).put("reply", reply)
                .put("at", System.currentTimeMillis()).toString())
        } catch (_: Exception) { }
    }

    /** Stop the spoken answer now (and any part of it still on its way). */
    private fun stopSpeaking() {
        android.util.Log.i("IrisWake", "stop speaking (player " + (currentPlayer != null) + ")")
        replyCancelled = true
        overlay.speaking(false)
        try { currentPlayer?.stop() } catch (_: Exception) { }
        try { tts?.stop() } catch (_: Exception) { }  // the phone brain's voice too
        currentDone?.let { synchronized(it) { it.notifyAll() } }
    }
    // While a spoken request is on the PC: what the status notification shows instead of "listening".
    @Volatile private var progressTitle: String? = null
    @Volatile private var progressText = ""
    private var wakeLock: PowerManager.WakeLock? = null
    private val shownApprovals: MutableSet<String> = java.util.concurrent.ConcurrentHashMap.newKeySet()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        android.util.Log.i("IrisWake", "service start: " + (intent?.action ?: "restarted by Android"))
        if (intent == null) {
            // Restarted by Android after the app was closed (ColorOS kills it when swiped from recents). Android
            // 14+ won't give a background-restarted app the microphone, so say so instead of seeming to listen.
            notifier.stoppedListening(CLOSED_ID)
            stopSelf()
            return START_NOT_STICKY
        }
        if (intent.action == InputShare.STOP) {
            inputShare.stop(intent.getStringExtra("session"))
            if (running) return START_STICKY
            stopSelf(startId)
            return START_NOT_STICKY
        }
        if (intent.action == TALK) {
            synchronized(talkRequested) {
                val reason = talkBlockedReason()
                if (reason != null) logIgnoredTalk(reason)
                else if (!talkRequested.compareAndSet(false, true)) logIgnoredTalk("already queued")
            }
            if (running) return START_STICKY
            stopSelf(startId)
            return START_NOT_STICKY
        }
        getSystemService(NotificationManager::class.java).cancel(CLOSED_ID)
        when (intent.action) {
            STOP -> { stopEverything(); return START_NOT_STICKY }
            CARD_TEST -> {
                overlay.show(you = "${Branding.WAKE_PHRASE}, what's the time?", status = "Thinking…", reply = "",
                    working = true, hideAfterMs = 12_000, fresh = true)
                overlay.speaking(true)
                // Testing: 8 s of soft tone through the reply player, so ✕/Stop can be checked to silence it.
                work("iris-card-test") {
                    replyCancelled = false
                    android.util.Log.i("IrisWake", "card test: playing 8 s")
                    play(testTone(8))
                    android.util.Log.i("IrisWake", "card test: playback ended")
                    overlay.speaking(false)
                }
            }
            MUTE -> { muted = true; WakeSetting.setOff(filesDir, true); companionSilent() }
            UNMUTE -> { muted = false; WakeSetting.setOff(filesDir, false); companionSilent() }
            APP_OPEN -> appOpen = true
            APP_CLOSED -> { appOpen = false; pageMic = false }
            PAGE_MIC_ON -> pageMic = true
            PAGE_MIC_OFF -> pageMic = false
            ASK -> intent.getStringExtra("text")?.takeIf { it.isNotBlank() }?.let { askPhone(it.take(2000)) }
            DOWNLOAD_MODEL -> if (modelJob.compareAndSet(false, true)) work("iris-model-download") {
                try {
                    LocalModel.get(this).reportStatus("downloading")
                    val result = LocalModel.get(this).download()
                    LocalModel.get(this).reportStatus(if (result == "ready") "ready" else "error", result)
                } finally { modelJob.set(false) }
            }
        }
        createChannels()
        if (!running) {
            val power = getSystemService(PowerManager::class.java)
            batterySaver = power.isPowerSaveMode
            screenOff = !power.isInteractive
            charging = getSystemService(android.os.BatteryManager::class.java).isCharging
        }
        ServiceCompat.startForeground(this, Notifier.STATUS_ID, statusNotification(),
            if (Build.VERSION.SDK_INT >= 30) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0)
        if (!running) {
            running = true
            noWakeModel = !HeyIrisModel.present(this)
            muted = WakeSetting.isOff(filesDir)   // the Settings switch (or the notification's Mute) survives a restart
            if (noWakeModel) android.util.Log.w("IrisWake", "no Hey Iris wake model in this build: voice wake is off, Talk works")
            if (noWakeModel) updateStatus()
            wakeLock = (getSystemService(Context.POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Iris::listening")
                .apply { setReferenceCounted(false); acquire() }
            androidx.core.content.ContextCompat.registerReceiver(this, powerSaveReceiver,
                android.content.IntentFilter().apply {
                    addAction(PowerManager.ACTION_POWER_SAVE_MODE_CHANGED)
                    addAction(Intent.ACTION_SCREEN_OFF); addAction(Intent.ACTION_SCREEN_ON)
                    addAction(Intent.ACTION_POWER_CONNECTED); addAction(Intent.ACTION_POWER_DISCONNECTED)
                },
                androidx.core.content.ContextCompat.RECEIVER_NOT_EXPORTED)
            powerSaveReceiverRegistered = true
            androidx.core.content.ContextCompat.registerReceiver(this, pcChangedReceiver,
                android.content.IntentFilter(PcSwitch.CHANGED), androidx.core.content.ContextCompat.RECEIVER_NOT_EXPORTED)
            pcChangedRegistered = true
            refreshBatterySaver()
            applyAwake()
            companion().start()  // the optional orb: listens for its own settings; draws nothing unless enabled and allowed
            companionSilent()
            work("iris-events") { eventsLoop() }
            // The on-phone model is not loaded here: it takes about 2 GB, so the first command loads it (LocalModel, OnDemand).
            // My Devices on the PC (Iris Connect C1): battery, model, Android version, network; every 10 minutes.
            work("iris-device-status") {
                while (running) {
                    DeviceStatus.send(this)
                    Thread.sleep(10 * 60_000L)
                }
            }
            // Iris Connect C2: home-network details and this phone's key state every 30 minutes; when the known
            // home address stops answering, look for the PC on the Wi-Fi (checked every minute, at most every 5).
            Iris.appContext = applicationContext
            LanClient.load(this)
            SelfHeal.watchNetwork(this)                 // re-check the route when the Wi-Fi or a VPN comes or goes
            SelfHeal.request(this, "service started")  // and now: the saved route may have gone stale while stopped
            try { Calls.watchState(this) } catch (_: Exception) { }  // C10: ringing/in call/idle to the PC (switch on)
            work("iris-connect") {
                var lastSync = 0L
                var lastSearch = 0L
                var lastProbe = 0L
                while (running) {
                    val now = System.currentTimeMillis()
                    if (now - lastSync > 30 * 60_000L) {
                        lastSync = now
                        try { ConnectSync.refresh(this) } catch (error: Exception) {
                            android.util.Log.w("Iris", "connect sync failed", error)
                            lastSync = now - 25 * 60_000L
                        }
                    }
                    if (LanClient.isDown() && now - lastSearch > 5 * 60_000L) {
                        lastSearch = now
                        try { ConnectSync.discover(this) } catch (_: Exception) {}
                    }
                    if (!LanClient.isDown() && (!LanClient.isVerified() || now - lastProbe > 10 * 60_000L)) {
                        lastProbe = now
                        try { ConnectSync.probe(this) } catch (_: Exception) {}
                    }
                    Thread.sleep(60_000L)
                }
            }
        }
        // (Re)start listening when it isn't running: after Android blocked the microphone, opening the app (or
        // tapping the "can't hear you" notification) brings it back.
        if (listenJob?.isActive != true) {
            micBlocked = false
            listenJob = work("iris-listen") { listenSafely() }
        }
        if (running) companion().sync()  // re-check the overlay permission and the saved choice on every start command
        updateStatus()
        return START_STICKY
    }

    private fun refreshBatterySaver() {
        val enabled = getSystemService(PowerManager::class.java).isPowerSaveMode
        if (batterySaver != enabled) {
            batterySaver = enabled
            companionSilent()
            updateStatus()
        }
    }

    /** Something is in progress that must keep the phone awake even with the screen off. */
    private fun busy(): Boolean {
        val mode = getSystemService(android.media.AudioManager::class.java)?.mode
        return pageMic || phoneConversationActive || woke || speaking || brainBusy.get() ||
            System.currentTimeMillis() < followUpUntil ||
            mode == android.media.AudioManager.MODE_IN_COMMUNICATION || mode == android.media.AudioManager.MODE_IN_CALL
    }

    /** Charging right now, from the battery's own status: the plug broadcasts weren't reliable on the owner's phone
     *  (ColorOS), and the service may have started while charging. Only read with the screen off. */
    private fun chargingNow(): Boolean {
        val status = registerReceiver(null, android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        charging = (status?.getIntExtra(android.os.BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0
        return charging
    }

    /** Screen off, not charging, nothing in progress. Cheap when the screen is on; otherwise decided at most once a
     *  second (each check asks Android for the battery and audio state: per 100 ms chunk was ~20 calls a second). */
    @Volatile private var asleepAt = 0L
    @Volatile private var asleepNow = false
    private fun asleep(): Boolean {
        if (!screenOff) return false
        val now = SystemClock.elapsedRealtime()
        if (now - asleepAt >= 1_000L) {
            asleepNow = ListenPolicy.asleep(screenOff = true, charging = chargingNow(), busy = busy())
            asleepAt = now
        }
        return asleepNow
    }

    /** Hold the listening wake lock unless the phone may sleep (screen off, not charging, nothing in progress). */
    @Synchronized private fun applyAwake() {
        val lock = wakeLock ?: return
        if (!running) return
        // No wake model: nothing is listening, so only a conversation in progress keeps the phone awake.
        val hold = if (noWakeModel) busy() else !screenOff || ListenPolicy.holdAwake(screenOff, chargingNow(), busy())
        // Warning level: the owner's phone (ColorOS) hides apps' info logs, and these show what was decided and why.
        if (hold && !lock.isHeld) {
            lock.acquire()
            android.util.Log.w("IrisWake", "awake: listening (screenOff=$screenOff charging=$charging busy=${busy()})")
        } else if (!hold && lock.isHeld) {
            lock.release()
            android.util.Log.w("IrisWake", "asleep: screen off on battery, listening paused")
        }
    }

    private fun unregisterPowerSaveReceiver() {
        if (!powerSaveReceiverRegistered) return
        unregisterReceiver(powerSaveReceiver)
        powerSaveReceiverRegistered = false
    }

    private fun stopEverything() {
        overlay.hide()
        companionOrb?.release(); companionOrb = null
        running = false
        unregisterPowerSaveReceiver()
        inputShare.stop()
        wakeLock?.let { if (it.isHeld) it.release() }
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    @Volatile private var pcChangedRegistered = false

    /** The window switched this phone to another PC (PcSwitch): questions, input and routes of the last one end here too. */
    private val pcChangedReceiver = object : android.content.BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            forgetPcQuestions()
            LanClient.load(this@JarvisService)
            RouteMemory.reset()
            work("iris-pc-changed") {
                endFeedInput()
                SelfHeal.request(this@JarvisService, "another PC", force = true)
                DeviceStatus.send(this@JarvisService)
            }
        }
    }

    private fun forgetPcQuestions() {
        val manager = getSystemService(NotificationManager::class.java)
        shownApprovals.forEach { manager.cancel(it.hashCode()); shownApprovals.remove(it) }
        com.jarvis.local.companion.ui.CompanionSignalHub.shared.onAgentApprovals(emptyList())
    }

    override fun onDestroy() {
        if (pcChangedRegistered) { pcChangedRegistered = false; try { unregisterReceiver(pcChangedReceiver) } catch (_: Exception) { } }
        companionOrb?.release(); companionOrb = null
        running = false  // the loops check this between reads; then every job in the scope is cancelled
        unregisterPowerSaveReceiver()
        inputShare.stop()
        wakeLock?.let { if (it.isHeld) it.release() }
        scope.cancel()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ listening ---------------------------------

    @Volatile private var listenJob: Job? = null
    @Volatile private var micBlocked = false
    @Volatile private var micLoopReady = false
    @Volatile private var phoneConversationActive = false
    @Volatile private var woke = false  // The PC-backed wake path is recording a request.
    private val talkRequested = java.util.concurrent.atomic.AtomicBoolean(false)

    private fun talkBlockedReason(): String? = when {
        !running || micBlocked -> "microphone loop unavailable"
        muted -> "microphone muted"
        // In Battery Saver, or with no wake model, the loop is stopped (no recorder); a Talk tap starts it for that one conversation.
        !micLoopReady && !batterySaver && !noWakeModel -> "microphone loop unavailable"
        pageMic -> "page is using the microphone"
        phoneConversationActive || woke || speaking || brainBusy.get() ||
            System.currentTimeMillis() < followUpUntil -> "conversation active"
        else -> null
    }

    private fun logIgnoredTalk(reason: String) {
        android.util.Log.i("IrisWake", "talk ignored: $reason")
    }

    /** listenLoop, but a failure ends in a visible "can't hear you" notification instead of silence. */
    private fun listenSafely() {
        try {
            while (running && !micBlocked) {
                // Muted, Battery Saver, or the screen off on battery: no recorder and no wake model at all (battery,
                // 2026-12-01). listenLoop returns when such a pause starts (releasing its recorder) and a fresh one is
                // opened when it ends: restarting the same recorder gave pure silence on the emulator, which reads as
                // "blocked by Android". While asleep the wake lock is released too, so this wait costs nothing.
                applyAwake()
                val reason = ListenPolicy.pauseReason(muted, batterySaver, asleep(), noWakeModel)
                if (reason != null && !(ListenPolicy.talkOverridesPause(reason) && talkRequested.get())) {
                    Thread.sleep(300)
                    continue
                }
                listenLoop()
            }
        } catch (error: Throwable) {
            android.util.Log.e("IrisWake", "listening stopped", error)
            micBlocked = true
        }
        if (running && micBlocked) updateStatus()
    }

    @SuppressLint("MissingPermission")  // MainActivity starts this service only after the microphone is granted
    private fun listenLoop() {
        val minBuffer = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        // VOICE_COMMUNICATION: the phone's call processing (gain control, noise and echo suppression), like Chrome's.
        // Raw VOICE_RECOGNITION audio was quieter and didn't match the voiceprint taught in the browser (2026-11-24).
        // Phone-first: plain speech-recognition audio for the wake model (call processing lowered the user's "Hey
        // Jarvis" scores to 0.12-0.23 on 2026-11-26; the voiceprint that needed it runs only on the PC path).
        val source = if (PHONE_FIRST) MediaRecorder.AudioSource.VOICE_RECOGNITION else MediaRecorder.AudioSource.VOICE_COMMUNICATION
        val recorder = AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, max(minBuffer, RATE))
        if (!PHONE_FIRST) {
            if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(recorder.audioSessionId)?.enabled = true
            if (AutomaticGainControl.isAvailable()) AutomaticGainControl.create(recorder.audioSessionId)?.enabled = true
        }
        if (recorder.state != AudioRecord.STATE_INITIALIZED) {
            android.util.Log.e("IrisWake", "microphone unavailable (state " + recorder.state + ")")
            recorder.release(); micBlocked = true; return
        }
        val chunk = ShortArray(1600)  // 100 ms
        val gate = SoundGate()  // loudness, the room's level, speech/pause counters, blocked-mic detection (3.8)
        // No Hey Iris model (a public build) or one that will not load: no wake detector and, below, no listening;
        // a Talk tap still gets its conversation. Never the old PC-decides-alone fallback, and no retry loop.
        var detector = if (noWakeModel) null else try { WakeDetector(this) } catch (error: Throwable) {
            android.util.Log.e("IrisWake", "Hey Iris wake model unavailable", error)
            noWakeModel = true; companionSilent(); updateStatus(); null
        }
        android.util.Log.i("IrisWake", "on-phone wake word " + (if (detector != null) "ready" else "off"))
        val preroll = ArrayDeque<ShortArray>()
        val sentence = ArrayList<ShortArray>()
        var wakeHint = 0f            // best on-phone wake score in this sentence
        var wokeAt = 0L
        var voicedAfterWake = 0
        var lastPreview = 0L
        var paused = false
        var cooldownUntil = 0L
        var quietHintAt = 0L         // a half-heard "Hey Iris" (WAKE_ASK <= score < WAKE_SHOW)
        var lastHintCheck = 0L       // its PC checks: at most one per 1.5 s (not counted per sentence)
        var hintPeak = 0f            // its best score, sent to the PC with the check
        val wake = WakeDecision()    // phone-first: has "Hey Iris" been heard (both checks)?
        var lastLoud = 0L            // the last loud 100 ms, and the second check's last reset (WakeDecision.refreshDue)
        var confirmRefreshed = System.currentTimeMillis()
        var checks = 0               // PC wake checks asked for this sentence
        var voicedAtCheck = 0
        fun clear() {
            gate.reset(); sentence.clear()
            wakeHint = 0f; woke = false; voicedAfterWake = 0
            checks = 0; voicedAtCheck = 0; sentenceId.incrementAndGet(); pcWake.set(0)
        }
        fun runPhoneWake(quiet: Boolean, manual: Boolean = false): Boolean {
            synchronized(talkRequested) {
                if (manual) {
                    if (!talkRequested.getAndSet(false)) return false
                    val reason = talkBlockedReason()
                    if (reason != null) {
                        logIgnoredTalk(reason)
                        return false
                    }
                } else if (talkRequested.getAndSet(false)) {
                    logIgnoredTalk("conversation active")
                }
                phoneConversationActive = true
            }
            try {
                if (!quiet) onWake(keepWords = false)
                recorder.stop()  // the microphone goes to speech recognition
                val trigger = if (manual) emptyList() else preroll.toList()
                try {
                    phoneConversation(quiet, trigger)
                } catch (error: Exception) {
                    android.util.Log.e("IrisWake", "conversation failed", error)
                    overlay.show(status = "Something went wrong.", working = false, hideAfterMs = 3_000)
                }
                detector?.reset(); clear(); preroll.clear()
                if (manual) wake.reset()
                cooldownUntil = System.currentTimeMillis() + HeyIrisModel.COOLDOWN_MS
                progressTitle = null; updateStatus()
                return true
            } finally {
                phoneConversationActive = false
            }
        }
        recorder.startRecording()
        micLoopReady = recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING
        try {
            while (running) {
                // "Hey Iris" works with the window open too; only the window's own call takes the microphone.
                if (pageMic) {  // the window's call has the microphone
                    if (talkRequested.getAndSet(false)) logIgnoredTalk("microphone in use by the page")
                    if (recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING) recorder.stop()
                    clear(); preroll.clear(); paused = true
                    Thread.sleep(200)
                    continue
                }
                // Muted or Battery Saver (2026-12-01): a Talk tap in Battery Saver still gets its conversation; then
                // return, so the recorder and the wake model are released (listenSafely waits for the pause to end).
                val pauseReason = ListenPolicy.pauseReason(muted, batterySaver, asleep(), noWakeModel)
                if (pauseReason != null) {
                    if (ListenPolicy.talkOverridesPause(pauseReason) && talkRequested.get() &&
                        runPhoneWake(quiet = false, manual = true)) continue
                    return
                }
                if (recorder.recordingState != AudioRecord.RECORDSTATE_RECORDING) recorder.startRecording()
                val read = recorder.read(chunk, 0, chunk.size)
                if (read < 0) { android.util.Log.e("IrisWake", "microphone read error $read"); micBlocked = true; break }
                if (read == 0) continue
                if (ListenPolicy.pauseReason(muted, batterySaver, asleep(), noWakeModel) != null) continue
                if (gate.blocked(chunk, read) && !pageMic) {  // 10 s of exact zeros: the microphone is blocked, not quiet
                    android.util.Log.e("IrisWake", "microphone gives only silence: blocked by Android")
                    micBlocked = true; break
                }
                if (talkRequested.get() && runPhoneWake(quiet = false, manual = true)) continue
                if (speaking) {  // paused while the assistant is talking
                    clear(); preroll.clear(); paused = true
                    continue
                }
                if (paused) { detector?.reset(); paused = false }
                val frame = chunk.copyOf(read)
                val now = System.currentTimeMillis()
                if (abortListening.getAndSet(false) && (woke || gate.recording)) {
                    // Stop / ✕ while the request was still being said: drop it, nothing goes to the PC.
                    previewOn = false; clear(); cooldownUntil = now + 1_500
                    progressTitle = null; updateStatus()
                }
                val score = try { detector?.accept(frame) ?: 0f } catch (_: Throwable) { 0f }
                // The room's background level, learnt while nobody talks: start only well above it (SoundGate).
                val heard = gate.level(frame)
                val rms = heard.rms
                val loud = heard.loud
                if (loud) lastLoud = now
                if (WakeDecision.refreshDue(now, lastLoud, confirmRefreshed, woke || gate.recording)) {
                    detector?.refreshConfirm(); confirmRefreshed = now
                }
                if (woke) overlay.level((rms / max(0.06, heard.floorBefore * 6)).toFloat())
                if (heard.started) { sentence.clear(); sentence.addAll(preroll) }
                val wakeAt = PHONE_WAKE
                if (PHONE_FIRST && detector != null) {
                    // The user's rule (2026-11-26): the phone hears "Hey Iris" and the request itself; only PC
                    // requests reach the PC (its wake checks timed out over a slow Tailscale relay).
                    if (score >= 0.005f) android.util.Log.i("IrisWake", "score $score second ${detector.confirmPeak()} now ${detector.confirmLast()}")
                    preroll.addLast(frame); while (preroll.size > 20) preroll.removeFirst()  // the last 2 s
                    // One check (WakeDecision, CONFIRM_ALONE): the Hey Iris model at HeyIrisModel.THRESHOLD over the last
                    // 2 s, then the cooldown. There is no first check and no personal model any more.
                    val second = detector?.confirmPeak() ?: 0f
                    val decided = wake.step(score, second, now, wakeAt, false, true, cooldownUntil)
                    if (decided.vetoed) android.util.Log.i("IrisWake", "not woken: second check $second")
                    if (decided.woke) {
                        val quiet = decided.quiet
                        android.util.Log.i("IrisWake", "wake (phone${if (quiet) ", quiet" else ""}): $score")
                        runPhoneWake(quiet)
                    }
                    continue
                }
                if (score > wakeHint) wakeHint = score
                // Said softly (phone on the table): the model half-hears it, the loudness gate never opens.
                if (!woke && score >= WAKE_ASK && score < WAKE_SHOW && now > cooldownUntil) {
                    quietHintAt = now; if (score > hintPeak) hintPeak = score
                }
                if (score >= 0.005f) android.util.Log.i("IrisWake", "score " + score)
                // The PC heard "Iris" in the first words (see checkWake): the same as an on-phone detection.
                val pcSaid = pcWake.getAndSet(0)  // -1 not the user's voice, 0 nothing, 1 "Hey Iris", 2 + request
                if (pcSaid == -1 && woke) {  // the phone heard "Hey Iris", but in someone else's voice
                    android.util.Log.i("IrisWake", "not a wake (other voice, or no \"Iris\" in the words): card closed")
                    previewOn = false; overlay.hide(); clear(); cooldownUntil = now + 1_500
                    progressTitle = null; updateStatus()
                    continue
                }
                if (!woke && (score >= WAKE_SHOW || pcSaid > 0) && now > cooldownUntil) {
                    // Like Gemini: respond the moment the wake word ends, then listen for the request.
                    woke = true; wokeAt = now; gate.resetQuiet()
                    // The request may already be said ("Hey Iris, what's the time" before the PC answered).
                    voicedAfterWake = if (pcSaid == 2) 300 else 0
                    if (gate.startRecording()) { sentence.clear(); sentence.addAll(preroll) }
                    onWake(keepWords = pcSaid > 0)
                    // Woken by the phone's own detector: ask the PC whose voice it was (~0.4 s); not the user's
                    // closes the card again (pcWake = -1). A PC-confirmed wake was already checked.
                    // A clear detection (>= WAKE_SURE) is trusted for the name: the clip ends right at "Iris",
                    // which the PC often hears only as "Hey" ("Hey, John"); then only a different voice closes it.
                    if (pcSaid == 0) checkWake((sentence + frame).toList(), sentenceId.get(), confirming = true,
                                               sure = wakeHint >= WAKE_SURE)
                }
                if (!woke && gate.recording && gate.voicedMs >= 200 && now < followUpUntil) {
                    // In a conversation (just after an answer): this speech is the next request, like Gemini.
                    woke = true; wokeAt = now - 300; gate.resetQuiet(); voicedAfterWake = gate.voicedMs
                    onWake(keepWords = false, chime = false)
                }
                if (gate.recording) sentence.add(frame)
                else { preroll.addLast(frame); while (preroll.size > 15) preroll.removeFirst() }  // 1.5 s
                if (woke) {
                    if (loud && now - wokeAt > 300) voicedAfterWake += 100
                    if (voicedAfterWake > 0 && now - lastPreview > 1_000) { lastPreview = now; preview(sentence.toList()) }
                    // The request must start soon after "Hey Iris": a later voice is more likely the room or TV.
                    if (voicedAfterWake < 300 && now - wokeAt > REQUEST_START_MS) {
                        previewOn = false; overlay.hide(); clear(); cooldownUntil = now + 1_000
                        progressTitle = null; updateStatus()
                    } else if ((voicedAfterWake >= 300 && gate.quietMs >= 800) || sentence.size >= 150) {
                        val audio = sentence.toList()
                        val hint = wakeHint
                        clear(); cooldownUntil = System.currentTimeMillis() + 1_500
                        send(audio, hint, phoneWoke = true)
                    }
                } else if (gate.recording) {
                    // Ask the PC whether the first words are "Hey Iris": after ~0.5 s and ~1.2 s of speech, and
                    // when a phrase ends (the pause after "Hey Iris"). Answers come back in ~0.3-0.5 s.
                    val phraseEnded = gate.quietMs == 300 && gate.voicedMs > voicedAtCheck
                    if (checks < 4 && now >= followUpUntil &&
                        ((gate.voicedMs >= 500 && checks == 0) || (gate.voicedMs >= 1200 && checks == 1) || phraseEnded)) {
                        checks++; voicedAtCheck = gate.voicedMs
                        checkWake(sentence.toList(), sentenceId.get())
                    }
                    if (gate.quietMs >= 1000 || sentence.size >= 120) {  // a pause, or 12 s
                        // Not for Iris: background talk and TV stay on the phone. Only the follow-up after a
                        // bare "Hey Iris" ("Yes?") is sent without the name.
                        if (gate.voicedMs >= 350 && now < followUpUntil) send(sentence.toList(), wakeHint, phoneWoke = false)
                        clear()
                    }
                }
                if (!woke && quietHintAt > 0 && now - quietHintAt >= 300) {
                    // Half-heard (soft, or the model unsure) and the name has ended: let the PC check the words.
                    quietHintAt = 0L
                    val peak = hintPeak; hintPeak = 0f
                    if (now - lastHintCheck >= 1_500) {
                        lastHintCheck = now
                        android.util.Log.i("IrisWake", "half-heard ($peak): asking the PC")
                        // The words so far, or (not recording: said softly) the last 1.5 s.
                        val audio = if (gate.recording) sentence.toList() else preroll.toList()
                        checkWake(audio, sentenceId.get(), hint = peak)
                    }
                }
            }
        } finally {
            synchronized(talkRequested) {
                micLoopReady = false
                if (talkRequested.getAndSet(false)) logIgnoredTalk("microphone loop stopped")
            }
            woke = false
            detector?.close()
            recorder.stop()
            recorder.release()
        }
    }

    @Volatile private var followUpUntil = 0L
    private val sentenceId = java.util.concurrent.atomic.AtomicInteger(0)
    private val pcWake = java.util.concurrent.atomic.AtomicInteger(0)
    private val checkBusy = java.util.concurrent.atomic.AtomicBoolean(false)
    private val hintBusy = java.util.concurrent.atomic.AtomicBoolean(false)

    /** Ask the PC (Whisper, ~0.3 s) whether this speech starts with "Hey Iris"; a yes opens the card. */
    /** confirming = the phone already opened the card: close it again if the PC hears no "Iris" in the words. */
    /** hint = the phone's own score for a half-heard "Hey Iris": these checks have their own slot (they were
     *  dropped while a routine check ran), and the PC weighs the score with its own model's. */
    private fun checkWake(frames: List<ShortArray>, id: Int, confirming: Boolean = false, sure: Boolean = false,
                          hint: Float = 0f) {
        val key = Iris.deviceKey(this) ?: return
        val busy = if (hint > 0f) hintBusy else checkBusy
        if (!busy.compareAndSet(false, true)) { android.util.Log.i("IrisWake", "pc check skipped: one is running"); return }
        val asked = System.currentTimeMillis()
        work("iris-wake-check") {
            try {
                val path = if (hint > 0f) "/turn/preview?hint=" + String.format(java.util.Locale.US, "%.3f", hint)
                           else "/turn/preview"
                val reply = Iris.call(path, "POST", pcm(frames), "application/octet-stream",
                    deviceKey = key, timeoutMs = 4_000)
                val stale = sentenceId.get() != id
                if (reply.status == 200 && stale && !confirming) {
                    // "Hey Iris" then a pause ends the sentence before the PC answers: a yes still counts
                    // shortly after (as a bare "Hey Iris": the card opens and waits for the request).
                    val result = JSONObject(reply.body)
                    android.util.Log.i("IrisWake", "pc check (late): wake=" + result.optBoolean("wake") + " " + result.optString("text"))
                    if (result.optBoolean("wake") && result.optBoolean("voice", true) &&
                        System.currentTimeMillis() - asked < 3_000) pcWake.set(1)
                } else if (reply.status != 200 || stale) {
                    android.util.Log.i("IrisWake", "pc check unused: status " + reply.status + ", newer sentence " + stale)
                }
                if (reply.status == 200 && !stale) {
                    val result = JSONObject(reply.body)
                    android.util.Log.i("IrisWake", "pc check: wake=" + result.optBoolean("wake") + " voice=" +
                        result.optBoolean("voice", true) + " " + result.optString("voice_score") + " " + result.optString("text"))
                    if (!result.optBoolean("voice", true) || (confirming && !sure && !result.optBoolean("wake"))) {
                        pcWake.set(-1)  // not the user's voice, or the wake name is not in the words: close the card
                    } else if (result.optBoolean("wake")) {
                        val words = result.optString("text")
                        pcWake.set(if (words.isBlank()) 1 else 2)
                        if (words.isNotBlank() ) overlay.show(you = words, status = "Listening…")
                    }
                }
            } catch (error: Exception) {
                android.util.Log.i("IrisWake", "pc check failed: " + error.javaClass.simpleName)
            } finally {
                busy.set(false)
            }
        }
    }
    private val previewBusy = java.util.concurrent.atomic.AtomicBoolean(false)
    @Volatile private var previewOn = false

    private fun onWake(keepWords: Boolean, chime: Boolean = true) {
        android.util.Log.i("IrisWake", "wake: card allowed=" + overlay.allowed())
        previewOn = true
        if (chime) try {
            android.media.ToneGenerator(android.media.AudioManager.STREAM_NOTIFICATION, 70)
                .startTone(android.media.ToneGenerator.TONE_PROP_ACK, 120)
        } catch (_: Exception) { }
        overlay.show(you = if (keepWords) null else "", status = "Listening…", reply = "", working = true, fresh = true)
        progressTitle = "${Branding.ASSISTANT} is listening"; progressText = "Go ahead…"; updateStatus()
    }

    /** Words so far, shown in the card while you're still talking (speech recognition only, no answer). */
    private fun preview(frames: List<ShortArray>) {
        val key = Iris.deviceKey(this) ?: return
        if (!previewBusy.compareAndSet(false, true)) return
        work("iris-preview") {
            try {
                val reply = Iris.call("/turn/preview", "POST", pcm(frames), "application/octet-stream",
                    deviceKey = key, timeoutMs = 5_000)
                if (reply.status == 200 && previewOn) {
                    val words = JSONObject(reply.body).optString("text")
                    if (words.isNotBlank()) overlay.show(you = words, status = "Listening…")
                }
            } catch (_: Exception) {
            } finally {
                previewBusy.set(false)
            }
        }
    }

    private fun testTone(seconds: Int): ByteArray {
        val rate = 16_000
        val samples = rate * seconds
        val out = java.io.ByteArrayOutputStream()
        fun int(v: Int) { out.write(v and 0xFF); out.write((v shr 8) and 0xFF); out.write((v shr 16) and 0xFF); out.write((v shr 24) and 0xFF) }
        fun short(v: Int) { out.write(v and 0xFF); out.write((v shr 8) and 0xFF) }
        out.write("RIFF".toByteArray()); int(36 + samples * 2); out.write("WAVEfmt ".toByteArray()); int(16); short(1); short(1)
        int(rate); int(rate * 2); short(2); short(16); out.write("data".toByteArray()); int(samples * 2)
        for (i in 0 until samples) short((3000 * kotlin.math.sin(2 * Math.PI * 440 * i / rate)).toInt())
        return out.toByteArray()
    }

    private fun pcm(frames: List<ShortArray>): ByteArray {
        val out = ByteArrayOutputStream()
        for (frame in frames) for (sample in frame) {
            out.write(sample.toInt() and 0xFF); out.write((sample.toInt() shr 8) and 0xFF)  // 16-bit little endian
        }
        return out.toByteArray()
    }

    private fun send(frames: List<ShortArray>, wakeScore: Float, phoneWoke: Boolean) {
        val key = Iris.deviceKey(this) ?: return
        previewOn = false
        if (phoneWoke ) overlay.show(status = "Understanding…", working = true)
        speaking = true  // don't record while the PC thinks and answers (no echo, no double turns)
        replyCancelled = false
        val gen = cancelGen
        requestInFlight = true
        val waiting = java.util.concurrent.atomic.AtomicBoolean(true)
        val watcher = work("iris-progress") { watchProgress { waiting.get() } }
        var listenAgain = false
        try {
            val url = "/turn?lang=auto&wake=1&source=app&phone_wake=" +
                String.format(java.util.Locale.US, "%.3f", wakeScore) + (if (phoneWoke) "&phone_woke=1" else "")
            val reply = Iris.call(url, "POST", pcm(frames), "application/octet-stream", deviceKey = key, timeoutMs = 180_000)
            waiting.set(false)
            requestInFlight = false
            if (gen != cancelGen) {  // stopped while the PC worked: its answer is neither shown nor spoken
                android.util.Log.i("IrisWake", "answer dropped: stopped by you")
                return
            }
            if (reply.status != 200) {
                if (overlay.visible) overlay.show(status = "Couldn't reach ${Branding.ASSISTANT} on the PC.", working = false, hideAfterMs = 4_000)
                return
            }
            val result = JSONObject(reply.body)
            val text = result.optString("reply")
            val heard = result.optString("heard")
            if (text.isNotBlank()) {
                lastReply = text; lastHeard = heard
                progressTitle = "${Branding.ASSISTANT}: ${text.take(60)}"; progressText = if (heard.isBlank()) "" else "You: $heard"
                updateStatus()
                // Keep the conversation going unless the user ended it ("stop", "that's all", "bye", ...).
                listenAgain = !result.optBoolean("end_conversation")
                if (!listenAgain) followUpUntil = 0L
                overlay.show(you = heard, status = "", reply = text, working = false)
            }
            if (result.optString("ignored") == "not your voice") {
                // Someone else (or the TV): ignore it quietly; in a conversation, keep listening for the user.
                if (System.currentTimeMillis() < followUpUntil + 2_000) {
                    followUpUntil = System.currentTimeMillis() + CONVERSATION_MS
                    overlay.show(status = "Listening… (say \"stop\" to finish)", working = true, hideAfterMs = CONVERSATION_MS)
                } else overlay.hide()
            } else if (text.isBlank() && phoneWoke) {  // keep listening briefly: they'll probably say it again
                followUpUntil = System.currentTimeMillis() + CONVERSATION_MS
                overlay.show(status = "Sorry, I didn't catch that. Go ahead…", working = true,
                    hideAfterMs = CONVERSATION_MS)
            }
            val audio = result.optString("audio")
            val moreToken = result.optString("more_audio")
            // The rest of a long answer is made on the PC while the first sentence plays: fetch it meanwhile.
            var more: ByteArray? = null
            val fetcher = if (moreToken.isBlank()) null else work("iris-more-audio") {
                try {
                    val rest = Iris.call("/turn/audio?token=$moreToken", deviceKey = key, timeoutMs = 95_000)
                    if (rest.status == 200) JSONObject(rest.body).optString("audio").takeIf { it.isNotBlank() }
                        ?.let { more = Base64.decode(it, Base64.DEFAULT) }
                } catch (_: Exception) { }
            }
            if (!replyCancelled && audio.isNotBlank()) {
                overlay.speaking(true)
                play(Base64.decode(audio, Base64.DEFAULT))
            }
            if (!replyCancelled) fetcher?.joinFor(95_000)
            if (!replyCancelled) more?.let { play(it) }
            overlay.speaking(false)
            if (replyCancelled) return  // stopped or closed: no follow-up listening
            if (text.isNotBlank()) {
                // Like Gemini's continued conversation: after each answer, keep listening for the next request
                // (no "Hey Iris" needed) until the user says "stop"/"that's all", stays quiet, or taps ✕.
                if (listenAgain) {
                    followUpUntil = System.currentTimeMillis() + CONVERSATION_MS  // counted from when the answer ends
                    overlay.show(status = "Listening… (say \"stop\" to finish)", working = true,
                        hideAfterMs = CONVERSATION_MS)
                } else overlay.hide(afterMs = 2_500)
            }
        } catch (_: Exception) {
            // PC unreachable (Tailscale off, PC asleep): just keep listening
            if (overlay.visible) overlay.hide()
        } finally {
            waiting.set(false)
            requestInFlight = false
            watcher.joinFor(2_000)
            overlay.approval(null)
            progressTitle = null
            updateStatus()
            speaking = false
        }
    }

    /**
     * While the PC works on what was said, show its progress (from /live): in the status notification, and in the
     * on-screen card once the PC has confirmed the words were for Iris (so noise and TV never pop it up).
     */
    private fun watchProgress(waiting: () -> Boolean) {
        var shown: PcClient.Card? = null
        var asked = ""  // the approval shown in the card (its id)
        while (waiting()) {
            val live = pc.live()
            if (live != null && waiting()) {
                // An action needs your OK: ask right in the card (Allow / Deny), not only in the app.
                if (live.approvalId.isNotBlank() && live.approvalId != asked) {
                    val id = live.approvalId
                    asked = id
                    progressTitle = "${Branding.ASSISTANT} needs your OK"; progressText = live.approvalSummary.take(80)
                    updateStatus()
                    try {
                        android.media.ToneGenerator(android.media.AudioManager.STREAM_NOTIFICATION, 80)
                            .startTone(android.media.ToneGenerator.TONE_PROP_BEEP2, 200)
                    } catch (_: Exception) { }
                    overlay.show(status = "Waiting for your OK…", working = true, fresh = true)
                    overlay.approval(live.approvalSummary) { allow ->
                        overlay.show(status = if (allow) "Allowed — working on it…" else "Denied", working = allow)
                        work("iris-approve") { pc.approve(id, allow) }
                    }
                } else if (live.approvalId.isBlank() && asked.isNotBlank()) {
                    asked = ""
                    overlay.approval(null)  // answered elsewhere (app, PC) or expired
                }
                val card = live.card
                if (asked.isBlank() && card != null && card != shown) {
                    shown = card
                    progressTitle = card.title; progressText = card.status; updateStatus()
                    overlay.show(you = card.you, status = card.status, reply = "", working = true)
                }
            }
            Thread.sleep(500)
        }
    }

    private fun play(wav: ByteArray) {
        val file = File(cacheDir, "reply.wav")
        file.writeBytes(wav)
        val done = Object()
        val player = MediaPlayer()
        currentPlayer = player; currentDone = done
        try {
            player.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            player.setDataSource(file.absolutePath)
            player.setOnCompletionListener { synchronized(done) { done.notifyAll() } }
            player.setOnErrorListener { _, _, _ -> synchronized(done) { done.notifyAll() }; true }
            player.prepare()
            if (replyCancelled) return
            player.start()
            synchronized(done) { if (!replyCancelled) done.wait(120_000) }
        } catch (_: Exception) {
        } finally {
            currentPlayer = null; currentDone = null
            player.release()
        }
    }

    // ------------------------------------------------------------------ notifications -----------------------------

    private val inputShare by lazy { InputShare(this) { running } }

    private fun endFeedInput() = runBlocking(Dispatchers.Main.immediate) { inputShare.stop() }

    private fun eventsLoop() {
        var since = -1L
        var backoff = 2_000L
        val book = Iris.book(this)
        var turn = book.turn()
        while (running) {
            // Another PC (Devices > Your PCs): its own feed from the start, and nothing of the last one stays on screen.
            book.turn().let { now -> if (now != turn) { turn = now; since = -1L; backoff = 2_000L; forgetPcQuestions(); endFeedInput() } }
            if (turn < 0) { Thread.sleep(200); continue }
            if (!pc.paired) { com.jarvis.local.companion.ui.CompanionSignalHub.shared.setPaired(false); endFeedInput(); Thread.sleep(5_000); continue }
            try {
                val feed = pc.events(since) ?: throw IllegalStateException("no feed")
                val received = SystemClock.elapsedRealtime()
                if (book.turn() != turn) continue  // this answer is from the PC used before
                SelfHeal.noteGeneration(this, feed.netGen)  // the PC says its address or listener changed: re-learn now
                if (feed.revoked) { com.jarvis.local.companion.ui.CompanionSignalHub.shared.setPaired(false); endFeedInput(); Thread.sleep(30_000); continue }
                for (command in feed.commands) {
                    if (command.optString("type") == "input") {
                        try {
                            runBlocking { inputShare.handle(command, received) }
                        } catch (_: Exception) {
                            endFeedInput()
                        }
                    }
                }
                val asking = feed.approvals.map { it.optString("project") }
                feed.alerts.filterNot { Notifier.repeatsPrompt(it.title, asking) }.forEach { alert(it.title, it.body, it.id) }
                // The PC asked to dismiss one of this phone's notifications (Connect C6).
                feed.commands.filter { it.optString("type") == "dismiss" }
                    .forEach { JarvisNotifications.dismissFromPc(it.optString("key")) }
                // From Iris Desktop (C9): a link, text, a file, ringing, media (ring/media need the phone's switch).
                feed.commands.filter { it.optString("type") in setOf("link", "text", "file", "ring", "ring_stop", "media") }
                    .forEach { command -> try { Continuity.handle(this, command) } catch (_: Exception) { } }
                // Calls and replies from Iris Desktop (C10: the phone's switch and Android's permissions decide).
                feed.commands.filter { it.optString("type") in setOf("dial", "answer", "decline", "hangup", "reply") }
                    .forEach { command -> Calls.handle(this, command) }
                // A copy on the PC, sent by itself (C7: switched on for this phone at the PC; latest only).
                feed.commands.lastOrNull { it.optString("type") == "clipboard" }?.let { command ->
                    try { PhoneClipboard.put(this, command.optString("text")) } catch (_: Exception) { }
                }
                val waiting = feed.approvals.map { it.optString("id") }.toSet()
                feed.approvals.filter { shownApprovals.add(it.optString("id")) }.forEach { approvalAlert(it) }
                com.jarvis.local.companion.ui.CompanionSignalHub.shared.onAgentApprovals(com.jarvis.local.companion.ui.AgentApproval.parseAll(feed.approvals))
                // Answered elsewhere (PC or the HUD): remove those notifications.
                (shownApprovals - waiting).forEach { gone ->
                    getSystemService(NotificationManager::class.java).cancel(gone.hashCode()); shownApprovals.remove(gone)
                }
                // Iris Companion (optional, off by default): a change on the existing connection refreshes its events.
                if (feed.latest != since || feed.alerts.isNotEmpty() || feed.approvals.isNotEmpty()) {
                    try { com.jarvis.local.companion.CompanionHooks.onPcPing(this) } catch (_: Exception) { }
                }
                since = feed.latest
                backoff = 2_000L
                com.jarvis.local.companion.ui.CompanionSignalHub.shared.run { setPaired(true); setPcUnreachable(false) }
            } catch (_: Exception) {
                com.jarvis.local.companion.ui.CompanionSignalHub.shared.setPcUnreachable(true)
                endFeedInput()
                Thread.sleep(backoff)
                backoff = minOf(backoff * 2, 60_000L)
            }
        }
    }

    // ------------------------------------------------------------------ notifications (Notifier) -------------------
    private val notifier by lazy { Notifier(this) }

    private fun openApp() = notifier.openApp()
    private fun alert(title: String, body: String, id: Int) = notifier.alert(title, body, id)
    private fun approvalAlert(request: JSONObject) = notifier.approval(request)
    private fun createChannels() = notifier.createChannels()

    private fun statusNotification(): Notification = notifier.status(
        Notifier.Status(micBlocked, muted, pageMic, progressTitle, progressText, lastReply, lastHeard,
            batterySaver = batterySaver, noWakeModel = noWakeModel)) { action, code ->
        PendingIntent.getService(this, code, Intent(this, JarvisService::class.java).setAction(action),
            PendingIntent.FLAG_IMMUTABLE)
    }

    private fun updateStatus() = notifier.showStatus(statusNotification())
}
