package com.jarvis.local.companion.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrbUiMachineTest {
    private fun run(start: UiState, vararg events: UiEvent) = events.fold(start) { s, e -> OrbUiMachine.reduce(s, e) }

    @Test fun collapsedOrbIsNeverFocusableAndNeverWatchesOutside() {
        val t = OrbUiMachine.traits(UiState(UiMode.COLLAPSED))
        assertFalse(t.focusable); assertFalse(t.watchOutside); assertFalse(t.panel); assertTrue(t.visible)
    }

    @Test fun onlyWindowsBackDismissesAreFocusable() {
        // Back can only reach a window that has key focus (found on the emulator, F-3); the collapsed/minimized orb and an
        // approval (answered, not dismissed) must never take focus from the app underneath.
        val dismissable = setOf(UiMode.PANEL, UiMode.CHAT, UiMode.UPDATES, UiMode.CUSTOMIZE)
        for (m in UiMode.values()) {
            for (input in listOf(false, true)) {
                assertEquals("$m $input", m in dismissable, OrbUiMachine.traits(UiState(m, input)).focusable)
                val back = OrbUiMachine.reduce(UiState(m, false), UiEvent.Back).mode
                if (m in dismissable) assertEquals(m.name, UiMode.COLLAPSED, back)
            }
        }
    }

    @Test fun inputFocusOnlyAppliesInChat() {
        assertFalse(run(UiState(UiMode.PANEL), UiEvent.InputFocus(true)).inputActive)
        val chat = run(UiState(), UiEvent.Open(OrbAction.OPEN_CHAT), UiEvent.InputFocus(true))
        assertEquals(UiMode.CHAT, chat.mode); assertTrue(chat.inputActive)
    }

    @Test fun backClosesKeyboardThenPanel() {
        val s = run(UiState(), UiEvent.Open(OrbAction.OPEN_CHAT), UiEvent.InputFocus(true), UiEvent.Back)
        assertEquals(UiMode.CHAT, s.mode); assertFalse(s.inputActive)
        assertEquals(UiMode.COLLAPSED, OrbUiMachine.reduce(s, UiEvent.Back).mode)
    }

    @Test fun gesturesOpenTheRightSurface() {
        assertEquals(UiMode.PANEL, run(UiState(), UiEvent.Open(OrbAction.OPEN_PANEL)).mode)
        assertEquals(UiMode.UPDATES, run(UiState(), UiEvent.Open(OrbAction.OPEN_UPDATES)).mode)
        assertEquals(UiMode.CUSTOMIZE, run(UiState(), UiEvent.Open(OrbAction.CUSTOMIZE)).mode)
        assertEquals(UiMode.MINIMIZED, run(UiState(), UiEvent.Open(OrbAction.MINIMIZE)).mode)
        assertEquals(UiMode.COLLAPSED, run(UiState(), UiEvent.Open(OrbAction.VOICE)).mode)
        assertEquals(UiMode.COLLAPSED, run(UiState(), UiEvent.Open(OrbAction.NONE)).mode)
    }

    @Test fun minimizedRestoresToCollapsed() {
        val s = run(UiState(), UiEvent.Minimize)
        assertEquals(UiMode.MINIMIZED, s.mode)
        assertEquals(UiMode.COLLAPSED, OrbUiMachine.reduce(s, UiEvent.Restore).mode)
        assertEquals(UiMode.COLLAPSED, OrbUiMachine.reduce(UiState(UiMode.COLLAPSED), UiEvent.Restore).mode)
    }

    @Test fun approvalTakesOverAndReturns() {
        var s = run(UiState(), UiEvent.OpenPanel, UiEvent.ApprovalChanged(true))
        assertEquals(UiMode.APPROVAL, s.mode)
        assertEquals(UiMode.PANEL, s.returnTo)
        assertFalse(OrbUiMachine.traits(s).watchOutside)             // an outside tap must not dismiss a question
        assertEquals(UiMode.APPROVAL, OrbUiMachine.reduce(s, UiEvent.Back).mode)
        assertEquals(UiMode.APPROVAL, OrbUiMachine.reduce(s, UiEvent.Collapse).mode)
        s = OrbUiMachine.reduce(s, UiEvent.ApprovalChanged(false))
        assertEquals(UiMode.PANEL, s.mode)
    }

    @Test fun approvalFromMinimizedReturnsToCollapsed() {
        val s = run(UiState(), UiEvent.Minimize, UiEvent.ApprovalChanged(true), UiEvent.ApprovalChanged(false))
        assertEquals(UiMode.COLLAPSED, s.mode)
    }

    @Test fun hiddenStaysHiddenUntilShown() {
        val h = run(UiState(), UiEvent.OpenPanel, UiEvent.Hide)
        assertEquals(UiMode.HIDDEN, h.mode)
        assertFalse(OrbUiMachine.traits(h).visible)
        assertEquals(UiMode.HIDDEN, run(h, UiEvent.OpenPanel, UiEvent.ApprovalChanged(true), UiEvent.Minimize).mode)
        assertEquals(UiMode.COLLAPSED, OrbUiMachine.reduce(h, UiEvent.Show).mode)
        assertEquals(UiMode.PANEL, OrbUiMachine.reduce(UiState(UiMode.PANEL), UiEvent.Show).mode)
    }

    @Test fun panelsWatchOutsideTouches() {
        for (m in listOf(UiMode.PANEL, UiMode.CHAT, UiMode.UPDATES, UiMode.CUSTOMIZE)) {
            assertTrue(m.name, OrbUiMachine.traits(UiState(m)).watchOutside)
        }
    }

    @Test fun notNowShrinksAnApprovalToTheOrb() {
        val s = run(UiState(), UiEvent.OpenPanel, UiEvent.ApprovalChanged(true), UiEvent.Defer)
        assertEquals(UiMode.COLLAPSED, s.mode)
        // Defer does nothing outside an approval.
        assertEquals(UiMode.PANEL, run(UiState(), UiEvent.OpenPanel, UiEvent.Defer).mode)
    }
}
