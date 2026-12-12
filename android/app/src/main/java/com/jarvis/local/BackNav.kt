package com.jarvis.local

/** The full-screen layers AppShellActivity can stack over the tabs, bottom to top (the order they are drawn in). */
internal enum class BackLayer { IrisLive, PcLive, PcMic, PcSound, PcCam, PcTalk, ClaudeCodex, PcSenses, PcFiles, PcTools, Privacy, History, Help }

/** What the system Back button does when no screen handles it itself. */
internal sealed interface BackAction {
    data class CloseOverlay(val layer: BackLayer) : BackAction
    data object CloseActivity : BackAction
    data object GoHome : BackAction
    data object Exit : BackAction
}

internal object BackNav {
    /** The topmost open layer closes first; then the Activity section; then any other tab goes Home; only Home exits the app. */
    fun decide(open: Set<BackLayer>, activityOpen: Boolean, onHomeTab: Boolean): BackAction {
        open.maxByOrNull { it.ordinal }?.let { return BackAction.CloseOverlay(it) }
        return when {
            activityOpen -> BackAction.CloseActivity
            !onHomeTab -> BackAction.GoHome
            else -> BackAction.Exit
        }
    }
}
