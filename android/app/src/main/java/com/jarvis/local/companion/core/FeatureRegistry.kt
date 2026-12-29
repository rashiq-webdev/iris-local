package com.jarvis.local.companion

import com.jarvis.local.Branding

enum class FeatureCategory(val label: String) {
    INTELLIGENCE("Intelligence"), REMOTE_PC("Remote PC"), CONNECT("${Branding.ASSISTANT} Connect"),
    PRODUCTIVITY("Productivity"), SAFETY("Safety"),
}

/**
 * Where a feature opens. Only screens/tabs/deep links of this app or a local action id: never a shell command.
 * - Tab: a tab of the native shell (AppShellActivity): home, ai, devices, activity, settings.
 * - Screen: a native screen: ai_hub (AiHubActivity), this_phone (ThisPhoneActivity), lock_control (LockControlActivity).
 * - Classic: a tab of the classic web UI (MainActivity.internalTab): live, screen, pc, home.
 * - DeepLink: an https/jarvis link the app already handles.
 * - LocalAction: an action of this app (see [LocalActions]); the overlay/access lanes implement the handlers.
 */
sealed interface FeatureTarget {
    data class Tab(val tab: String) : FeatureTarget
    data class Screen(val screen: String) : FeatureTarget
    data class Classic(val tab: String) : FeatureTarget
    data class DeepLink(val uri: String) : FeatureTarget
    data class LocalAction(val actionId: String) : FeatureTarget
}

/** Ids with the old name ("pause_jarvis", "ask_jarvis", "jarvis_live") are saved in favourites and gestures and sent by the PC: they stay. */
object LocalActions {
    const val PAUSE_IRIS = "pause_jarvis"
    const val EMERGENCY_STOP = "emergency_stop"
    const val MUTE_ASSISTANT = "mute_assistant"
    const val STOP_REQUEST = "stop_request"
    const val TALK = "talk"
    val ALL = setOf(PAUSE_IRIS, EMERGENCY_STOP, MUTE_ASSISTANT, STOP_REQUEST, TALK)
}

enum class Availability { AVAILABLE, NEEDS_PC, NEEDS_GRANT, NEEDS_PERMISSION, EXPERIMENTAL, UNAVAILABLE }

/** Android settings-level access a feature may need beyond runtime permissions. */
enum class AccessKind(val label: String) {
    NOTIFICATION_LISTENER("Notification access"), ACCESSIBILITY("Accessibility access"),
    OVERLAY("Display over other apps"), POST_NOTIFICATIONS("Notifications"),
}

/**
 * What a feature depends on. [grants] are the PC-side grant ids of app_devices.py (e.g. "camera", "files.read");
 * all must be held. [permissions] are Android runtime permission names. [switches] are in-app switches
 * (ids in [DeviceSnapshot.switchesOn]).
 */
data class Capability(
    val needsPc: Boolean = false,
    val grants: Set<String> = emptySet(),
    val permissions: Set<String> = emptySet(),
    val access: Set<AccessKind> = emptySet(),
    val switches: Set<String> = emptySet(),
) {
    companion object { val LOCAL = Capability() }
}

data class Feature(
    val id: String,
    val title: String,
    val category: FeatureCategory,
    val capability: Capability,
    val stable: Boolean,
    val target: FeatureTarget,
    val summary: String = "",
    val keywords: List<String> = emptyList(),
)

data class FeatureStatus(val availability: Availability, val reason: String) {
    val usable get() = availability == Availability.AVAILABLE || availability == Availability.EXPERIMENTAL
}

/**
 * The real state a feature's availability is computed from. [grants] is null when this phone doesn't know its
 * grants (the PC checks them when the feature is used); [pcReachable] is null when unknown.
 */
data class DeviceSnapshot(
    val paired: Boolean = false,
    val pcReachable: Boolean? = null,
    val grants: Set<String>? = null,
    val permissions: Set<String> = emptySet(),
    val access: Set<AccessKind> = emptySet(),
    val switchesOn: Set<String> = emptySet(),
)

object FeatureRegistry {
    private const val MIC = "android.permission.RECORD_AUDIO"
    private val PC = Capability(needsPc = true)
    private fun pc(vararg grants: String, switches: Set<String> = emptySet(), permissions: Set<String> = emptySet(),
                   access: Set<AccessKind> = emptySet()) =
        Capability(needsPc = true, grants = grants.toSet(), switches = switches, permissions = permissions, access = access)

    private fun f(id: String, title: String, category: FeatureCategory, capability: Capability, stable: Boolean,
                  target: FeatureTarget, summary: String = "", vararg keywords: String) =
        Feature(id, title, category, capability, stable, target, summary, keywords.toList())

    private val I = FeatureCategory.INTELLIGENCE
    private val R = FeatureCategory.REMOTE_PC
    private val C = FeatureCategory.CONNECT
    private val P = FeatureCategory.PRODUCTIVITY
    private val S = FeatureCategory.SAFETY

    /** Every user-facing feature that exists today. Partly built ones are stable = false. */
    val ALL: List<Feature> = listOf(
        // Intelligence
        f("ask_jarvis", "Ask ${Branding.ASSISTANT}", I, Capability.LOCAL, true, FeatureTarget.Tab("ai"), "Type a question or task", "chat", "ask", "assistant"),
        f("voice_assistant", "Voice assistant", I, Capability(permissions = setOf(MIC)), true, FeatureTarget.LocalAction(LocalActions.TALK),
            "Say ${Branding.WAKE_PHRASE} or tap to talk", "voice", "talk", "hey iris", "wake"),
        f("jarvis_live", Branding.LIVE, I, Capability(needsPc = true, permissions = setOf(MIC)), true, FeatureTarget.Screen("iris_live"),
            "Live voice call with ${Branding.ASSISTANT} on your PC", "call", "live", "voice call"),
        f("chat_history", "Chat history", I, Capability.LOCAL, true, FeatureTarget.Tab("ai"), "Your earlier chats", "history", "conversations"),
        f("ai_hub", "AI Hub", I, pc("models"), true, FeatureTarget.Screen("ai_hub"), "Models on your PC", "models", "download", "ollama"),
        f("model_selection", "Model selection", I, pc("models"), true, FeatureTarget.Screen("ai_hub"), "Choose the everyday brain", "brain", "switch model"),
        f("brain_profiles", "Brain profiles", I, PC, false, FeatureTarget.Screen("ai_hub"), "Per-task brain presets (set on the PC)", "profile", "brain"),
        f("ai_security_lab", "AI Security Lab", I, pc("models"), false, FeatureTarget.Screen("ai_hub"), "Community models, trust checks and import", "security lab", "community", "import"),
        // Remote PC
        f("remote_desktop", "Remote desktop", R, pc("screen.view"), true, FeatureTarget.Screen("pc_live"), "See and use your PC screen", "screen", "desktop", "vnc"),
        f("privacy_mode", "Privacy Mode", R, pc("privacy"), true, FeatureTarget.Screen("pc_live"), "Hide the PC screen from onlookers", "privacy", "blank"),
        f("pc_files", "PC file manager", R, pc("files.read"), true, FeatureTarget.Tab("devices"), "Browse and download shared PC files", "files", "download", "folder"),
        f("pc_camera", "PC camera", R, pc("pc_cam"), false, FeatureTarget.Screen("pc_cam"), "Preview: see your PC camera", "camera", "webcam"),
        f("pc_microphone", "PC microphone", R, pc("pc_mic"), false, FeatureTarget.Screen("pc_mic"), "Preview: hear your PC microphone", "microphone", "mic"),
        f("pc_system_sound", "PC system sound", R, pc("pc_audio"), false, FeatureTarget.Screen("pc_sound"), "Preview: listen to PC sound", "audio", "sound", "speaker"),
        f("talk_through_pc", "Talk through PC", R, pc("pc_speak", permissions = setOf(MIC)), false, FeatureTarget.Screen("pc_talk"), "Preview: speak through the PC speakers", "speak", "announce"),
        f("pc_keyboard_trackpad", "PC keyboard and trackpad", R, pc("screen.input"), true, FeatureTarget.Screen("pc_live"), "Type and click on the PC from the phone", "keyboard", "trackpad", "mouse"),
        f("pc_status", "PC status", R, PC, true, FeatureTarget.Tab("devices"), "Battery, load and what the PC is doing", "status", "cpu", "battery"),
        f("power_controls", "Power controls", R, pc("pc.power"), true, FeatureTarget.Screen("lock_control"), "Lock, unlock or switch the PC account", "lock", "unlock", "power", "sleep"),
        // Iris Connect
        f("paired_devices", "Paired devices", C, PC, true, FeatureTarget.Tab("devices"), "Devices connected to ${Branding.ASSISTANT}", "devices", "pair"),
        f("phone_mirroring", "Phone mirroring", C, pc("mirror"), true, FeatureTarget.Tab("devices"), "Show this phone's screen on the PC", "mirror", "cast", "screen share"),
        // Sending a file lists the shared folders first (GET /api/v1/connect/files needs files.read), then uploads (files.write).
        f("file_transfer", "File transfer", C, pc("files.read", "files.write"), true, FeatureTarget.Tab("devices"), "Send files between phone and PC", "send file", "share", "transfer"),
        f("clipboard_sharing", "Clipboard sharing", C, pc("clipboard"), true, FeatureTarget.Tab("devices"), "Copy on one device, paste on the other", "clipboard", "copy", "paste"),
        f("keyboard_mouse_sharing", "Keyboard and mouse sharing", C, pc("input_share"), true, FeatureTarget.Tab("devices"), "Use one keyboard and mouse across devices", "keyboard", "mouse", "share"),
        f("notification_sync", "Notification sync", C,
            pc("notifications", switches = setOf("notifications-to-pc"), access = setOf(AccessKind.NOTIFICATION_LISTENER)),
            true, FeatureTarget.Screen("this_phone"), "Show phone notifications on the PC", "notifications", "sync"),
        f("media_controls", "Media controls", C, pc("continuity", switches = setOf("ring_media")), true, FeatureTarget.Tab("devices"), "Control phone music and ring the phone from the PC", "media", "music", "ring", "find phone"),
        f("network_status", "Network status", C, Capability.LOCAL, true, FeatureTarget.Tab("devices"), "Wi-Fi or mobile data and how the PC is reached", "network", "wifi", "tailscale"),
        // Productivity
        f("claude_activity", "Claude Code activity", P, pc("agents"), true, FeatureTarget.Screen("claude_codex"), "What Claude Code is doing", "claude", "code", "agent"),
        f("codex_activity", "Codex activity", P, pc("agents"), true, FeatureTarget.Screen("claude_codex"), "What Codex is doing", "codex", "agent"),
        f("developer_approvals", "Developer task approvals", P, pc("agents"), true, FeatureTarget.Screen("claude_codex"), "Allow or deny what Claude Code and Codex ask", "approve", "allow", "deny", "permission"),
        f("running_tasks", "Running tasks", P, pc("agents"), true, FeatureTarget.Tab("activity"), "Tasks working right now", "tasks", "running"),
        f("scheduled_tasks", "Scheduled tasks", P, PC, false, FeatureTarget.Tab("activity"), "Tasks planned for later", "schedule", "later", "cron"),
        f("reminders", "Reminders", P, Capability.LOCAL, false, FeatureTarget.Tab("activity"), "Reminders from ${Branding.ASSISTANT}", "reminder", "remind"),
        f("download_progress", "Download progress", P, pc("models"), true, FeatureTarget.Screen("ai_hub"), "Model downloads on your PC", "download", "progress"),
        f("personal_updates", "Personal updates", P, PC, false, FeatureTarget.Tab("activity"), "Briefings and updates ${Branding.ASSISTANT} gathers for you", "briefing", "updates", "digest"),
        // Safety
        f("pause_jarvis", "Pause ${Branding.ASSISTANT}", S, Capability.LOCAL, true, FeatureTarget.LocalAction(LocalActions.PAUSE_IRIS), "Stop listening until you resume", "pause", "stop listening"),
        f("emergency_stop", "Emergency stop", S, Capability.LOCAL, true, FeatureTarget.LocalAction(LocalActions.EMERGENCY_STOP), "Stop listening and cancel everything in progress", "panic", "kill", "stop all"),
        f("mute_assistant", "Mute assistant", S, Capability.LOCAL, true, FeatureTarget.LocalAction(LocalActions.MUTE_ASSISTANT), "${Branding.ASSISTANT} stops speaking", "mute", "silent"),
        f("stop_request", "Stop current request", S, Capability.LOCAL, true, FeatureTarget.LocalAction(LocalActions.STOP_REQUEST), "Cancel what ${Branding.ASSISTANT} is working on", "cancel", "stop"),
        f("device_revocation", "Device revocation", S, PC, false, FeatureTarget.Tab("devices"), "Revoke a device (done on your PC)", "revoke", "unpair", "lost phone"),
        f("privacy_settings", "Privacy settings", S, Capability.LOCAL, true, FeatureTarget.Screen("this_phone"), "What this phone shares and allows", "privacy", "permissions", "settings"),
    )

    private val byId = ALL.associateBy { it.id }

    fun get(id: String): Feature? = byId[id]
    fun isFeatureId(id: String) = id in byId

    /**
     * What the PC's alerts call their screens (TARGETS in jarvis_core/companion_events.py). Most are not feature ids, so such
     * an alert used to lose its button and open Home (2026-12-29). Home shows every request that waits for an answer.
     */
    val PC_TARGETS: Map<String, FeatureTarget> = mapOf(
        "approvals" to FeatureTarget.Tab("home"), "claude_code" to FeatureTarget.Screen("claude_codex"),
        "codex" to FeatureTarget.Screen("claude_codex"), "pc_status" to FeatureTarget.Tab("devices"),
        "tasks" to FeatureTarget.Tab("activity"), "reminders" to FeatureTarget.Tab("activity"),
        "models" to FeatureTarget.Screen("ai_hub"), "files" to FeatureTarget.Screen("pc_files"),
        "devices" to FeatureTarget.Tab("devices"), "security" to FeatureTarget.Tab("activity"),
        "briefing" to FeatureTarget.Tab("activity"), "chat" to FeatureTarget.Tab("ai"), "settings" to FeatureTarget.Tab("settings"),
    )

    /** Where an alert's button leads: the PC's name for a screen, or one of this app's features. Null: unknown, never guessed. */
    fun alertTarget(id: String): FeatureTarget? = PC_TARGETS[id] ?: byId[id]?.target
    fun inCategory(category: FeatureCategory) = ALL.filter { it.category == category }

    /** Availability from real state, in the order the user can act on it: pair, reach the PC, grant, permission, preview. */
    fun availability(feature: Feature, state: DeviceSnapshot): FeatureStatus {
        val cap = feature.capability
        if (cap.needsPc) {
            if (!state.paired) return FeatureStatus(Availability.NEEDS_PC, "Pair this phone with your PC first.")
            if (state.pcReachable == false) return FeatureStatus(Availability.NEEDS_PC, "Your PC can't be reached right now.")
        }
        val grants = state.grants
        if (cap.grants.isNotEmpty() && grants != null) {
            val missing = cap.grants.filter { it !in grants }
            if (missing.isNotEmpty()) {
                return FeatureStatus(Availability.NEEDS_GRANT, "Allow this phone to use ${missing.joinToString(", ")} in ${Branding.ASSISTANT} on your PC.")
            }
        }
        val permission = cap.permissions.firstOrNull { it !in state.permissions }
        if (permission != null) {
            return FeatureStatus(Availability.NEEDS_PERMISSION, "Allow ${permission.substringAfterLast('.').lowercase().replace('_', ' ')} for ${Branding.ASSISTANT} in Android settings.")
        }
        val access = cap.access.firstOrNull { it !in state.access }
        if (access != null) return FeatureStatus(Availability.NEEDS_PERMISSION, "Turn on ${access.label.lowercase()} for ${Branding.ASSISTANT} in Android settings.")
        val switch = cap.switches.firstOrNull { it !in state.switchesOn }
        if (switch != null) return FeatureStatus(Availability.NEEDS_PERMISSION, "Turn this on in ${Branding.ASSISTANT} settings on this phone.")
        if (!feature.stable) return FeatureStatus(Availability.EXPERIMENTAL, "Preview: still being built, may change.")
        if (cap.grants.isNotEmpty() && grants == null && cap.needsPc) {
            return FeatureStatus(Availability.AVAILABLE, "Your PC checks this phone's permission when you use it.")
        }
        return FeatureStatus(Availability.AVAILABLE, "")
    }

    fun availability(id: String, state: DeviceSnapshot): FeatureStatus =
        byId[id]?.let { availability(it, state) } ?: FeatureStatus(Availability.UNAVAILABLE, "Unknown feature.")
}
