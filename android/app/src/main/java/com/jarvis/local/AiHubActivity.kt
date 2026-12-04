package com.jarvis.local

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.io.IOException
import org.json.JSONException
import org.json.JSONObject

/**
 * The AI Hub: which models the PC can run, the one in use, downloads and deletes (GET /api/v1/ai-hub).
 * Loads on resume and on refresh; polls the download every 2 s only while one runs and this screen is in front.
 */
class AiHubActivity : ComponentActivity() {
    private var ui by mutableStateOf(AiHubUiState())
    private val main = Handler(Looper.getMainLooper())
    private var resumed = false
    private var polling = false
    private var hubRequest = 0  // only the newest hub load is applied

    private val pollTick = Runnable { pollDownload() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent {
            AiHubScreen(
                state = ui,
                onBack = ::finish,
                onRefresh = { loadHub() },
                onGet = { ui = ui.copy(confirm = AiHubConfirm.Download(it)) },
                onCancelDownload = { postDownload(JSONObject().put("action", "cancel")) },
                onRetryDownload = { postDownload(JSONObject().put("action", "retry").put("confirmed", true)) },
                onDelete = { tag, name, size -> ui = ui.copy(confirm = AiHubConfirm.Delete(tag, name, size)) },
                onChoose = ::chooseModel,
                onUseCommunity = { ui = ui.copy(confirm = AiHubConfirm.UseCommunity(it)) },
                onConfirm = ::confirmed,
                onDismissConfirm = { ui = ui.copy(confirm = null) },
                onOpenLink = ::openLink,
            )
        }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        loadHub()
    }

    override fun onPause() {
        super.onPause()
        resumed = false
        stopPolling()
    }

    private val alive: Boolean get() = !isDestroyed && !isFinishing

    /** Run [request] off the main thread and hand its result to [apply] on the main thread while alive. */
    private fun <T> background(request: () -> T, apply: (T) -> Unit) {
        Thread {
            val result = request()
            runOnUiThread { if (alive) apply(result) }
        }.start()
    }

    private sealed interface Result {
        class Ok(val json: JSONObject) : Result
        class Failed(val message: String) : Result
    }

    private fun request(path: String, method: String = "GET", body: JSONObject? = null, timeoutMs: Int = 20_000): Result =
        try {
            val reply = Jarvis.call(
                path, method,
                body = body?.toString()?.toByteArray(Charsets.UTF_8),
                deviceKey = Jarvis.deviceKey(this),
                timeoutMs = timeoutMs,
            )
            val json = try { JSONObject(reply.body) } catch (_: JSONException) { null }
            val apiError = (json?.opt("error") as? String)?.takeIf { it.isNotBlank() }
            when {
                reply.status in 200..299 && json != null -> Result.Ok(json)
                reply.status == 403 -> Result.Failed(apiError ?: "This phone isn't allowed to do that.")
                else -> Result.Failed(apiError ?: "Couldn't reach your PC")
            }
        } catch (_: IOException) {
            Result.Failed("Couldn't reach your PC")
        } catch (_: RuntimeException) {
            Result.Failed("Couldn't reach your PC")
        }

    /** [keepError]: a failed change's message stays visible after the refetch. */
    private fun loadHub(keepError: Boolean = false) {
        val id = ++hubRequest
        ui = ui.copy(loading = true)
        background({ request("/api/v1/ai-hub") }) { result ->
            if (id != hubRequest) return@background
            when (result) {
                is Result.Ok -> {
                    val hub = AiHubModel.parse(result.json)
                    ui = ui.copy(loading = false, hub = hub, error = if (keepError) ui.error else null)
                    if (hub.canManage) loadChoices()
                    loadCommunity()
                    if (hub.download.running) startPolling() else stopPolling()
                }
                is Result.Failed -> ui = ui.copy(loading = false, error = result.message)
            }
        }
    }

    /** The Switch sheet's options; errors are ignored (the sheet says it couldn't load them). */
    private fun loadChoices() {
        background({ request("/api/v1/models/choice") }) { result ->
            if (result is Result.Ok) ui = ui.copy(choices = AiHubModel.parseChoices(result.json))
        }
    }

    /** The Community tab's list. A failure only sets an inline note there; the rest of the hub is untouched. */
    private fun loadCommunity() {
        background({ request("/api/v1/ai-hub/community") }) { result ->
            ui = when (result) {
                is Result.Ok -> ui.copy(community = CommunityModel.parse(result.json), communityError = null)
                is Result.Failed -> ui.copy(communityError = "Couldn't load community models: ${result.message}")
            }
        }
    }

    private fun startPolling() {
        if (polling || !resumed) return
        polling = true
        main.postDelayed(pollTick, POLL_MS)
    }

    private fun stopPolling() {
        polling = false
        main.removeCallbacks(pollTick)
    }

    private fun pollDownload() {
        if (!polling || !resumed) return
        background({ request("/api/v1/ai-hub/downloads", timeoutMs = 10_000) }) { result ->
            if (!polling || !resumed) return@background
            val hub = ui.hub
            if (result is Result.Ok && hub != null) {
                val download = AiHubModel.parseDownloads(result.json)
                ui = ui.copy(hub = hub.copy(download = download))
                if (!download.running) {
                    stopPolling()
                    loadHub()  // installed, failed or cancelled: refresh once
                    return@background
                }
            }
            main.postDelayed(pollTick, POLL_MS)  // a failed poll tries again on the next tick
        }
    }

    private fun confirmed(confirm: AiHubConfirm) {
        ui = ui.copy(confirm = null)
        when (confirm) {
            is AiHubConfirm.Download -> postDownload(
                JSONObject().put("action", "start").put("model", confirm.entry.id).put("confirmed", true),
            )
            is AiHubConfirm.Delete -> post(
                "/api/v1/ai-hub/models/delete",
                JSONObject().put("model", confirm.tag).put("confirmed", true),
            )
            is AiHubConfirm.UseCommunity -> confirm.item.tag?.let { tag ->
                post(
                    "/api/v1/ai-hub/community/select",
                    JSONObject().put("model", tag).put("acknowledge_experimental", true),
                )
            }
        }
    }

    private fun postDownload(body: JSONObject) = post("/api/v1/ai-hub/downloads", body)

    private fun chooseModel(tag: String) =
        post("/api/v1/models/choice", JSONObject().put("action", "select").put("model", tag))

    /** A change: disable the buttons while it runs, show its error inline, then refetch the hub. */
    private fun post(path: String, body: JSONObject) {
        if (ui.busy) return
        ui = ui.copy(busy = true, error = null)
        background({ request(path, "POST", body, timeoutMs = 60_000) }) { result ->
            ui = ui.copy(busy = false, error = (result as? Result.Failed)?.message)
            loadHub(keepError = result is Result.Failed)
        }
    }

    private fun openLink(url: String) {
        val uri = Uri.parse(url)
        if (uri.scheme != "https" && uri.scheme != "http") return
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, "No browser is available", Toast.LENGTH_SHORT).show()
        }
    }

    private companion object {
        const val POLL_MS = 2_000L
    }
}
