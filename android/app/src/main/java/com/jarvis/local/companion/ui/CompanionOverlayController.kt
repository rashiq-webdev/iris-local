package com.jarvis.local.companion.ui

import android.animation.ValueAnimator
import android.app.AppOpsManager
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ComponentCallbacks
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.res.Configuration
import android.graphics.PixelFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowManager
import android.widget.Toast
import androidx.core.content.ContextCompat
import com.jarvis.local.Branding
import java.io.File

/**
 * Owns the orb's windows. Created by JarvisService when it starts running (no second service, no polling): it listens
 * for config changes, the overlay permission being revoked and screen/config changes, and creates the windows only
 * while the user has enabled the orb AND Android allows drawing over other apps.
 *
 * Windows: the orb (exactly orb-sized, never focusable, never takes touches outside its bounds), one panel window
 * (sized to the panel; no full-screen scrim; outside taps via FLAG_WATCH_OUTSIDE_TOUCH) that is focusable only while
 * the chat text field is active, and a small drag-to-dismiss target that exists only during a drag.
 * All methods are safe from any thread.
 */
class CompanionOverlayController(
    private val service: Service,
    private val hub: CompanionSignalHub,
    private val bridge: ServiceBridge,
    private val shortcuts: (() -> OrbConfig) -> ShortcutSource,
    private val updates: UpdateSource,
    private val configFile: File,
) : CompanionSignalHub.Listener, OrbView.Callbacks, PanelCallbacks {

    companion object {
        const val ACTION_CONFIG_CHANGED = "com.jarvis.local.companion.OVERLAY_CONFIG_CHANGED"
        private const val TAG = "JarvisCompanion"
        fun configFile(context: Context) = File(context.filesDir, "companion-overlay.json")

        /** Tell the running service to re-read the config (package-scoped: only this app can receive it). */
        fun notifyChanged(context: Context) {
            context.sendBroadcast(Intent(ACTION_CONFIG_CHANGED).setPackage(context.packageName))
        }
    }

    private val main = Handler(Looper.getMainLooper())
    private val windows = service.getSystemService(WindowManager::class.java)
    private val density = service.resources.displayMetrics.density

    private var config = OrbConfig.DISABLED
    private var ui = UiState(UiMode.HIDDEN)
    private var orbView: OrbView? = null
    private var panelView: CompanionPanelView? = null
    private var dismissView: View? = null
    private var orbParams: WindowManager.LayoutParams? = null
    private var panelParams: WindowManager.LayoutParams? = null
    private var imeHeight = 0
    private var dragStartX = 0
    private var dragStartY = 0
    private var dragDownX = 0f
    private var dragDownY = 0f
    private var dragging = false
    private var released = false
    private var settle: ValueAnimator? = null
    private var updatesWatch: AutoCloseable? = null
    private var lastUnread = 0
    private val chatLines = ArrayDeque<Pair<String, String>>()   // kept while the panel is closed, replayed when it opens
    private var registered = false
    private var opsWatching = false
    private val tickTask = Runnable { hub.tick() }

    private val configReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) { sync() }
    }
    private val componentCallbacks = object : ComponentCallbacks {
        override fun onConfigurationChanged(newConfig: Configuration) { main.post { if (orbView != null) relayout() } }
        @Deprecated("Deprecated in Java") override fun onLowMemory() {}
    }
    private val opsListener = AppOpsManager.OnOpChangedListener { _, _ -> sync() }

    // ------------------------------------------------------------------ lifecycle

    /** Start listening for config / permission changes. Does not draw anything by itself. */
    fun start() {
        main.post {
            if (registered || released) return@post
            registered = true
            ContextCompat.registerReceiver(service, configReceiver, IntentFilter(ACTION_CONFIG_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED)
            ContextCompat.registerReceiver(service, quickReceiver, IntentFilter(QuickActionResult.ACTION), ContextCompat.RECEIVER_NOT_EXPORTED)
            service.registerComponentCallbacks(componentCallbacks)
            try {
                val ops = service.getSystemService(AppOpsManager::class.java)
                ops.startWatchingMode(AppOpsManager.OPSTR_SYSTEM_ALERT_WINDOW, service.packageName, opsListener)
                opsWatching = true
            } catch (_: Exception) { }
            syncNow()
        }
    }

    /** Re-read the saved choice and the permission; add or remove the windows to match. */
    fun sync() { main.post { syncNow() } }

    /** Remove every window and release every listener (service stopping). */
    fun release() {
        main.post {
            released = true
            detach()
            if (registered) {
                registered = false
                try { service.unregisterReceiver(configReceiver) } catch (_: Exception) { }
                try { service.unregisterReceiver(quickReceiver) } catch (_: Exception) { }
                try { service.unregisterComponentCallbacks(componentCallbacks) } catch (_: Exception) { }
            }
            if (opsWatching) {
                opsWatching = false
                try { service.getSystemService(AppOpsManager::class.java).stopWatchingMode(opsListener) } catch (_: Exception) { }
            }
        }
    }

    private fun syncNow() {
        if (released) return
        config = OrbConfig.read(configFile)
        val permitted = try { Settings.canDrawOverlays(service) } catch (_: Exception) { false }
        val want = config.enabled && !config.paused && permitted
        if (!want) { detach(); return }
        if (orbView == null) attach() else { orbView?.configure(config.name, accentInt(), amoled(), config.gestures.doubleTapUsed); panelView?.bind(config); relayout() }
    }

    private fun attach() {
        val orb = OrbView(service, this)
        orb.alpha = alphaFor(UiMode.COLLAPSED)
        orb.configure(config.name, accentInt(), amoled(), config.gestures.doubleTapUsed)
        val size = orbSizePx()
        val params = baseParams(size, size, OrbUiMachine.traits(UiState(UiMode.COLLAPSED)), forOrb = true)
        try {
            windows.addView(orb, params)
        } catch (error: Exception) {
            // Permission withdrawn between the check and the call, or the system refused: stay off, no crash.
            android.util.Log.w(TAG, "orb could not be shown", error)
            orb.release(); return
        }
        orbView = orb; orbParams = params
        ui = UiState(UiMode.COLLAPSED)
        hub.listener = this
        hub.setPaired(bridge.paired())
        updatesWatch = try { updates.observe { main.post { refreshUnread(nudge = true) } } } catch (_: Exception) { null }
        lastUnread = 0
        refreshUnread(nudge = false)
        placeOrb(animate = false)
        onStateNow()
    }

    /** Remove everything and drop all references. Idempotent. */
    private fun detach() {
        main.removeCallbacks(tickTask)
        settle?.cancel(); settle = null
        if (hub.listener === this) hub.listener = null
        try { updatesWatch?.close() } catch (_: Exception) { }
        updatesWatch = null
        removeDismissTarget()
        removePanel()
        orbView?.let { v ->
            v.release()
            try { windows.removeViewImmediate(v) } catch (_: Exception) { }
        }
        orbView = null; orbParams = null
        ui = UiState(UiMode.HIDDEN)
        dragging = false; imeHeight = 0
    }

    // ------------------------------------------------------------------ signals from the service

    override fun onState(state: OrbState, signals: AssistantSignals) { main.post { onStateNow() } }
    override fun onLevel(level: Float) { main.post { orbView?.setLevel(level) } }
    override fun onReply(you: String?, reply: String) {
        main.post {
            rememberChat(config.name, reply)
            panelView?.appendChat(config.name, reply)
        }
    }
    override fun onAgentApprovals(items: List<AgentApproval>) {
        main.post {
            if (orbView == null) return@post
            panelView?.setAgentApprovals(items)
            apply(UiEvent.ApprovalChanged(hub.anyApproval))
        }
    }
    private fun rememberChat(role: String, text: String) { chatLines.addLast(role to text); while (chatLines.size > 30) chatLines.removeFirst() }
    override fun onApproval(summary: String?) {
        main.post {
            if (orbView == null) return@post
            panelView?.setApproval(summary)
            apply(UiEvent.ApprovalChanged(hub.anyApproval))
        }
    }

    private fun onStateNow() {
        val orb = orbView ?: return
        val state = hub.state
        val reduced = AnimationPolicy.reducedMotion(systemAnimatorScale(), config.reducedMotion)
        val anim = AnimationPolicy.decide(state, ui.mode != UiMode.HIDDEN, reduced, config.intensity.toPolicy())
        orb.setState(state, anim)
        panelView?.setState(state, hub.current.silentReason)
        // A finished "done" or error fades by itself: one timed re-check, not a loop.
        main.removeCallbacks(tickTask)
        hub.nextExpiry()?.let { main.postDelayed(tickTask, (it - System.currentTimeMillis()).coerceAtLeast(50)) }
    }

    private fun refreshUnread(nudge: Boolean) {
        val n = updates.unreadCount()
        val orb = orbView ?: return
        orb.setUnread(n)
        if (nudge && n > lastUnread && config.updateStyle == UpdateStyle.BADGE_PEEK) {
            orb.nudge(!AnimationPolicy.reducedMotion(systemAnimatorScale(), config.reducedMotion) && config.intensity != AnimationIntensity.OFF)
        }
        if (config.updateStyle == UpdateStyle.OFF) orb.setUnread(0)
        lastUnread = n
        if (ui.mode == UiMode.UPDATES) panelView?.setUpdates(updates.items(20))
    }

    // ------------------------------------------------------------------ gestures (OrbView.Callbacks)

    override fun dockedEdge(): Edge = config.placement(orientation()).edge

    override fun accessibleActions(): List<Pair<OrbAction, String>> = listOf(
        OrbAction.OPEN_PANEL to "Open shortcuts", OrbAction.VOICE to "Talk to ${config.name}", OrbAction.OPEN_CHAT to "Open chat",
        OrbAction.OPEN_UPDATES to "Open updates", OrbAction.CUSTOMIZE to "Customize", OrbAction.MINIMIZE to "Minimize",
    )

    override fun onAccessibilityAction(action: OrbAction) { main.post { perform(action) } }

    override fun onGesture(event: GestureEvent) {
        if (orbView == null) return
        if (ui.mode == UiMode.MINIMIZED) {
            if (event is GestureEvent.Tap || event is GestureEvent.DoubleTap || event is GestureEvent.BadgeTap || event is GestureEvent.LongPress) {
                apply(UiEvent.Restore); placeOrb(animate = true)
            }
            if (event !is GestureEvent.DragStart && event !is GestureEvent.DragMove && event !is GestureEvent.DragEnd) return
        }
        when (event) {
            GestureEvent.Tap -> perform(config.gestures.action(OrbGesture.TAP))
            GestureEvent.DoubleTap -> perform(config.gestures.action(OrbGesture.DOUBLE_TAP))
            GestureEvent.LongPress -> perform(config.gestures.action(OrbGesture.LONG_PRESS))
            GestureEvent.BadgeTap -> perform(config.gestures.action(OrbGesture.BADGE_TAP))
            GestureEvent.SwipeToEdge -> perform(config.gestures.action(OrbGesture.SWIPE_MINIMIZE))
            is GestureEvent.DragStart -> startDrag(event.x, event.y)
            is GestureEvent.DragMove -> moveDrag(event.x, event.y)
            is GestureEvent.DragEnd -> endDrag(event.x, event.y)
            GestureEvent.Cancelled -> { dragging = false; removeDismissTarget(); placeOrb(animate = false) }
        }
    }

    private fun perform(action: OrbAction) {
        when (action) {
            OrbAction.NONE -> {}
            OrbAction.VOICE -> {
                // The existing microphone loop does the listening; the orb never records and never keeps the mic on.
                val why = bridge.startVoice()
                if (why != null) toast("Can't listen now: $why")
            }
            OrbAction.MINIMIZE -> { apply(UiEvent.Open(action)); placeOrb(animate = true) }
            else -> {
                // A question is still waiting (you chose "Not now"): tapping the orb brings it back.
                if (ui.mode == UiMode.COLLAPSED && hub.anyApproval) apply(UiEvent.ApprovalChanged(true)) else apply(UiEvent.Open(action))
                if (ui.mode == UiMode.UPDATES) refreshUnread(nudge = false)
            }
        }
    }

    private fun startDrag(x: Float, y: Float) {
        val p = orbParams ?: return
        settle?.cancel()
        dragging = true; dragDownX = x; dragDownY = y; dragStartX = p.x; dragStartY = p.y
        if (ui.mode != UiMode.COLLAPSED && ui.mode != UiMode.MINIMIZED) apply(UiEvent.Collapse)
        showDismissTarget()
    }

    private fun moveDrag(x: Float, y: Float) {
        val p = orbParams ?: return
        if (!dragging) return
        val (area, _) = areaAndScreen()
        val pt = OrbGeometry.clamp(dragStartX + (x - dragDownX).toInt(), dragStartY + (y - dragDownY).toInt(), p.width, area)
        p.x = pt.x; p.y = pt.y
        updateOrb()
        dismissView?.alpha = if (inDismiss(p)) 1f else 0.55f
    }

    private fun endDrag(x: Float, y: Float) {
        val p = orbParams ?: return
        if (!dragging) return
        dragging = false
        val zoneHit = inDismiss(p)
        removeDismissTarget()
        if (zoneHit) { hideOrb(); return }
        val (area, screen) = areaAndScreen()
        val placement = OrbGeometry.placementFor(p.x, p.y, p.width, area)
        val orientation = Orientation.of(screen.width, screen.height)
        mutate { it.withPlacement(orientation, placement) }
        placeOrb(animate = true)
    }

    /** The user dropped the orb on the dismiss target: hide it until they turn it back on (settings, or the tile). */
    private fun hideOrb() {
        mutate { it.copy(paused = true) }
        detach()
        toast("${config.name} is hidden. Turn it back on in ${Branding.ASSISTANT} > Settings > Floating orb.")
    }

    // ------------------------------------------------------------------ UI state

    private fun apply(event: UiEvent) {
        if (orbView == null) return
        ui = OrbUiMachine.reduce(ui, event)
        render()
    }

    private fun render() {
        val orb = orbView ?: return
        val traits = OrbUiMachine.traits(ui)
        orb.alpha = alphaFor(ui.mode)
        if (!traits.panel) { removePanel(); placeOrb(animate = false); onStateNow(); return }
        val panel = panelView ?: createPanel() ?: return
        panel.showMode(ui.mode, ui.inputActive)
        when (ui.mode) {
            UiMode.PANEL -> panel.setShortcuts(shortcuts { config }.shortcuts())
            UiMode.UPDATES -> panel.setUpdates(updates.items(20))
            UiMode.APPROVAL -> { panel.setApproval(hub.pendingApproval); panel.setAgentApprovals(hub.agentApprovals) }
            else -> {}
        }
        panel.setState(hub.state, hub.current.silentReason)
        positionPanel(traits)
        if (ui.mode == UiMode.CHAT && ui.inputActive) panel.postDelayed({ panelView?.raiseKeyboard() }, 150)
        if (ui.mode == UiMode.CHAT && !ui.inputActive) panel.hideKeyboard()
        onStateNow()
    }

    private fun createPanel(): CompanionPanelView? {
        val panel = CompanionPanelView(service, this)
        panel.bind(config)
        chatLines.forEach { (role, text) -> panel.appendChat(role, text) }
        val params = baseParams(10, 10, OrbUiMachine.traits(ui), forOrb = false)
        return try {
            windows.addView(panel, params)
            panelView = panel; panelParams = params; panel
        } catch (error: Exception) {
            android.util.Log.w(TAG, "panel could not be shown", error)
            panel.release(); ui = UiState(UiMode.COLLAPSED); null
        }
    }

    private fun removePanel() {
        val v = panelView ?: return
        panelView = null; panelParams = null
        v.hideKeyboard(); v.release()
        try { windows.removeViewImmediate(v) } catch (_: Exception) { }
        imeHeight = 0
    }

    // ------------------------------------------------------------------ PanelCallbacks

    override fun onShortcut(shortcut: Shortcut) {
        if (!shortcut.usable) { panelView?.setStatusMessage("${shortcut.label}: ${shortcut.unavailableReason}"); return }
        panelView?.setStatusMessage(null)
        when (shortcut.id) {
            "chat" -> apply(UiEvent.Open(OrbAction.OPEN_CHAT))
            "voice" -> { apply(UiEvent.Collapse); perform(OrbAction.VOICE) }
            "updates" -> perform(OrbAction.OPEN_UPDATES)
            "customize" -> apply(UiEvent.Open(OrbAction.CUSTOMIZE))
            "open_app" -> { apply(UiEvent.Collapse); bridge.openApp(null) }
            "hide" -> hideOrb()
            else -> if (QuickActionCatalog.byId(shortcut.id) != null) runQuick(QuickActionCatalog.byId(shortcut.id)!!) else CoreAdapters.featureId(shortcut.id)?.let { id ->
                when (CoreAdapters.localAction(id)) {
                    com.jarvis.local.companion.LocalActions.TALK -> { apply(UiEvent.Collapse); perform(OrbAction.VOICE) }
                    com.jarvis.local.companion.LocalActions.STOP_REQUEST -> onStop()
                    com.jarvis.local.companion.LocalActions.EMERGENCY_STOP -> onEmergencyStop()
                    com.jarvis.local.companion.LocalActions.PAUSE_JARVIS -> { bridge.setMuted(true); panelView?.setStatusMessage("Listening is paused. Use Resume listening to continue.") }
                    null -> { apply(UiEvent.Collapse); bridge.openApp(id) }   // opens the app at that feature; the app asks as usual
                    else -> panelView?.setStatusMessage("${shortcut.label} isn't available from the orb")
                }
            }
        }
    }

    private val quickConfirm = QuickConfirm()

    /** A one-tap action done from the panel itself (no app opened). Consequential ones ask first (tap again to confirm). */
    private fun runQuick(spec: QuickActionSpec) {
        if (!quickConfirm.tap(spec)) { panelView?.setStatusMessage("${spec.confirm} Tap ${spec.label} again to confirm."); return }
        panelView?.setStatusMessage("${spec.label}…")
        if (spec.foreground) {
            // The panel is focusable (so Back reaches it): while it has focus the helper activity never gets window focus and
            // the action (clipboard read, file picker) waits forever. Real phone 2026-12-07. Give focus up for this action.
            releasePanelFocus()
            try { service.startActivity(CompanionActionActivity.intent(service, spec)) }
            catch (_: Exception) { panelView?.setStatusMessage("${spec.label}: Android didn't let this run from here. Open the app and try again.") }
            return
        }
        Thread({
            val result = try { spec.run(service) } catch (e: Exception) { QuickResult("Couldn't do that: ${e.message ?: "unknown error"}") }.bounded()
            main.post { panelView?.setResult(result.message, result.lines) }
        }, "jarvis-quick-action").start()
    }

    private val quickReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val message = intent.getStringExtra(QuickActionResult.EXTRA_MESSAGE) ?: return
            val lines = intent.getStringArrayExtra(QuickActionResult.EXTRA_LINES)?.toList().orEmpty()
            main.post { panelView?.setResult(message, lines); if (panelView != null) positionPanel(OrbUiMachine.traits(ui)) }
        }
    }

    override fun onBack() { apply(UiEvent.Back); if (ui.mode == UiMode.COLLAPSED) placeOrb(animate = false) }
    override fun onClose() { apply(UiEvent.Collapse) }
    override fun onApprovalLater() { apply(UiEvent.Defer); placeOrb(animate = false); toast("Still waiting for your OK. Tap the orb to answer.") }
    override fun onSend(text: String) { rememberChat("You", text); bridge.sendText(text.take(2000)) }
    override fun onApproval(allow: Boolean) { if (!hub.answerApproval(allow)) panelView?.setStatusMessage("That question was already answered.") }
    override fun onStop() { bridge.stopAll(); panelView?.setStatusMessage("Stopped.") }
    override fun onEmergencyStop() {
        // Mute the microphone loop and cancel what this phone started (guarded steps, no network), then ask the PC to pause. The
        // PC's own permission check decides the pause (the orb has no extra rights); resuming the PC is done on the PC.
        EmergencyStop.stopPhone(bridge.stopAll, bridge.setMuted)
        Thread {
            val outcome = EmergencyStop.pausePc(bridge.pausePc)
            main.post { panelView?.setStatusMessage(EmergencyStop.message(outcome)) }
        }.start()
    }
    override fun onResumeListening() { bridge.setMuted(false); panelView?.setStatusMessage(null) }
    override fun onAgentOption(item: AgentApproval, option: Pair<String, String>) {
        // Same path as the notification buttons (ActionReceiver -> the PC's /claude/approve, where the PC decides).
        if (item.question != null) bridge.answerAgent(item.id, null, item.question, option.second)
        else bridge.answerAgent(item.id, option.first, null, null)
        hub.onAgentApprovals(hub.agentApprovals.filter { it.id != item.id })
    }
    override fun onOpenApp() { apply(UiEvent.Collapse); bridge.openApp(null) }
    override fun onMarkRead(id: String) { updates.markRead(id) }
    override fun onMarkAllRead() { updates.markAllRead() }
    override fun onInputFocus(active: Boolean) { apply(UiEvent.InputFocus(active)) }
    override fun onImeHeight(px: Int) {
        if (px == imeHeight) return
        imeHeight = px
        if (ui.mode == UiMode.CHAT) positionPanel(OrbUiMachine.traits(ui))
    }
    override fun onConfig(change: (OrbConfig) -> OrbConfig) {
        mutate(change)
        orbView?.configure(config.name, accentInt(), amoled(), config.gestures.doubleTapUsed)
        panelView?.bind(config)
        relayout(); onStateNow()
    }
    override fun onOpenFullSettings() { apply(UiEvent.Collapse); bridge.openApp("companion_settings") }
    override fun destinationFor(text: String): Destination = bridge.destination(text)

    // ------------------------------------------------------------------ geometry and windows

    private fun areaAndScreen(): Pair<IntRect, IntRect> {
        val screen: IntRect
        val insets: IntRect
        if (Build.VERSION.SDK_INT >= 30) {
            val m = windows.currentWindowMetrics
            val b = m.bounds
            screen = IntRect(b.left, b.top, b.right, b.bottom)
            val i = m.windowInsets.getInsetsIgnoringVisibility(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            insets = IntRect(i.left, i.top, i.right, i.bottom)
        } else {
            val dm = android.util.DisplayMetrics()
            @Suppress("DEPRECATION") windows.defaultDisplay.getRealMetrics(dm)
            screen = IntRect(0, 0, dm.widthPixels, dm.heightPixels)
            val res = service.resources
            fun dimen(name: String): Int { val id = res.getIdentifier(name, "dimen", "android"); return if (id > 0) res.getDimensionPixelSize(id) else 0 }
            insets = IntRect(0, dimen("status_bar_height"), 0, dimen("navigation_bar_height"))
        }
        return OrbGeometry.usableArea(screen, insets, (8 * density).toInt()) to screen
    }

    private fun orientation(): Orientation { val (_, s) = areaAndScreen(); return Orientation.of(s.width, s.height) }

    private fun orbSizePx() = (config.sizeDp * density).toInt()

    /** Put the orb where the saved placement says (per orientation); minimized orbs hang half off the edge. */
    private fun placeOrb(animate: Boolean) {
        val p = orbParams ?: return
        val (area, screen) = areaAndScreen()
        val size = orbSizePx()
        p.width = size; p.height = size
        val hang = if (ui.mode == UiMode.MINIMIZED) (size * 0.55f).toInt() else 0
        val pt = OrbGeometry.positionFor(config.placement(Orientation.of(screen.width, screen.height)), size, area, hang)
        val reduced = AnimationPolicy.reducedMotion(systemAnimatorScale(), config.reducedMotion)
        settle?.cancel()
        if (!animate || reduced || orbView?.isShown != true) { p.x = pt.x; p.y = pt.y; updateOrb(); return }
        val fromX = p.x; val fromY = p.y
        settle = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 160
            addUpdateListener { v ->
                val f = v.animatedValue as Float
                p.x = fromX + ((pt.x - fromX) * f).toInt(); p.y = fromY + ((pt.y - fromY) * f).toInt(); updateOrb()
            }
            start()
        }
    }

    /** Size, accent, orientation or split-screen changed: lay everything out again. */
    private fun relayout() {
        val orb = orbView ?: return
        orb.alpha = alphaFor(ui.mode)
        placeOrb(animate = false)
        if (panelView != null) positionPanel(OrbUiMachine.traits(ui))
    }

    private fun updateOrb() {
        val v = orbView ?: return; val p = orbParams ?: return
        try { windows.updateViewLayout(v, p) } catch (_: Exception) { handleWindowFailure() }
    }

    private fun releasePanelFocus() {
        val v = panelView ?: return; val p = panelParams ?: return
        p.flags = p.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM
        try { windows.updateViewLayout(v, p) } catch (_: Exception) { handleWindowFailure() }
    }

    private fun positionPanel(traits: WindowTraits) {
        val v = panelView ?: return; val p = panelParams ?: return; val orbP = orbParams ?: return
        val (area, _) = areaAndScreen()
        val orbRect = IntRect(orbP.x, orbP.y, orbP.x + orbP.width, orbP.y + orbP.height)
        val onRight = orbRect.centerX >= area.centerX
        val gap = (6 * density).toInt()
        val panelArea = if (onRight) area.copy(right = maxOf(area.left, minOf(area.right, orbRect.left - gap)))
        else area.copy(left = minOf(area.right, maxOf(area.left, orbRect.right + gap)))
        val heightDp = when (ui.mode) { UiMode.CHAT -> 400; UiMode.UPDATES -> 420; UiMode.APPROVAL -> 340; UiMode.CUSTOMIZE -> 480; else -> OrbGeometry.gridPanelHeightDp((area.height / density).toInt()) }
        val maxW = (340 * density).toInt()
        val usable = if (panelArea.width >= (220 * density).toInt()) panelArea else area   // a very narrow window: cover the orb
        val rect = if (ui.mode == UiMode.CHAT && ui.inputActive)
            OrbGeometry.chatRect(area, minOf(maxW, area.width), (heightDp * density).toInt(), imeHeight, maxW)
        else OrbGeometry.panelRect(orbRect, minOf(maxW, usable.width), (heightDp * density).toInt(), usable, 0, maxW)
        p.x = rect.left; p.y = rect.top; p.width = rect.width; p.height = rect.height
        p.flags = flagsFor(traits, forOrb = false, secure = ui.mode == UiMode.APPROVAL || ui.mode == UiMode.UPDATES)
        try { windows.updateViewLayout(v, p) } catch (_: Exception) { handleWindowFailure() }
    }

    private fun baseParams(w: Int, h: Int, traits: WindowTraits, forOrb: Boolean) = WindowManager.LayoutParams(
        w, h, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, flagsFor(traits, forOrb), PixelFormat.TRANSLUCENT,
    ).apply {
        gravity = Gravity.TOP or Gravity.START
        softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING
        if (Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        title = "${Branding.ASSISTANT} orb"   // read out by screen readers as the overlay window name
    }

    private fun flagsFor(t: WindowTraits, forOrb: Boolean, secure: Boolean = false): Int {
        var f = WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
        // Not focusable (the default for everything): the window never takes keys and sits behind other apps' keyboards.
        // Focusable only while the chat field is active, so the keyboard can type into it.
        if (!t.focusable) f = f or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM
        if (t.watchOutside && !forOrb) f = f or WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH
        // Approvals and updates are kept out of screenshots and screen mirroring (MirrorService mirrors this phone to the PC).
        if (secure) f = f or WindowManager.LayoutParams.FLAG_SECURE
        return f
    }

    /** The window manager refused an update (permission revoked, window gone): remove everything quietly. */
    private fun handleWindowFailure() {
        if (!(try { Settings.canDrawOverlays(service) } catch (_: Exception) { false })) detach()
    }

    // ------------------------------------------------------------------ dismiss target (only while dragging)

    private fun showDismissTarget() {
        if (dismissView != null) return
        val (area, _) = areaAndScreen()
        val size = orbSizePx()
        val zone = OrbGeometry.dismissZone(area, size)
        val v = android.widget.TextView(service).apply {
            text = "✕"; textSize = 22f; gravity = Gravity.CENTER; setTextColor(0xFFFFB4AB.toInt()); alpha = 0.55f
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            background = android.graphics.drawable.GradientDrawable().apply { shape = android.graphics.drawable.GradientDrawable.OVAL; setColor(0xE60E1627.toInt()); setStroke((2 * density).toInt(), 0xFFFFB4AB.toInt()) }
        }
        val params = WindowManager.LayoutParams(size, size, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM, PixelFormat.TRANSLUCENT)
            .apply { gravity = Gravity.TOP or Gravity.START; x = zone.centerX - size / 2; y = zone.centerY - size / 2 }
        try { windows.addView(v, params); dismissView = v } catch (_: Exception) { }
    }

    private fun removeDismissTarget() {
        val v = dismissView ?: return
        dismissView = null
        try { windows.removeViewImmediate(v) } catch (_: Exception) { }
    }

    private fun inDismiss(p: WindowManager.LayoutParams): Boolean {
        val (area, _) = areaAndScreen()
        return OrbGeometry.inDismissZone(p.x, p.y, p.width, OrbGeometry.dismissZone(area, p.width))
    }

    // ------------------------------------------------------------------ small helpers

    /** Read the file, apply one change, write it back: the setup screen may have saved something since we last looked. */
    private fun mutate(change: (OrbConfig) -> OrbConfig) {
        config = change(OrbConfig.read(configFile)).sane()
        OrbConfig.write(configFile, config)
    }
    private fun toast(message: String) { main.post { try { Toast.makeText(service, message, Toast.LENGTH_SHORT).show() } catch (_: Exception) { } } }
    private fun accentInt() = config.accent.argb.toInt()
    private fun amoled() = config.surface == OrbSurface.AMOLED
    private fun alphaFor(mode: UiMode) = (config.opacityPercent / 100f) * (if (mode == UiMode.MINIMIZED) 0.6f else 1f)
    private fun systemAnimatorScale() = try {
        Settings.Global.getFloat(service.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f)
    } catch (_: Exception) { 1f }
    private fun AnimationIntensity.toPolicy() = this
}
