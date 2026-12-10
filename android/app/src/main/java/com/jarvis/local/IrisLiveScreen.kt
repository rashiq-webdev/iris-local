package com.jarvis.local

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.CallEnd
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.MicOff
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import io.livekit.android.AudioOptions
import io.livekit.android.LiveKit
import io.livekit.android.LiveKitOverrides
import io.livekit.android.audio.NoAudioHandler
import io.livekit.android.events.RoomEvent
import io.livekit.android.room.Room
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Iris Live as a native call (it used to be a web page with the LiveKit script): the phone joins a private room with the
 * PC's voice agent, publishes its microphone and plays the agent's voice. The PC admits the phone with a one-time room
 * token (POST /api/v1/live/session, signed with the device key); an action Iris wants to do on the PC waits for a tap here.
 * The phone's call audio (earpiece, headset, speaker, proximity screen-off) is [CallAudio], as before; LiveKit's own audio
 * routing is switched off so the two never fight.
 */
@OptIn(io.livekit.android.annotations.Beta::class)
internal class IrisLiveCall(private val context: Context, private val onChange: () -> Unit) {
    enum class Phase(val label: String) { Idle("Ready"), Connecting("Connecting"), Listening("Listening"), Thinking("Thinking"), Speaking("Speaking"), Ended("Ended") }
    data class Pending(val id: String, val summary: String)

    var phase by mutableStateOf(Phase.Idle); private set
    var error by mutableStateOf(""); private set
    var caption by mutableStateOf(""); private set
    var muted by mutableStateOf(false); private set
    var speaker by mutableStateOf(false); private set
    var seconds by mutableStateOf(0); private set
    var working by mutableStateOf(false); private set
    var steps by mutableStateOf(""); private set
    var pending by mutableStateOf<Pending?>(null); private set

    private val callAudio = CallAudio(context)
    private var scope: CoroutineScope? = null
    private var room: Room? = null
    private var relay: LiveRelay? = null
    private var timers: Job? = null
    private var lastLocal = false
    private var reconnecting = false
    private var started = false

    val active get() = phase != Phase.Idle && phase != Phase.Ended

    fun start() {
        if (active) return
        end(silent = true)
        error = ""; caption = ""; seconds = 0; muted = false; speaker = false; pending = null; working = false; steps = ""
        phase = Phase.Connecting
        val job = CoroutineScope(SupervisorJob() + Dispatchers.Main)
        scope = job
        job.launch {
            try {
                val key = Jarvis.deviceKey(context) ?: return@launch fail("This phone isn't paired with a PC.")
                val reply = withContext(Dispatchers.IO) {
                    try { Jarvis.call("/api/v1/live/session", "POST", "{}".toByteArray(), deviceKey = key, timeoutMs = 30_000) } catch (_: java.io.IOException) { null }
                }
                when {
                    reply == null -> return@launch fail("Can't reach your PC. Check that the VPN or Wi-Fi to it is on.")
                    reply.status == 503 -> return@launch fail("Iris Live is off.")
                    reply.status == 403 -> return@launch fail("Allow Iris Live calls from this phone in ${Branding.DESKTOP_APP}.")
                    reply.status !in 200..299 -> return@launch fail(CANT_CONNECT + " (PC answered ${reply.status}: ${reply.body.take(120)})")
                }
                val json = JSONObject(reply!!.body)
                val url = json.optString("url"); val token = json.optString("token")
                if (!Regex("^wss?://.+").matches(url) || token.isBlank()) return@launch fail(CANT_CONNECT)

                val live = LiveKit.create(context.applicationContext, overrides = LiveKitOverrides(audioOptions = AudioOptions(audioHandler = NoAudioHandler())))
                room = live
                job.launch { live.events.events.collect { handle(live, it) } }
                // The SDK connects to this phone's own loopback relay, which carries the signalling to the PC signed and over HTTPS.
                val local = LiveRelay(context).also { relay?.stop(); relay = it }
                val port = try { local.start() } catch (e: java.io.IOException) { return@launch fail(e.message ?: CANT_CONNECT) }
                live.connect("ws://127.0.0.1:$port", token)
                if (room !== live) return@launch
                pageMic(true)
                try {
                    live.localParticipant.setMicrophoneEnabled(true)
                } catch (_: Exception) { return@launch fail("Can't open the microphone.") }
                callAudio.start(CallAudio.Route.EARPIECE)
                started = true
                timers = job.launch {
                    var tick = 0
                    while (isActive) {
                        delay(1_000)
                        seconds++; tick++
                        pollPending(live)
                    }
                }
                update(live)
            } catch (e: Exception) {
                if (phase != Phase.Ended) { android.util.Log.w("IrisLive", "connect failed: " + e.javaClass.simpleName + " " + (e.message ?: e.cause?.message) + " | relay: " + relay?.lastError); fail(CANT_CONNECT) }
            }
        }
    }

    private suspend fun pollPending(live: Room) {
        val name = live.name ?: return
        val key = Jarvis.deviceKey(context) ?: return
        val reply = withContext(Dispatchers.IO) {
            try { Jarvis.call("/api/v1/live/pending?room=" + android.net.Uri.encode(name), deviceKey = key, timeoutMs = 4_000) } catch (_: java.io.IOException) { null }
        } ?: return
        if (reply.status !in 200..299 || room !== live) return
        val json = try { JSONObject(reply.body) } catch (_: Exception) { return }
        working = json.optBoolean("busy")
        val list = json.optJSONArray("steps")
        steps = if (working && list != null) (0 until list.length()).joinToString("\n") { i ->
            val step = list.getJSONObject(i); step.optString("tool") + " · " + step.optString("summary")
        } else ""
        val waiting = json.optJSONObject("pending")
        pending = waiting?.optString("id")?.takeIf { it.isNotBlank() }?.let { Pending(it, waiting.optString("summary").take(600)) }
    }

    private fun handle(live: Room, event: RoomEvent) {
        if (room !== live) return
        when (event) {
            is RoomEvent.ActiveSpeakersChanged, is RoomEvent.ParticipantAttributesChanged, is RoomEvent.ParticipantConnected -> update(live)
            is RoomEvent.TranscriptionReceived -> {
                val remote = event.participant != null && event.participant !== live.localParticipant
                if (remote) event.transcriptionSegments.filter { it.final && it.text.isNotBlank() }.lastOrNull()?.let { caption = it.text.trim() }
            }
            is RoomEvent.Reconnecting -> { reconnecting = true; phase = Phase.Connecting }
            is RoomEvent.Reconnected -> { reconnecting = false; update(live) }
            is RoomEvent.Disconnected -> if (started) finish(CANT_CONNECT) else Unit
            is RoomEvent.ParticipantDisconnected -> finish("")
            else -> Unit
        }
    }

    /** Speaking / Listening / Thinking, from the agent's own state and who is talking now (as the web page did). */
    private fun update(live: Room) {
        if (!started || reconnecting || phase == Phase.Ended) return
        val agent = live.remoteParticipants.values.firstOrNull()
        val state = agent?.attributes?.get("lk.agent.state")
        val remoteSpeaking = live.activeSpeakers.any { it !== live.localParticipant }
        val localSpeaking = !muted && live.activeSpeakers.contains(live.localParticipant)
        phase = when {
            remoteSpeaking || state == "speaking" -> { lastLocal = false; Phase.Speaking }
            localSpeaking -> { lastLocal = true; Phase.Listening }
            state == "thinking" || (state == null && lastLocal) -> Phase.Thinking
            else -> Phase.Listening
        }
        onChange()
    }

    fun toggleMute() {
        val live = room ?: return
        val next = !muted
        scope?.launch {
            try { live.localParticipant.setMicrophoneEnabled(!next); muted = next } catch (_: Exception) { error = "Can't change microphone mute." }
        }
    }

    fun toggleRoute() {
        if (!active) return
        speaker = !speaker
        callAudio.start(if (speaker) CallAudio.Route.SPEAKER else CallAudio.Route.EARPIECE)
    }

    /** The headset in use, for a line under the buttons ("" when the earpiece or the speaker). */
    fun headset(): String = callAudio.current().takeIf { !speaker && it.startsWith("headset:") }?.removePrefix("headset:")?.ifBlank { "Headset" } ?: ""

    fun answer(allow: Boolean) {
        val shown = pending ?: return
        pending = null
        scope?.launch {
            val key = Jarvis.deviceKey(context) ?: return@launch
            val reply = withContext(Dispatchers.IO) {
                try { Jarvis.call("/api/v1/approve", "POST", JSONObject().put("id", shown.id).put("allow", allow).toString().toByteArray(), deviceKey = key, timeoutMs = 10_000) } catch (_: java.io.IOException) { null }
            }
            if (reply == null || reply.status !in 200..299) { error = "Couldn't send your answer. Try again."; pending = shown }
        }
    }

    private fun fail(message: String) { finish(message) }

    private fun finish(message: String) {
        if (phase == Phase.Ended) return
        end(silent = false, message = message)
    }

    fun end(silent: Boolean = false, message: String = "") {
        val live = room
        room = null
        started = false
        relay?.stop(); relay = null
        timers?.cancel(); timers = null
        if (live != null) {
            // Leave the room and free the microphone off the main thread; nothing waits on it.
            CoroutineScope(Dispatchers.IO).launch { try { live.disconnect(); live.release() } catch (_: Exception) { } }
            callAudio.stop()
            pageMic(false)
        }
        scope?.cancel(); scope = null
        pending = null; working = false; steps = ""
        if (!silent && (live != null || phase == Phase.Connecting)) { phase = Phase.Ended; error = message }
        else if (silent) phase = Phase.Idle
    }

    /** Tells the listening service the microphone is in use (it steps aside), like the web page's micInUse. */
    private fun pageMic(on: Boolean) {
        if (Jarvis.deviceKey(context) == null || ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) return
        ContextCompat.startForegroundService(context, Intent(context, JarvisService::class.java).setAction(
            if (on) JarvisService.PAGE_MIC_ON else JarvisService.PAGE_MIC_OFF))
    }

    private companion object { const val CANT_CONNECT = "Can't connect to ${Branding.LIVE}." }
}

@Composable
internal fun IrisLiveScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    var tick by remember { mutableStateOf(0) }
    val call = remember { IrisLiveCall(context) { tick++ } }
    DisposableEffect(Unit) { onDispose { call.end(silent = true) } }
    BackHandler { if (call.active) call.end() else onBack() }
    val micPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) call.start()
    }
    fun begin() {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) call.start()
        else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }
    @Suppress("UNUSED_EXPRESSION") tick

    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = { if (call.active) call.end(); onBack() })
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Column {
                Text(Branding.LIVE, style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
                Text("Talk with ${Branding.ASSISTANT} hands-free. Your voice goes to your PC, never to a cloud, unless you chose a cloud brain.",
                    style = JType.BodyMd, color = JColors.TextMuted)
            }
            Column(Modifier.fillMaxWidth().padding(vertical = 16.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Surface(Modifier.size(120.dp), shape = CircleShape, color = JColors.Card,
                    border = BorderStroke(2.dp, if (call.phase == IrisLiveCall.Phase.Speaking) JColors.Cyan else JColors.Line)) {
                    Icon(Icons.Outlined.Call, null, tint = if (call.active) JColors.Cyan else JColors.TextMuted, modifier = Modifier.padding(36.dp))
                }
                Text(call.phase.label, style = JType.HeadlineMd, color = JColors.Text)
                if (call.active) Text("%d:%02d".format(call.seconds / 60, call.seconds % 60), style = JType.BodyMd, color = JColors.TextMuted)
                if (call.error.isNotBlank()) Text(call.error, style = JType.BodyMd, color = JColors.Red)
                call.headset().takeIf { it.isNotBlank() }?.let { Text("Using $it", style = JType.BodySm, color = JColors.TextFaint) }
            }
            if (call.caption.isNotBlank()) Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
                Text(call.caption, style = JType.BodyMd, color = JColors.Text, modifier = Modifier.padding(16.dp))
            }
            if (call.working) Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
                Column(Modifier.padding(16.dp)) {
                    Text("Working on your PC…", style = JType.BodyMd, color = JColors.Text)
                    if (call.steps.isNotBlank()) Text(call.steps, style = JType.BodySm, color = JColors.TextMuted)
                }
            }
            call.pending?.let { waiting ->
                Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Cyan)) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text("${Branding.ASSISTANT} wants to do this on your PC", style = JType.HeadlineMd, color = JColors.Text)
                        Text(waiting.summary, style = JType.BodyMd, color = JColors.TextMuted)
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            TextButton({ call.answer(false) }) { Text("Deny", color = JColors.Text) }
                            PrimaryButton("Allow", { call.answer(true) })
                        }
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
        }
        Row(Modifier.fillMaxWidth().padding(16.dp), horizontalArrangement = Arrangement.SpaceEvenly, verticalAlignment = Alignment.CenterVertically) {
            if (call.active) {
                TextButton({ call.toggleMute() }) {
                    Icon(if (call.muted) Icons.Outlined.MicOff else Icons.Outlined.Mic, null, tint = JColors.Text)
                    Text(if (call.muted) "  Unmute" else "  Mute", color = JColors.Text)
                }
                TextButton({ call.toggleRoute() }) {
                    Icon(Icons.Outlined.VolumeUp, null, tint = if (call.speaker) JColors.Cyan else JColors.Text)
                    Text(if (call.speaker) "  Earpiece" else "  Speaker", color = if (call.speaker) JColors.Cyan else JColors.Text)
                }
                TextButton({ call.end() }) {
                    Icon(Icons.Outlined.CallEnd, null, tint = JColors.Red)
                    Text("  End", color = JColors.Red)
                }
            } else PrimaryButton(if (call.phase == IrisLiveCall.Phase.Ended) "Call again" else "Start ${Branding.LIVE}", { begin() }, Modifier.fillMaxWidth())
        }
    }
}
