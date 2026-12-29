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
import androidx.compose.foundation.background
import androidx.compose.ui.Alignment
import androidx.compose.material3.VerticalDivider
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Face
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.outlined.ChatBubbleOutline
import androidx.compose.material.icons.outlined.Devices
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
        Ask(Icons.Outlined.ChatBubbleOutline),
        AI(Icons.Outlined.Psychology),
        Devices(Icons.Outlined.Devices),
        Settings(Icons.Outlined.Tune);

        /** What the bar shows. The models tab is "AI Hub", the name its button on Ask and the desktop app use; next to "Ask",
         *  a bare "AI" did not say which of the two to open. The enum names stay: intents and Help match on them. */
        val label: String get() = if (this == AI) "AI Hub" else name
    }

    /** The shell tab name used by Help and the Companion's intents (home, ai, devices, activity, settings). */
    private fun Tab.helpKey() = if (this == Tab.Ask) "ai" else name.lowercase()

    private val hubHost by lazy { AiHubHost(this) { !isDestroyed && !isFinishing } }
    private var hubVisible = false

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
        return RoutePlan.describe(Iris.deviceKey(this) != null, kind, if (offline) RoutePlan.OFFLINE else "online",
            System.currentTimeMillis() - at)
    }

    /** "Retry now": re-learn the route (connect-info, home Wi-Fi probe, discovery) and refresh both lines. */
    /** Works with or without the PC: end every live stream from this phone first, then pause the PC's listening. */
    private fun stopIris() {
        PcSenses.stopAll()
        if ((home as? HomeState.Ready) != null) post("/api/v1/control", JSONObject().put("action", "pause"))
        toast("Stopped. Iris is not listening or watching until you start it again.")
    }

    private fun retryRoute() {
        SelfHeal.request(this, "retry now", force = true)
        refreshStatus()
        android.widget.Toast.makeText(this, "Checking the connection to your PC…", android.widget.Toast.LENGTH_SHORT).show()
        handler.postDelayed({
            route = readRoute()
            android.widget.Toast.makeText(this, retryResult(home, route), android.widget.Toast.LENGTH_LONG).show()
        }, 4_000)
        handler.postDelayed({ route = readRoute() }, 12_000)
    }
    private var ai by mutableStateOf(AiState())
    private var chatId: String = ChatAsk.newId()  // this conversation's name on the PC (a new one, or a kept chat that is continued)
    private var chatKnown = 0                     // how many of its messages this phone has seen
    private var chatSlow by mutableStateOf(false)
    private var attached by mutableStateOf<List<ChatAttachment>>(emptyList())  // for the next chat message; in memory only
    private var attaching by mutableStateOf(false)
    private var micHelp by mutableStateOf(false)  // the microphone is off: a dialog (not a toast) so it cannot be missed
    private var pcs by mutableStateOf<List<PcBook.Pc>>(emptyList())
    private var devices by mutableStateOf(DevicesState(emptyList(), emptyList()))
    private var activity by mutableStateOf(ActivityState(emptyList(), emptyList(), emptyList()))
    private lateinit var overview: androidx.compose.runtime.MutableState<PhoneOverview>
    private var updateState by mutableStateOf<SettingsUpdateState>(SettingsUpdateState.Idle)
    private var status by mutableStateOf<JSONObject?>(null)
    private var tasks: JSONObject? = null

    private val statusPoll = Poll("/api/v1/status", 3_000, ::applyStatus)
    private val tasksPoll = Poll("/api/v1/tasks", 10_000, ::applyTasks)

    /** All of these are one card now ([PcLiveCard]); the names stay, Help and notifications use them. */
    private val PC_LIVE_LINKS = setOf("pc_senses", "pc_cam", "pc_mic", "pc_sound", "pc_talk")

    private fun wantedScreen(): String? = intent?.getStringExtra(com.jarvis.local.companion.FeatureIntents.EXTRA_SCREEN)

    private fun wantedTab(): String? = intent?.getStringExtra(com.jarvis.local.companion.FeatureIntents.EXTRA_TAB)?.lowercase()

    /** Intents from before the redesign: "ai" meant the chat tab (now Ask); "activity" is now a screen under Settings. */
    private fun startTab(): Tab = when (val wanted = wantedTab()) {
        "ai" -> Tab.Ask
        "aihub" -> Tab.AI
        "activity" -> Tab.Settings
        else -> Tab.values().firstOrNull { it.name.lowercase() == wanted } ?: Tab.Home
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Iris.appContext = applicationContext
        Iris.resumePrevious(this)
        shownTurn = Iris.book(this).turn()
        if (intent.action == Intent.ACTION_MAIN) {
            prepareIrisLaunch()
            if (savedInstanceState == null && SetupGuide.needsAddressSetup(SetupStore.load(this), Iris.hasAddress)) {
                SetupActivity.launch(this)
            }
        }
        // The app is dark: light status and navigation bar icons (they were dark on the navy canvas, 2026-12-01).
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
        )
        overview = mutableStateOf(readOverview())
        devices = readDevices()
        setContent {
            // The Companion's notification and shortcut intents name a tab (this activity is not exported, so only this app sends it).
            var tab by rememberSaveable { mutableStateOf(startTab()) }
            var activityOpen by rememberSaveable { mutableStateOf(wantedTab() == "activity") }
            var privacyOpen by rememberSaveable { mutableStateOf(false) }
            var historyOpen by rememberSaveable { mutableStateOf(false) }
            var pcToolsOpen by rememberSaveable { mutableStateOf(wantedScreen() == "pc_tools") }
            var pcFilesOpen by rememberSaveable { mutableStateOf(wantedScreen() == "pc_files") }
            var pcLiveOpen by rememberSaveable { mutableStateOf(wantedScreen() == "pc_live") }
            var pcSensesOpen by rememberSaveable { mutableStateOf(wantedScreen() in PC_LIVE_LINKS) }
            var claudeCodexOpen by rememberSaveable { mutableStateOf(wantedScreen() == "claude_codex") }
            var irisLiveOpen by rememberSaveable { mutableStateOf(wantedScreen() == "iris_live") }
            var helpOpen by rememberSaveable { mutableStateOf(false) }   // the in-app Help sheet (no overlay permission)
            val savedTabs = rememberSaveableStateHolder()
            androidx.compose.runtime.LaunchedEffect(tab) {
                hubVisible = tab == Tab.AI
                if (hubVisible) hubHost.resume() else hubHost.pause()
            }
            // Back, lowest priority first (a later-registered handler wins, so a screen's own handler, such as Files'
            // folder-up or Iris Live's end-call, runs before these): another tab goes Home and only Home exits; then
            // the Activity section; then this fallback closes the topmost open overlay when its screen has no handler enabled.
            val openLayers = setOfNotNull(
                BackLayer.IrisLive.takeIf { irisLiveOpen }, BackLayer.PcLive.takeIf { pcLiveOpen },
                BackLayer.ClaudeCodex.takeIf { claudeCodexOpen }, BackLayer.PcSenses.takeIf { pcSensesOpen },
                BackLayer.PcFiles.takeIf { pcFilesOpen }, BackLayer.PcTools.takeIf { pcToolsOpen },
                BackLayer.Privacy.takeIf { privacyOpen }, BackLayer.History.takeIf { historyOpen }, BackLayer.Help.takeIf { helpOpen },
            )
            androidx.activity.compose.BackHandler(enabled = tab != Tab.Home || activityOpen) {
                when (BackNav.decide(emptySet(), activityOpen, tab == Tab.Home)) {
                    BackAction.CloseActivity -> activityOpen = false
                    BackAction.GoHome -> tab = Tab.Home
                    else -> {}
                }
            }
            androidx.activity.compose.BackHandler(enabled = openLayers.isNotEmpty()) {
                val action = BackNav.decide(openLayers, activityOpen, tab == Tab.Home)
                if (action is BackAction.CloseOverlay) when (action.layer) {
                    BackLayer.IrisLive -> irisLiveOpen = false
                    BackLayer.PcLive -> pcLiveOpen = false
                    BackLayer.ClaudeCodex -> claudeCodexOpen = false
                    BackLayer.PcSenses -> pcSensesOpen = false
                    BackLayer.PcFiles -> pcFilesOpen = false
                    BackLayer.PcTools -> pcToolsOpen = false
                    BackLayer.Privacy -> privacyOpen = false
                    BackLayer.History -> historyOpen = false
                    BackLayer.Help -> helpOpen = false
                }
            }
            IrisTheme {
                // 600 dp and wider (tablets, a phone turned sideways): the tabs move to a side rail and the content keeps a readable width.
                val wide = androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp >= 600
                Row(Modifier.fillMaxSize().background(JColors.Ground)) {
                if (wide) androidx.compose.material3.NavigationRail(containerColor = JColors.Ground, modifier = Modifier.fillMaxHeight().statusBarsPadding()) {
                    Spacer(Modifier.weight(1f))
                    Tab.entries.forEach { item ->
                        androidx.compose.material3.NavigationRailItem(
                            selected = tab == item,
                            onClick = { tab = item; activityOpen = false },
                            icon = { Icon(item.icon, contentDescription = null) },
                            label = { Text(item.label, style = JType.Label) },
                            colors = androidx.compose.material3.NavigationRailItemDefaults.colors(
                                selectedIconColor = JColors.Cyan, selectedTextColor = JColors.Cyan, indicatorColor = JColors.CyanTint,
                                unselectedIconColor = JColors.TextFaint, unselectedTextColor = JColors.TextFaint,
                            ),
                        )
                    }
                    Spacer(Modifier.weight(1f))
                }
                if (wide) VerticalDivider(color = JColors.Line)
                Box(Modifier.weight(1f).fillMaxHeight(), contentAlignment = Alignment.TopCenter) {
                Scaffold(modifier = Modifier.widthIn(max = 880.dp).fillMaxSize(), containerColor = JColors.Ground,
                    bottomBar = { if (!wide) {
                    // The Stitch bottom bar: the canvas colour under a hairline, cyan for the open tab (2026-12-01).
                    Column {
                        HorizontalDivider(color = JColors.Line)
                        // The bar has a fixed height, so cap its text scale (1.15x) to stop labels breaking mid-word.
                        val barDensity = androidx.compose.ui.platform.LocalDensity.current
                        androidx.compose.runtime.CompositionLocalProvider(
                            androidx.compose.ui.platform.LocalDensity provides androidx.compose.ui.unit.Density(
                                barDensity.density, minOf(barDensity.fontScale, 1.15f)),
                        ) {
                        NavigationBar(containerColor = JColors.Ground, tonalElevation = 0.dp) {
                            Tab.entries.forEach { item ->
                                NavigationBarItem(
                                    selected = tab == item,
                                    onClick = { tab = item; activityOpen = false },
                                    icon = { Icon(item.icon, contentDescription = null) },
                                    label = { Text(item.label, style = JType.Label, maxLines = 1, softWrap = false, overflow = androidx.compose.ui.text.style.TextOverflow.Clip) },
                                    alwaysShowLabel = true,
                                    colors = NavigationBarItemDefaults.colors(
                                        selectedIconColor = JColors.Cyan, selectedTextColor = JColors.Cyan,
                                        indicatorColor = JColors.CyanTint,
                                        unselectedIconColor = JColors.TextFaint, unselectedTextColor = JColors.TextFaint,
                                    ),
                                )
                            }
                        }
                        }
                    } }
                }) { padding ->
                    val modifier = Modifier.padding(padding).consumeWindowInsets(padding)
                    savedTabs.SaveableStateProvider(tab.name) {
                        when (tab) {
                            Tab.Home -> HomeScreen(
                                state = home, onTalk = ::talk,
                                onAsk = { tab = Tab.Ask },
                                onConnect = {
                                    // Not paired yet: go straight to the pairing steps. Paired: Devices shows the connection.
                                    if (Iris.deviceKey(this@AppShellActivity) == null) SetupActivity.launch(this@AppShellActivity, SetupGuide.Step.CONNECT)
                                    else tab = Tab.Devices
                                },
                                onLive = { irisLiveOpen = true },
                                onPcScreen = { pcLiveOpen = true },
                                onSetPaused = { post("/api/v1/control", JSONObject().put("action", if (it) "pause" else "resume")) },
                                onStopAll = ::stopIris,
                                onApprove = { id, allow -> post("/api/v1/approve", JSONObject().put("id", id).put("allow", allow), failure = APPROVAL_NOT_SENT) },
                                onRefresh = ::refreshStatus,
                                modifier = modifier,
                                route = route,
                                onRetryRoute = ::retryRoute,
                                task = taskViews[activeTask],
                                taskActions = taskActions,
                                prompts = ClaudeCodexModel.parseApprovals(status),
                                onAnswer = ::answerAgentPrompt,
                            )
                            Tab.Ask -> AiScreen(ai, ::sendChat, ::talk, ::retryChat, modifier, onHistory = { historyOpen = true }, onNewChat = ::newChat, slow = chatSlow,
                                tasks = taskViews, taskActions = taskActions, doing = if (ai.sending) TurnSteps.parse(status, ai.messages.lastOrNull { it is AiMessage.User }?.text) else emptyList(),
                                pending = (home as? HomeState.Ready)?.pending, onApprove = ::answerInChat,
                                attached = attached, preparing = attaching, onAttach = ::pickPictures, onDetach = { gone -> attached = attached.filter { it !== gone } }, pcOffline = home.pcOffline,
                                onOpenHub = { tab = Tab.AI })
                            Tab.AI -> AiHubContent(hubHost, onBack = null, modifier = modifier)
                            Tab.Devices -> DevicesScreen(
                                state = devices,
                                pcLoad = statusPoll.state,
                                onPhoneScreen = ::sharePhoneScreen,
                                onPcScreen = { pcLiveOpen = true },
                                onPcTools = { pcToolsOpen = true },
                                onPcClipboard = { pcToolsOpen = true },
                                onPcFiles = { pcFilesOpen = true },
                                pcLocked = status?.optBoolean("locked") == true,
                                unlockReady = status?.optBoolean("unlock_ready") == true,
                                onUnlock = ::unlockPc,
                                onRetry = ::retryRoute,
                                modifier = modifier,
                                onLockScreen = { startActivity(Intent(this@AppShellActivity, LockControlActivity::class.java)) },
                                onClaudeCodex = { claudeCodexOpen = true },
                                pcs = pcs,
                                onUsePc = ::usePc,
                                onRenamePc = { id, name -> Iris.book(this@AppShellActivity).rename(id, name); pcs = Iris.pcs(this@AppShellActivity) },
                                onForgetPc = ::forgetPc,
                            )
                            Tab.Settings -> if (activityOpen) ActivityScreen(
                                state = activity,
                                tasksLoad = tasksPoll.state,
                                statusLoad = statusPoll.state,
                                onRetryTasks = tasksPoll::retry,
                                onRetryStatus = ::refreshStatus,
                                modifier = modifier,
                                sender = ::sendToSession,
                            ) else SettingsScreen(
                                onOpenPrivacy = { privacyOpen = true },
                                onOpenHistory = { historyOpen = true },
                                onStopIris = ::stopIris,
                                onOpenActivity = { activityOpen = true },
                                onOpenHelp = { helpOpen = true },
                                overview = overview.value,
                                openSettings = ::openSettings,
                                changeSwitch = ::changeSwitch,
                                saveAddress = ::saveAddress,
                                onSetup = { startActivity(Intent(this@AppShellActivity, SetupActivity::class.java)) },
                                updateState = updateState,
                                onCheckForUpdates = ::checkForUpdates,
                                onOpenRelease = ::openRelease,
                                appVersion = BuildConfig.VERSION_NAME,
                                modifier = modifier,
                            )
                        }
                    }
                }
                }   // Box
                }   // Row
                if (irisLiveOpen) {
                    IrisLiveScreen(
                        onBack = { irisLiveOpen = false },
                        modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding(),
                    )
                }
                if (pcLiveOpen) {
                    PcLiveScreen(
                        onBack = { pcLiveOpen = false },
                        modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding(),
                    )
                }
                if (claudeCodexOpen) {
                    ClaudeCodexScreen(
                        sessions = ClaudeCodexModel.ordered(activity.sessions),
                        prompts = ClaudeCodexModel.parseApprovals(status),
                        statusLoad = statusPoll.state,
                        onBack = { claudeCodexOpen = false },
                        onRetry = ::refreshStatus,
                        sender = ::sendToSession,
                        onStart = ::startClaudeTask,
                        onAnswer = ::answerAgentPrompt,
                        modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding(),
                    )
                }
                if (pcSensesOpen) {
                    PcSensesScreen(onBack = { pcSensesOpen = false },
                        modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding())
                }
                if (pcFilesOpen) {
                    PcFilesScreen(
                        onBack = { pcFilesOpen = false },
                        modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding(),
                    )
                }
                if (pcToolsOpen) {
                    androidx.activity.compose.BackHandler { pcToolsOpen = false }
                    PcToolsScreen(
                        onBack = { pcToolsOpen = false },
                        onControl = { action -> post("/api/v1/control", JSONObject().put("action", action)) },
                        onSendClipboard = ::sendClipboardToPc,
                        onGetClipboard = ::getClipboardFromPc,
                        locked = status?.optBoolean("locked") == true,
                        unlockReady = status?.optBoolean("unlock_ready") == true,
                        onUnlock = ::unlockPc,
                        accounts = status?.optJSONObject("switch")?.optJSONArray("accounts")?.let { list -> (0 until list.length()).map { list.optString(it) } }.orEmpty(),
                        onScreenAccount = status?.optJSONObject("switch")?.optString("on_screen").orEmpty(),
                        onSwitch = ::switchPcUser,
                        onFiles = { pcToolsOpen = false; pcFilesOpen = true },
                        modifier = Modifier.statusBarsPadding().navigationBarsPadding(),
                    )
                }
                if (micHelp) androidx.compose.material3.AlertDialog(
                    onDismissRequest = { micHelp = false },
                    title = { Text("Microphone is off") },
                    text = { Text("Voice can't hear you because the microphone is turned off for ${Branding.ASSISTANT}. Turn it on in Android settings > Permissions > Microphone.") },
                    confirmButton = { androidx.compose.material3.TextButton(onClick = {
                        micHelp = false
                        startActivity(Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS, android.net.Uri.fromParts("package", packageName, null)))
                    }) { Text("Open settings") } },
                    dismissButton = { androidx.compose.material3.TextButton(onClick = { micHelp = false }) { Text("Not now") } },
                )
                if (historyOpen) ChatHistoryScreen(
                    onBack = { historyOpen = false },
                    load = { path, done -> request(path, timeoutMs = 8_000) { reply -> done(reply.json()) } },
                    onContinue = { id, title, lines, count, failed ->
                        // The PC re-seeds its short-term memory from that chat first; only then does the phone show it as the live conversation.
                        request("/api/v1/chat/sessions/$id/resume", JSONObject(), timeoutMs = 15_000) { reply ->
                            if (reply != null && reply.status in 200..299) {
                                ai = AiState.resumed(lines)
                                chatId = id
                                chatKnown = count
                                attached = emptyList()
                                chatSlow = false
                                historyOpen = false
                                tab = Tab.Ask
                                toast("Continuing \u201c$title\u201d. Your next message carries on from it.")
                            } else {
                                failed()
                                toast(when (reply?.status) {
                                    null -> "Can't reach your PC right now."
                                    409 -> "${Branding.ASSISTANT} is working on a request. Tap Continue this chat when it is done."
                                    404 -> "That chat isn't kept on your PC any more."
                                    else -> "The PC couldn't continue that chat right now. Try again in a moment."
                                })
                            }
                        }
                    },
                    modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding(),
                )
                if (privacyOpen) { androidx.activity.compose.BackHandler { privacyOpen = false }; PrivacyScreen(onBack = { privacyOpen = false }, modifier = Modifier.fillMaxSize().background(JColors.Ground).statusBarsPadding().navigationBarsPadding(),
                    hasConversation = ai.messages.isNotEmpty(),
                    onClearConversation = { newChat(); toast("Conversation cleared.") },
                    paired = Iris.deviceKey(this@AppShellActivity) != null,
                    onForgetPc = {
                        val next = Iris.forgetPairedPc(this@AppShellActivity)
                        overview.value = readOverview()  // Settings must stop saying "Paired"
                        privacyOpen = false
                        toast("This phone no longer remembers that PC.")
                        if (next != null) followPc() else { shownTurn = Iris.book(this@AppShellActivity).turn(); pcs = emptyList(); refreshStatus() }
                    }) }
                if (helpOpen) com.jarvis.local.help.HelpSheet(onPrivacy = { helpOpen = false; privacyOpen = true }, tab = if (tab == Tab.Settings && activityOpen) "activity" else tab.helpKey(), onDismiss = { helpOpen = false }, onNavigate = { target ->
                    helpOpen = false
                    // Only a target the Help registry resolved (a tab, screen or classic tab). A tab opens in place.
                    val wanted = (target as? com.jarvis.local.companion.FeatureTarget.Tab)?.tab
                    val inPlace = when (wanted) {
                        "ai" -> Tab.Ask
                        "activity" -> { activityOpen = true; Tab.Settings }
                        else -> Tab.entries.firstOrNull { it.name.lowercase() == wanted }
                    }
                    if (inPlace != null) { tab = inPlace; if (wanted != "activity") activityOpen = false }
                    else com.jarvis.local.companion.FeatureIntents.intentFor(this@AppShellActivity, target)?.let { startActivity(it) }
                })
            }
        }
    }

    private var shownTurn = 0L  // which PC these screens were opened for (PcBook.turn)

    /** The phone uses another PC than these screens show: start them again, so nothing of the last PC stays. */
    private fun followPc(tab: String = "home"): Boolean {
        if (Iris.book(this).turn() == shownTurn) return false
        val pcs = Iris.pcs(this)
        if (pcs.size > 1) toast("Now using ${pcs.first { it.current || pcs.none { pc -> pc.current } }.name}")
        PcSwitch.reopen(this, if (pcs.size > 1) "devices" else tab)
        return true
    }

    private fun usePc(id: String) = thread(name = "switch-pc") {
        val switched = Iris.switchPc(applicationContext, id)
        runOnUiThread { if (!isDestroyed && !(switched && followPc())) toast("That PC isn't saved on this phone any more.") }
    }

    private fun forgetPc(id: String) = thread(name = "forget-pc") {
        val current = Iris.pcs(applicationContext).any { it.id == id && it.current }
        if (current) Iris.forgetPairedPc(applicationContext) else Iris.book(applicationContext).remove(id)
        runOnUiThread { if (!isDestroyed) { if (current) followPc("devices") else pcs = Iris.pcs(this) } }
    }

    override fun onResume() {
        super.onResume()
        val back = Iris.resumePrevious(this)  // "Add another PC" was left unfinished
        if (followPc(if (back) "devices" else "home")) return
        pcs = Iris.pcs(this)
        // The orb and live updates live in JarvisService: start it when the app opens and the Companion is on, from any intent.
        if (com.jarvis.local.companion.ui.ServiceStartPolicy.shouldStart(intent.action == Intent.ACTION_MAIN, companionOrbOn(), companionUpdatesOn())) startPairedListener()
        overview.value = readOverview()
        SelfHeal.watchNetwork(this)
        SelfHeal.request(this, "app opened")
        route = readRoute()
        statusPoll.run()
        tasksPoll.run()
        if (taskViews[activeTask]?.ended == true) activeTask = ""
        handler.removeCallbacks(taskTick)
        taskTick.run()
        if (hubVisible) hubHost.resume()
    }

    private fun companionOrbOn() = try {
        com.jarvis.local.companion.ui.OrbConfig.read(com.jarvis.local.companion.ui.CompanionOverlayController.configFile(this)).enabled
    } catch (_: Exception) { false }

    private fun companionUpdatesOn() = try { com.jarvis.local.companion.CompanionRuntime.get(this).prefs.current.enabled } catch (_: Exception) { false }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 2) {
            if (grantResults.firstOrNull() == android.content.pm.PackageManager.PERMISSION_GRANTED) talk()
            else micHelp = true
            return
        }
        if (requestCode == 1 && intent.action == Intent.ACTION_MAIN) startPairedListener()
    }

    override fun onStop() {
        // The PC camera, microphone, sound and Talk through PC only run while the app is in front.
        PcSenses.stopAll()
        super.onStop()
    }

    override fun onDestroy() {
        PcSenses.stopAll()
        super.onDestroy()
    }

    override fun onPause() {
        pollGeneration++
        handler.removeCallbacks(statusPoll)
        handler.removeCallbacks(tasksPoll)
        handler.removeCallbacks(taskTick)
        hubHost.pause()
        super.onPause()
    }

    private inner class Poll(
        private val path: String,
        private val periodMs: Long,
        private val consume: (Iris.Reply?) -> Boolean,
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

    private fun applyStatus(reply: Iris.Reply?): Boolean {
        val json = reply.json()
        home = when {
            reply == null -> HomeState.Failed.UNREACHABLE
            reply.status !in 200..299 -> homeFailure(reply.status)
            else -> json?.let(::parseHomeStatus) ?: HomeState.Failed.INVALID_STATUS
        }
        status = json?.takeUnless { it.has("error") }
        // The task being done now; one that just ended stays on Home until the next one, or until Home is opened again.
        status?.optString("agent_task")?.takeIf { it.isNotEmpty() && it != activeTask }?.let { activeTask = it; followTasks() }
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

    private fun applyTasks(reply: Iris.Reply?): Boolean {
        tasks = tasksPollData(reply.json())
        refreshActivity()
        return tasks != null
    }

    private fun refreshActivity() {
        activity = ActivityModel.parse(tasks, status, System.currentTimeMillis() / 1000)
    }

    private fun sendChat(text: String) {
        val with = attached
        val asked = ChatPictures.question(text, with)
        val next = ai.addUserMessage(asked, with)
        if (next === ai) return
        ai = next
        attached = emptyList()
        requestChat(asked, with)
    }

    private fun retryChat() {
        val text = ai.retryText ?: return
        val with = ai.retryAttached
        ai = ai.retry()
        requestChat(text, with, again = true)
    }

    private fun newChat() {
        ai = AiState()
        chatId = ChatAsk.newId()
        chatKnown = 0
        chatSlow = false
        attached = emptyList()
    }

    private val pickMedia = registerForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia(ChatPictures.MAX_ITEMS)) { picked -> attach(picked) }

    /** The phone's own picker: Iris gets only what is picked there, so it needs no permission for the gallery. */
    private fun pickPictures() {
        try {
            pickMedia.launch(androidx.activity.result.PickVisualMediaRequest(
                androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia.ImageAndVideo))
        } catch (_: ActivityNotFoundException) {
            toast("This phone has no app to pick photos with.")
        }
    }

    private fun attach(picked: List<Uri>) {
        if (picked.isEmpty() || attaching) return
        attaching = true
        val chat = chatId
        thread {
            var problem: String? = null
            val ready = picked.take(ChatPictures.MAX_ITEMS).mapNotNull {
                try { ChatPictures.load(this, it) } catch (error: ChatPictures.CantUse) { problem = error.message; null }
            }
            runOnUiThread {
                attaching = false
                if (isDestroyed || isFinishing || chatId != chat) return@runOnUiThread
                val (now, left) = ChatPictures.add(attached, ready)
                attached = now
                (problem ?: left ?: ChatPictures.TOO_MANY.takeIf { picked.size > ChatPictures.MAX_ITEMS })?.let(::toast)
            }
        }
    }

    private fun requestChat(text: String, with: List<ChatAttachment> = emptyList(), again: Boolean = false) {
        val id = chatId
        val known = chatKnown
        chatSlow = false
        fun call(path: String, body: JSONObject?, timeoutMs: Int): Iris.Reply? = try {
            Iris.call(path, method = if (body == null) "GET" else "POST", body = body?.toString()?.toByteArray(Charsets.UTF_8),
                deviceKey = Iris.deviceKey(this), timeoutMs = timeoutMs)
        } catch (_: IOException) {
            null
        }
        // An answer for a chat that was left (New chat, another one opened) is not put into the one on the screen.
        fun here(done: () -> Unit) = runOnUiThread { if (!isDestroyed && !isFinishing && chatId == id) done() }
        thread {
            val result = ChatAsk(
                post = { said, chat ->
                    if (with.isEmpty()) call("/api/v1/chat", JSONObject().put("text", said).put("lang", "en").put("chat_id", chat), ChatAsk.POST_MS)
                    else call(ChatPictures.PATH, ChatPictures.body(said, chat, with), ChatAsk.POST_MS)
                },
                get = { path -> if (isDestroyed) null else call(path, null, 8_000) },
                sleep = { Thread.sleep(it) },
                slow = { here { chatSlow = true } },
            ).run(text, id, known, again)
            here {
                chatSlow = false
                chatKnown = result.count
                ai = result.json?.let(ai::applyReply) ?: ai.applyError(result.status,
                    if (with.isNotEmpty() && result.status in listOf(404, 405)) ChatPictures.UPDATE_PC else result.reason)
            }
        }
    }

    /** Approve or Deny tapped inside the chat: the same request Home sends. The line in the chat is written only when the PC took the answer. */
    private val taskViews = androidx.compose.runtime.mutableStateMapOf<String, TaskView>()
    private var activeTask by mutableStateOf("")
    private val asking = mutableSetOf<String>()

    /** While a question is being answered or a task is being done, the screen follows it closely; otherwise nothing is asked. */
    private val taskTick = object : Runnable {
        override fun run() {
            followTasks()
            if (ai.sending) statusPoll.refresh()
            handler.postDelayed(this, TASK_TICK_MS)
        }
    }

    private fun followTasks() {
        for (id in (ai.tasks.takeLast(5) + activeTask).toSet()) {
            if (id.isEmpty() || taskViews[id]?.ended == true || !asking.add(id)) continue
            request("/api/v1/agent/tasks/$id", timeoutMs = 5_000) { reply ->
                asking.remove(id)
                val view = if (reply?.status == 404) TaskView.missing(id) else TaskView.parse(id, reply.json())
                if (view != null) taskViews[id] = view
            }
        }
    }

    private val taskActions = TaskActions(
        answer = { task, approval, allow -> onTask(task, "answer", JSONObject().put("approval_id", approval).put("allow", allow)) },
        stop = { task -> onTask(task, "stop", JSONObject()) },
        retry = { task -> onTask(task, "retry", JSONObject()) },
    )

    private fun onTask(task: String, what: String, body: JSONObject) = request("/api/v1/agent/tasks/$task/$what", body) { reply ->
        val json = try { reply?.body?.let(::JSONObject) } catch (_: JSONException) { null }  // a refusal says why
        val new = json?.optString("task_id").orEmpty()
        if (reply == null || reply.status !in 200..299) toast(json?.optString("error")?.takeIf { it.isNotBlank() } ?: "Your PC didn't take that. Check it is connected, then try again.")
        else if (what == "retry" && new.isNotEmpty()) { ai = ai.retriedTask(task, new); if (activeTask == task) activeTask = new }
        followTasks()
    }

    private fun answerInChat(id: String, allow: Boolean) {
        val asked = (home as? HomeState.Ready)?.pending?.takeIf { it.id == id } ?: return
        val chat = chatId
        request("/api/v1/approve", JSONObject().put("id", id).put("allow", allow)) { reply ->
            if (reply != null && reply.status in 200..299) {
                if (chatId == chat) ai = ai.answered(asked, allow)
            } else {
                Toast.makeText(this, APPROVAL_NOT_SENT, Toast.LENGTH_LONG).show()
            }
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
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
                    ?.removePrefix("CHOOSE_DELIVERY: ")?.take(240) ?: PcProblem.of(reply.status))
            })
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    /** A new Claude Code task on the PC (the dialog showing the task was the confirm; the body is never logged). */
    private fun startClaudeTask(task: String, done: (SendOutcome) -> Unit) {
        request("/api/v1/claude/start", ClaudeCodexModel.startBody(task), timeoutMs = 120_000) { reply ->
            done(ClaudeCodexModel.startOutcome(reply?.status, reply?.body))
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    /** The owner's answer to a waiting Claude Code or Codex prompt, the same POST /claude/approve the notification buttons make. */
    private fun answerAgentPrompt(body: JSONObject, done: (SendOutcome) -> Unit) {
        request("/claude/approve", body) { reply ->
            val json = try { reply?.body?.let { JSONObject(it) } } catch (_: JSONException) { null }
            done(when {
                reply == null -> SendOutcome(false, message = "Couldn't reach the PC.")
                reply.status in 200..299 && json?.optBoolean("ok") == true -> SendOutcome(true, message = "Sent to the PC.")
                else -> SendOutcome(false, message = json?.optString("error")?.takeIf { it.isNotBlank() }?.take(300)
                    ?: PcProblem.of(reply.status))
            })
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    private fun post(path: String, body: JSONObject, failure: String = "Your PC didn't make that change. Check it is connected, then try again.") {
        request(path, body) { reply ->
            if (reply == null || reply.status !in 200..299 || reply.json()?.has("error") == true) Toast.makeText(this, failure, Toast.LENGTH_LONG).show()
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    private fun request(
        path: String,
        body: JSONObject? = null,
        timeoutMs: Int = 30_000,
        shouldStart: () -> Boolean = { true },
        done: (Iris.Reply?) -> Unit,
    ) {
        thread {
            val reply = try {
                if (shouldStart()) Iris.call(
                    path,
                    method = if (body == null) "GET" else "POST",
                    body = body?.toString()?.toByteArray(Charsets.UTF_8),
                    deviceKey = Iris.deviceKey(this),
                    timeoutMs = timeoutMs,
                ) else null
            } catch (_: IOException) {
                null
            }
            runOnUiThread { if (!isDestroyed && !isFinishing) done(reply) }
        }
    }

    private fun Iris.Reply?.json(): JSONObject? {
        if (this == null || status !in 200..299) return null
        return try {
            JSONObject(body)
        } catch (_: JSONException) {
            null
        }
    }

    private fun talk() {
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            // Ask now (a real Android prompt); onRequestPermissionsResult explains if it stays off.
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 2)
            return
        }
        if (home.pcOffline) toast("Can't reach your PC right now, so Iris may not be able to answer.")
        ContextCompat.startForegroundService(this, Intent(this, JarvisService::class.java).setAction("talk"))
    }

    /** Signs in with the PIN saved on the PC (the PC checks the grant and that its helper is set up); says what happened. */
    private fun unlockPc() {
        toast("Unlocking the PC\u2026")
        request("/api/v1/control", JSONObject().put("action", "unlock").put("confirmed", true), timeoutMs = 60_000) { reply ->
            val json = reply.json()
            val detail = json?.optString("detail").orEmpty().ifBlank { json?.optString("error").orEmpty() }
            runOnUiThread {
                toast(when {
                    reply == null -> "Couldn't reach the PC."
                    reply.status in 200..299 && json?.optBoolean("ok", true) != false -> "PC unlocked."
                    else -> "Unlock failed: " + detail.ifBlank { PcProblem.of(reply.status) }.take(160)
                })
            }
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    private fun switchPcUser(account: String) {
        toast("Switching to $account\u2026")
        request("/api/v1/control", JSONObject().put("action", "switch").put("account", account).put("confirmed", true), timeoutMs = 90_000) { reply ->
            val json = reply.json()
            val detail = json?.optString("detail").orEmpty().ifBlank { json?.optString("error").orEmpty() }
            runOnUiThread {
                toast(when {
                    reply == null -> "Couldn't reach the PC."
                    reply.status in 200..299 && json?.optBoolean("ok", true) != false -> "Switched to $account."
                    else -> "Switch failed: " + detail.ifBlank { PcProblem.of(reply.status) }.take(160)
                })
            }
            if (lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) statusPoll.refresh()
        }
    }

    /** PC tools > Clipboard: the phone's text to the PC, only when tapped (the same native path the old web page used). */
    private fun sendClipboardToPc() {
        val text = PhoneClipboard.read(this)
        if (text == null) { toast("The phone's clipboard is empty."); return }
        Thread {
            val status = try { PhoneClipboard.sendToPc(this, text) }
                catch (e: java.io.IOException) { "Couldn't reach the PC." }
                catch (e: Exception) { "Couldn't send the clipboard: ${e.message ?: "unknown error"}" }
            runOnUiThread { toast(status) }
        }.start()
    }

    private fun getClipboardFromPc() {
        Thread {
            val status = try { PhoneClipboard.getFromPc(this) }
                catch (e: java.io.IOException) { "Couldn't reach the PC." }
                catch (e: Exception) { "Couldn't get the PC's clipboard: ${e.message ?: "unknown error"}" }
            runOnUiThread { toast(status) }
        }.start()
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
        val oldAddress = Iris.base
        val pairingDropped = Iris.setAddress(this, address)
        overview.value = readOverview()
        if (oldAddress == Iris.base) return pairingDropped
        if (pairingDropped) { SetupActivity.addPc(this); return false }  // the new PC is paired next; the old one stays saved
        if (followPc()) return false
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
            paired = Iris.deviceKey(this) != null,
            wakeModelMissing = !HeyIrisModel.present(this),
            pcAddress = Iris.base,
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
        val connection = AndroidUpdates.openLatest("Iris-Android", BuildConfig.VERSION_NAME)
        try {
            val status = connection.responseCode
            val releases = if (status == HttpURLConnection.HTTP_OK) {
                val body = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                updateReleases(body)
            } else null
            return AndroidUpdates.evaluate(BuildConfig.VERSION_NAME, status, releases)
        } finally {
            connection.disconnect()
        }
    }
}
