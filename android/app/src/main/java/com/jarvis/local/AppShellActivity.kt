package com.jarvis.local

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.provider.Settings
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.enableEdgeToEdge
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Face
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Psychology
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.core.content.ContextCompat
import com.jarvis.local.PhoneOverview.Permission
import com.jarvis.local.PhoneOverview.Switch as PhoneSwitch
import java.io.IOException
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL
import org.json.JSONException
import org.json.JSONObject
import kotlin.concurrent.thread

internal enum class ShellLoadState { Loading, Ready, Failed }

internal fun tasksPollData(json: JSONObject?): JSONObject? =
    json?.takeIf { !it.has("error") && it.optJSONArray("tasks") != null }

class AppShellActivity : ComponentActivity() {
    private enum class Tab(val icon: ImageVector) {
        Home(Icons.Outlined.Home),
        AI(Icons.Outlined.Psychology),
        Devices(Icons.Outlined.Devices),
        Activity(Icons.Outlined.History),
        Settings(Icons.Outlined.Tune),
    }

    private val handler = Handler(android.os.Looper.getMainLooper())
    @Volatile private var pollGeneration = 0
    private var home by mutableStateOf<HomeState>(HomeState.Loading)
    private var route by mutableStateOf<RoutePlan.Status?>(null)

    /** Which way this phone reaches the PC now, for the Home line (Home Wi-Fi / Tunnel / Tailscale / Offline). */
    private fun readRoute(): RoutePlan.Status {
        val offline = try {
            val manager = getSystemService(android.net.ConnectivityManager::class.java)
            manager?.getNetworkCapabilities(manager.activeNetwork) == null
        } catch (_: Exception) { false }
        val (kind, at) = RouteMemory.saved(this)
        return RoutePlan.describe(Jarvis.deviceKey(this) != null, kind, if (offline) RoutePlan.OFFLINE else "online",
            System.currentTimeMillis() - at)
    }

    /** "Retry now": re-learn the route (connect-info, home Wi-Fi probe, discovery) and refresh both lines. */
    private fun retryRoute() {
        SelfHeal.request(this, "retry now", force = true)
        refreshStatus()
        handler.postDelayed({ route = readRoute() }, 4_000)
        handler.postDelayed({ route = readRoute() }, 12_000)
    }
    private var ai by mutableStateOf(AiState())
    private var devices by mutableStateOf(DevicesState(emptyList(), emptyList()))
    private var activity by mutableStateOf(ActivityState(emptyList(), emptyList(), emptyList()))
    private lateinit var overview: androidx.compose.runtime.MutableState<PhoneOverview>
    private var updateState by mutableStateOf<SettingsUpdateState>(SettingsUpdateState.Idle)
    private var status: JSONObject? = null
    private var tasks: JSONObject? = null

    private val statusPoll = Poll("/api/v1/status", 3_000, ::applyStatus)
    private val tasksPoll = Poll("/api/v1/tasks", 10_000, ::applyTasks)

    private fun startTab(): Tab {
        val wanted = intent?.getStringExtra(com.jarvis.local.companion.FeatureIntents.EXTRA_TAB)?.lowercase()
        return Tab.values().firstOrNull { it.name.lowercase() == wanted } ?: Tab.Home
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        if (intent.action == Intent.ACTION_MAIN) {
            prepareJarvisLaunch()
            if (savedInstanceState == null && SetupGuide.needsAddressSetup(SetupStore.load(this), Jarvis.hasAddress)) {
                SetupActivity.launch(this)
            }
        }
        // The app is dark: light status and navigation bar icons (they were dark on the navy canvas, 2026-12-01).
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        overview = mutableStateOf(readOverview())
        devices = readDevices()
        setContent {
            // The Companion's notification and shortcut intents name a tab (this activity is not exported, so only this app sends it).
            var tab by rememberSaveable { mutableStateOf(startTab()) }
            var helpOpen by rememberSaveable { mutableStateOf(false) }   // the in-app Help sheet (no overlay permission)
            val savedTabs = rememberSaveableStateHolder()
            JarvisTheme {
                Scaffold(modifier = Modifier.fillMaxSize(), containerColor = JColors.Ground,
                    floatingActionButton = { com.jarvis.local.help.HelpFloatingButton(onClick = { helpOpen = true }) },
                    bottomBar = {
                    // The Stitch bottom bar: the canvas colour under a hairline, cyan for the open tab (2026-12-01).
                    Column {
                        HorizontalDivider(color = JColors.Line)
                        NavigationBar(containerColor = JColors.Ground, tonalElevation = 0.dp) {
                            Tab.entries.forEach { item ->
                                NavigationBarItem(
                                    selected = tab == item,
                                    onClick = { tab = item },
                                    icon = { Icon(item.icon, contentDescription = null) },
                                    label = { Text(item.name, style = JType.Label) },
                                    colors = NavigationBarItemDefaults.colors(
                                        selectedIconColor = JColors.Cyan, selectedTextColor = JColors.Cyan,
                                        indicatorColor = JColors.CyanTint,
                                        unselectedIconColor = JColors.TextFaint, unselectedTextColor = JColors.TextFaint,
                                    ),
                                )
                            }
                        }
                    }
                }) { padding ->
                    val modifier = Modifier.padding(padding).consumeWindowInsets(padding)
                    savedTabs.SaveableStateProvider(tab.name) {
                        when (tab) {
                            Tab.Home -> HomeScreen(
                                state = home, onTalk = ::talk,
                                onAsk = { tab = Tab.AI },
                                onLive = { openClassic("live") },
                                onPcScreen = { openClassic("screen") },
                                onSetPaused = { post("/api/v1/control", JSONObject().put("action", if (it) "pause" else "resume")) },
                                onApprove = { id, allow -> post("/api/v1/approve", JSONObject().put("id", id).put("allow", allow)) },
                                onRefresh = ::refreshStatus,
                                modifier = modifier,
                                route = route,
                                onRetryRoute = ::retryRoute,
                            )
                            Tab.AI -> AiScreen(ai, ::sendChat, ::talk, ::retryChat, modifier, pcOffline = home.pcOffline,
                                onOpenHub = { startActivity(Intent(this, AiHubActivity::class.java)) })
                            Tab.Devices -> DevicesScreen(
                                state = devices,
                                pcLoad = statusPoll.state,
                                onPhoneScreen = ::sharePhoneScreen,
                                onPcScreen = { openClassic("screen") },
                                onPcTools = { openClassic("pc") },
                                onRetry = ::refreshStatus,
                                modifier = modifier,
                                onLockScreen = { startActivity(Intent(this, LockControlActivity::class.java)) },
                            )
                            Tab.Activity -> ActivityScreen(
                                state = activity,
                                tasksLoad = tasksPoll.state,
                                statusLoad = statusPoll.state,
                                onRetryTasks = tasksPoll::retry,
                                onRetryStatus = ::refreshStatus,
                                modifier = modifier,
                                sender = ::sendToSession,
                            )
                            Tab.Settings -> SettingsScreen(
                                overview = overview.value,
                                openSettings = ::openSettings,
                                changeSwitch = ::changeSwitch,
                                saveAddress = ::saveAddress,
                                onSetup = { startActivity(Intent(this, SetupActivity::class.java)) },
                                updateState = updateState,
                                onCheckForUpdates = ::checkForUpdates,
                                onOpenRelease = ::openRelease,
                                appVersion = BuildConfig.VERSION_NAME,
                                modifier = modifier,
                            )
                        }
                    }
                }
                if (helpOpen) com.jarvis.local.help.HelpSheet(tab = tab.name.lowercase(), onDismiss = { helpOpen = false }, onNavigate = { target ->
                    helpOpen = false
                    // Only a target the Help registry resolved (a tab, screen or classic tab). A tab opens in place.
                    val wanted = (target as? com.jarvis.local.companion.FeatureTarget.Tab)?.tab
                    val inPlace = Tab.entries.firstOrNull { it.name.lowercase() == wanted }
                    if (inPlace != null) tab = inPlace
                    else com.jarvis.local.companion.FeatureIntents.intentFor(this@AppShellActivity, target)?.let { startActivity(it) }
                })
            }
        }
    }

    override fun onResume() {
        super.onResume()
        // The orb and live updates live in JarvisService: start it when the app opens and the Companion is on, from any intent.
        if (com.jarvis.local.companion.ui.ServiceStartPolicy.shouldStart(intent.action == Intent.ACTION_MAIN, companionOrbOn(), companionUpdatesOn())) startPairedListener()
        overview.value = readOverview()
        SelfHeal.watchNetwork(this)
        SelfHeal.request(this, "app opened")
        route = readRoute()
        statusPoll.run()
        tasksPoll.run()
    }

    private fun companionOrbOn() = try {
        com.jarvis.local.companion.ui.OrbConfig.read(com.jarvis.local.companion.ui.CompanionOverlayController.configFile(this)).enabled
    } catch (_: Exception) { false }

    private fun companionUpdatesOn() = try { com.jarvis.local.companion.CompanionRuntime.get(this).prefs.current.enabled } catch (_: Exception) { false }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 1 && intent.action == Intent.ACTION_MAIN) startPairedListener()
    }

    override fun onPause() {
        pollGeneration++
        handler.removeCallbacks(statusPoll)
        handler.removeCallbacks(tasksPoll)
        super.onPause()
    }

    private inner class Poll(
        private val path: String,
        private val periodMs: Long,
        private val consume: (Jarvis.Reply?) -> Boolean,
    ) : Runnable {
        var state by mutableStateOf(ShellLoadState.Loading)
            private set
        private var running = false

        override fun run() {
            refresh()
            handler.postDelayed(this, periodMs)
        }

        fun reset() {
            state = ShellLoadState.Loading
        }

        fun retry() {
            reset()
            refresh()
        }

        fun refresh() {
            if (running) return
            running = true
            val generation = pollGeneration
            request(path, timeoutMs = 5_000, shouldStart = { generation == pollGeneration }) { reply ->
                running = false
                if (generation == pollGeneration) {
                    state = if (consume(reply)) ShellLoadState.Ready else ShellLoadState.Failed
                }
            }
        }
    }

    private fun refreshStatus() {
        if (home is HomeState.Failed) {
            home = HomeState.Loading
            statusPoll.retry()
        } else {
            statusPoll.refresh()
        }
    }

    private fun applyStatus(reply: Jarvis.Reply?): Boolean {
        val json = reply.json()
        home = when {
            reply == null -> HomeState.Failed.UNREACHABLE
            reply.status !in 200..299 -> HomeState.Failed.REJECTED
            else -> json?.let(::parseHomeStatus) ?: HomeState.Failed.INVALID_STATUS
        }
        status = json?.takeUnless { it.has("error") }
        devices = readDevices()
        route = readRoute()
        refreshActivity()
        return home is HomeState.Ready
    }

    private fun readDevices(): DevicesState {
        val phone = DeviceStatus.collect(this)
        return DevicesModel.parse(status, DevicesPhoneStatus(
            batteryPercent = phone.opt("battery") as? Int,
            charging = phone.opt("charging") as? Boolean,
            network = phone.optString("network"),
            androidVersion = phone.optString("os"),
            appVersion = phone.optString("app_version"),
        ))
    }

    private fun applyTasks(reply: Jarvis.Reply?): Boolean {
        tasks = tasksPollData(reply.json())
        refreshActivity()
        return tasks != null
    }

    private fun refreshActivity() {
        activity = ActivityModel.parse(tasks, status, System.currentTimeMillis() / 1000)
    }

    private fun sendChat(text: String) {
        val next = ai.addUserMessage(text)
        if (next === ai) return
        ai = next
        requestChat(text.trim())
    }

    private fun retryChat() {
        val text = ai.retryText ?: return
        ai = ai.retry()
        requestChat(text)
    }

    private fun requestChat(text: String) {
        request("/api/v1/chat", JSONObject().put("text", text).put("lang", "en")) { reply ->
            ai = reply.json()?.let(ai::applyReply) ?: ai.applyError(reply?.status)
        }
    }

    /** The owner's message to a Claude Code or Codex session on the PC (confirmed on the card first, like the HUD). */
    private fun sendToSession(session: ActivityState.Session, text: String, idle: String, done: (SendOutcome) -> Unit) {
        val id = session.id ?: return done(SendOutcome(false, message = "This session can't take messages."))
        val codex = session.kind == "codex"
        val body = JSONObject().put("session", id).put("message", text).put("confirmed", true)
        if (!codex) body.put("idle_action", idle)
        request(if (codex) "/api/v1/codex/send" else "/api/v1/claude/send", body, timeoutMs = 120_000) { reply ->
            val json = try { reply?.body?.let { JSONObject(it) } } catch (_: JSONException) { null }
            done(when {
                reply == null -> SendOutcome(false, message = "Couldn't reach the PC.")
                json?.optBoolean("needs_choice") == true -> SendOutcome(false, needsChoice = true)
                reply.status in 200..299 && json?.optBoolean("ok") == true -> SendOutcome(true,
                    message = json.optString("delivery").takeIf { it.isNotBlank() }?.let { "Sent: $it" } ?: "Sent.")
                else -> SendOutcome(false, message = json?.optString("error")?.takeIf { it.isNotBlank() }
                    ?.removePrefix("CHOOSE_DELIVERY: ")?.take(240) ?: "The PC couldn't send it (${reply.status}).")
            })
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    private fun post(path: String, body: JSONObject) {
        request(path, body) { reply ->
            if (reply == null || reply.status !in 200..299 || reply.json()?.has("error") == true) toast("The PC couldn't apply the change")
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    private fun request(
        path: String,
        body: JSONObject? = null,
        timeoutMs: Int = 30_000,
        shouldStart: () -> Boolean = { true },
        done: (Jarvis.Reply?) -> Unit,
    ) {
        thread {
            val reply = try {
                if (shouldStart()) Jarvis.call(
                    path,
                    method = if (body == null) "GET" else "POST",
                    body = body?.toString()?.toByteArray(Charsets.UTF_8),
                    deviceKey = Jarvis.deviceKey(this),
                    timeoutMs = timeoutMs,
                ) else null
            } catch (_: IOException) {
                null
            }
            runOnUiThread { if (!isDestroyed && !isFinishing) done(reply) }
        }
    }

    private fun Jarvis.Reply?.json(): JSONObject? {
        if (this == null || status !in 200..299) return null
        return try {
            JSONObject(body)
        } catch (_: JSONException) {
            null
        }
    }

    private fun talk() {
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            toast("Allow microphone access in Settings")
            return
        }
        ContextCompat.startForegroundService(this, Intent(this, JarvisService::class.java).setAction("talk"))
    }

    private fun openClassic(tab: String) {
        MainActivity.internalTab = tab
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
    }

    private val capturePhoneScreen = registerForActivityResult(androidx.activity.result.contract.ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == RESULT_OK && result.data != null) {
            ContextCompat.startForegroundService(
                this,
                Intent(this, MirrorService::class.java).setAction(MirrorService.START)
                    .putExtra(MirrorService.EXTRA_RESULT, result.resultCode)
                    .putExtra(MirrorService.EXTRA_DATA, result.data),
            )
        }
    }

    private fun sharePhoneScreen() {
        val manager = getSystemService(android.media.projection.MediaProjectionManager::class.java)
        capturePhoneScreen.launch(manager.createScreenCaptureIntent())
    }

    private fun saveAddress(address: String): Boolean {
        val oldAddress = Jarvis.base
        val pairingDropped = Jarvis.setAddress(this, address)
        overview.value = readOverview()
        if (oldAddress == Jarvis.base) return pairingDropped
        pollGeneration++
        status = null
        tasks = null
        home = HomeState.Loading
        statusPoll.reset()
        tasksPoll.reset()
        devices = devices.copy(pc = emptyList())
        refreshActivity()
        return pairingDropped
    }

    private fun readOverview(): PhoneOverview {
        val missing = Calls.permissionsMissing(this)
        return PhoneOverview(
            paired = Jarvis.deviceKey(this) != null,
            wakeModelMissing = !HeyIrisModel.present(this),
            pcAddress = Jarvis.base,
            switches = linkedMapOf(
                PhoneSwitch.RING_MEDIA to Continuity.ringAndMediaAllowed(this),
                PhoneSwitch.CALLS to Calls.allowed(this),
                PhoneSwitch.NOTIFICATIONS to JarvisNotifications.enabled(this),
                PhoneSwitch.MIRROR_CONTROL to MirrorService.controlAllowed(this),
            ),
            permissions = buildMap {
                put(Permission.MICROPHONE, hasPermission(Manifest.permission.RECORD_AUDIO))
                if (Build.VERSION.SDK_INT >= 33) {
                    put(Permission.NOTIFICATIONS, hasPermission(Manifest.permission.POST_NOTIFICATIONS))
                }
                put(Permission.NOTIFICATION_LISTENER, JarvisNotifications.accessGranted(this@AppShellActivity))
                put(Permission.PHONE_CONTROL, phoneControlEnabled(this@AppShellActivity))
                put(Permission.MAKE_CALLS, Manifest.permission.CALL_PHONE !in missing)
                put(Permission.ANSWER_CALLS, Manifest.permission.ANSWER_PHONE_CALLS !in missing)
                put(Permission.PHONE_STATE, Manifest.permission.READ_PHONE_STATE !in missing)
                put(Permission.OVERLAY, Settings.canDrawOverlays(this@AppShellActivity))
            },
        )
    }

    private fun changeSwitch(id: PhoneSwitch, enabled: Boolean) {
        when (id) {
            PhoneSwitch.RING_MEDIA -> Continuity.setRingAndMediaAllowed(this, enabled)
            PhoneSwitch.CALLS -> Calls.setAllowed(this, enabled)
            PhoneSwitch.NOTIFICATIONS -> JarvisNotifications.setEnabled(this, enabled)
            PhoneSwitch.MIRROR_CONTROL -> MirrorService.setControlAllowed(this, enabled)
        }
        overview.value = readOverview()
    }

    private fun hasPermission(permission: String): Boolean =
        checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun openSettings(destination: PhoneOverview.Settings) {
        val app = Uri.fromParts("package", packageName, null)
        val intent = when (destination) {
            PhoneOverview.Settings.APP -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, app)
            PhoneOverview.Settings.NOTIFICATIONS -> Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
            PhoneOverview.Settings.NOTIFICATION_LISTENER -> Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            PhoneOverview.Settings.ACCESSIBILITY -> Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
            PhoneOverview.Settings.OVERLAY -> Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, app)
        }
        launchExternal(intent, "This settings screen is unavailable")
    }

    private fun openRelease(url: String) {
        launchExternal(Intent(Intent.ACTION_VIEW, Uri.parse(url)), "No browser is available")
    }

    private fun launchExternal(intent: Intent, unavailable: String) {
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            toast(unavailable)
        }
    }

    private fun toast(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
    }

    private fun checkForUpdates() {
        if (updateState == SettingsUpdateState.Checking) return
        updateState = SettingsUpdateState.Checking
        thread {
            val result = try {
                fetchUpdate()
            } catch (_: IOException) {
                AndroidUpdates.Result.Failed
            } catch (_: JSONException) {
                AndroidUpdates.Result.Failed
            }
            runOnUiThread {
                if (!isDestroyed && !isFinishing) updateState = SettingsUpdateState.Finished(result)
            }
        }
    }

    private fun fetchUpdate(): AndroidUpdates.Result {
        val connection = AndroidUpdates.openLatest("Jarvis-Android")
        try {
            val status = connection.responseCode
            val release = if (status == HttpURLConnection.HTTP_OK) {
                val body = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                JSONObject(body).toUpdateMetadata()
            } else null
            return AndroidUpdates.evaluate(BuildConfig.VERSION_NAME, status, release)
        } finally {
            connection.disconnect()
        }
    }
}
