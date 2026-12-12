package com.jarvis.local.companion.ui

/** Which surface of the companion is showing. */
enum class UiMode { HIDDEN, COLLAPSED, MINIMIZED, PANEL, CHAT, UPDATES, APPROVAL, CUSTOMIZE }

data class UiState(
    val mode: UiMode = UiMode.COLLAPSED,
    /** The text field in the chat has asked for the keyboard (only then may the window take focus). */
    val inputActive: Boolean = false,
    /** Where to go back to when an approval or a sub-panel closes. */
    val returnTo: UiMode = UiMode.COLLAPSED,
)

sealed interface UiEvent {
    data class Open(val action: OrbAction) : UiEvent
    data object OpenPanel : UiEvent
    data object Collapse : UiEvent          // back to the small orb
    data object Minimize : UiEvent
    data object Restore : UiEvent
    data class InputFocus(val active: Boolean) : UiEvent
    data class ApprovalChanged(val pending: Boolean) : UiEvent
    data object Hide : UiEvent              // the user paused / dismissed the orb
    data object Show : UiEvent
    data object Back : UiEvent
    data object Defer : UiEvent             // "Not now" on an approval: shrink to the orb, the question stays pending
}

/** Window flags as plain facts; the Android layer maps them to WindowManager flags. */
data class WindowTraits(
    /** The window can take key focus: needed for the keyboard and so the Back key reaches an open panel. False for the
     *  collapsed/minimized orb and for an approval (Back does not dismiss a question): those never steal focus. */
    val focusable: Boolean,
    /** Tapping outside closes the surface (FLAG_WATCH_OUTSIDE_TOUCH). */
    val watchOutside: Boolean,
    /** The window is the full panel (true) or just the small orb (false). */
    val panel: Boolean,
    val visible: Boolean,
)

object OrbUiMachine {
    /** The orb that "appears" for an approval, over whatever the user was doing. */
    fun reduce(s: UiState, e: UiEvent): UiState = when (e) {
        UiEvent.Hide -> UiState(UiMode.HIDDEN, false, UiMode.COLLAPSED)
        UiEvent.Show -> if (s.mode == UiMode.HIDDEN) UiState(UiMode.COLLAPSED) else s
        else -> if (s.mode == UiMode.HIDDEN) s else reduceVisible(s, e)
    }

    private fun reduceVisible(s: UiState, e: UiEvent): UiState = when (e) {
        is UiEvent.Open -> when (e.action) {
            OrbAction.OPEN_PANEL -> UiState(UiMode.PANEL, false, UiMode.COLLAPSED)
            OrbAction.OPEN_CHAT -> UiState(UiMode.CHAT, false, UiMode.COLLAPSED)
            OrbAction.OPEN_UPDATES -> UiState(UiMode.UPDATES, false, UiMode.COLLAPSED)
            OrbAction.CUSTOMIZE -> UiState(UiMode.CUSTOMIZE, false, UiMode.COLLAPSED)
            OrbAction.MINIMIZE -> UiState(UiMode.MINIMIZED, false, UiMode.COLLAPSED)
            OrbAction.VOICE, OrbAction.NONE -> s          // voice is started by the service; the surface does not change
        }
        UiEvent.OpenPanel -> UiState(UiMode.PANEL, false, UiMode.COLLAPSED)
        UiEvent.Collapse -> if (s.mode == UiMode.APPROVAL) s else UiState(UiMode.COLLAPSED, false, UiMode.COLLAPSED)
        UiEvent.Minimize -> if (s.mode == UiMode.APPROVAL) s else UiState(UiMode.MINIMIZED, false, UiMode.COLLAPSED)
        UiEvent.Restore -> if (s.mode == UiMode.MINIMIZED) UiState(UiMode.COLLAPSED) else s
        is UiEvent.InputFocus -> if (s.mode == UiMode.CHAT) s.copy(inputActive = e.active) else s
        is UiEvent.ApprovalChanged ->
            if (e.pending) {
                if (s.mode == UiMode.APPROVAL) s else UiState(UiMode.APPROVAL, false, s.mode.takeIf { it != UiMode.MINIMIZED } ?: UiMode.COLLAPSED)
            } else if (s.mode == UiMode.APPROVAL) UiState(s.returnTo, false, UiMode.COLLAPSED) else s
        UiEvent.Back -> when {
            s.mode == UiMode.CHAT && s.inputActive -> s.copy(inputActive = false)   // first Back closes the keyboard
            s.mode == UiMode.APPROVAL -> s                                           // an approval is answered, not dismissed
            s.mode == UiMode.PANEL || s.mode == UiMode.CHAT || s.mode == UiMode.UPDATES || s.mode == UiMode.CUSTOMIZE ->
                UiState(UiMode.COLLAPSED)
            else -> s
        }
        UiEvent.Defer -> if (s.mode == UiMode.APPROVAL) UiState(UiMode.COLLAPSED, false, UiMode.COLLAPSED) else s
        UiEvent.Hide, UiEvent.Show -> s
    }

    fun traits(s: UiState): WindowTraits = when (s.mode) {
        UiMode.HIDDEN -> WindowTraits(focusable = false, watchOutside = false, panel = false, visible = false)
        UiMode.COLLAPSED, UiMode.MINIMIZED -> WindowTraits(false, false, panel = false, visible = true)
        UiMode.CHAT -> WindowTraits(focusable = true, watchOutside = true, panel = true, visible = true)
        UiMode.PANEL, UiMode.UPDATES, UiMode.CUSTOMIZE -> WindowTraits(true, true, panel = true, visible = true)  // focusable: Back closes it (F-3)
        UiMode.APPROVAL -> WindowTraits(false, false, panel = true, visible = true)   // outside tap must not dismiss a question
    }
}
