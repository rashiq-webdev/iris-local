package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the phone shows for Claude Code / Codex prompts and in its status line. */
class NotifierTest {
    @Test
    fun anAlertWithoutButtonsNeverCoversThePromptItRepeats() {
        val waiting = listOf("Advisor Fable")
        assertTrue(Notifier.repeatsPrompt("Claude Code needs you · Advisor Fable", waiting))
        assertFalse(Notifier.repeatsPrompt("Claude Code needs you · Another session", waiting))
        assertFalse(Notifier.repeatsPrompt("Claude Code needs you · Advisor Fable", emptyList()))   // no prompt shown: keep it
        assertFalse(Notifier.repeatsPrompt("Claude Code finished · Advisor Fable", waiting))
        assertFalse(Notifier.repeatsPrompt("Claude Code needs you", listOf("")))
        // The PC cuts the title at 80 characters; the prompt keeps the whole name.
        val long = "A very long session name that goes on and on until the title has no room left for it"
        assertTrue(Notifier.repeatsPrompt(("Claude Code needs you · " + long).take(80), listOf(long)))
    }

    @Test
    fun alertsAboutClaudeAndCodexOpenTheirScreen() {
        assertTrue(Notifier.aboutAgents("Claude Code needs you · Advisor Fable"))
        assertTrue(Notifier.aboutAgents("Codex needs you · site"))
        assertFalse(Notifier.aboutAgents("Reminder: call home"))
    }

    @Test
    fun noIsAlwaysOfferedAndAtMostThreeButtons() {
        // Claude Code's permission dialog: Yes, two "don't ask again" rules, No.
        val options = listOf("allow" to "Yes", "always-0" to "Yes, and don't ask again for npm test in this project",
            "always-1" to "Yes, and allow all edits this session", "deny" to "No")
        val shown = Notifier.buttons(options)
        assertEquals(3, shown.size)
        assertEquals("deny", shown.last().first)                          // never pushed out by longer lists
        assertEquals(listOf("allow", "always-0", "deny"), shown.map { it.first })
        assertTrue(shown.all { it.second.length <= 29 })                  // shortened to fit a button
        assertTrue(shown[1].second.endsWith("…"))
        // A plan: the three choices fit; "Tell Claude what to change" counts as the "no".
        val plan = Notifier.buttons(listOf("yes_auto" to "Yes, and use auto mode", "yes_manual" to "Yes, manually approve edits",
            "change" to "Tell Claude what to change"))
        assertEquals(listOf("yes_auto", "yes_manual", "change"), plan.map { it.first })
        // No options from the hook: plain Yes / No.
        assertEquals(listOf("allow" to "Yes", "deny" to "No"), Notifier.buttons(emptyList()))
    }

    @Test
    fun onlySimpleQuestionsAreAnsweredFromTheNotification() {
        assertTrue(Notifier.questionFits(1, false, 3))
        assertFalse(Notifier.questionFits(1, false, 4))   // too many options: open Iris
        assertFalse(Notifier.questionFits(1, true, 2))    // several can be picked
        assertFalse(Notifier.questionFits(2, false, 2))   // two questions at once
    }

    @Test
    fun statusLineSaysWhatTheListenerIsDoing() {
        val idle = Notifier.Status(false, false, false, null, "", "", "")
        assertEquals("${Branding.ASSISTANT} is listening", Notifier.statusText(idle).first)
        val blocked = Notifier.statusText(idle.copy(micBlocked = true))
        assertEquals("${Branding.ASSISTANT} can't hear you", blocked.first)
        assertTrue(blocked.second.startsWith("Android paused the microphone"))
        assertTrue(Notifier.statusText(idle.copy(muted = true)).second.startsWith("Muted"))
        val working = Notifier.statusText(idle.copy(progressTitle = "${Branding.ASSISTANT} needs your OK", progressText = "Open Notepad"))
        assertEquals("${Branding.ASSISTANT} needs your OK" to "Open Notepad", working.first to working.second)
        val after = Notifier.statusText(idle.copy(lastHeard = "what time is it", lastReply = "It's 8:03."))
        assertEquals("${Branding.ASSISTANT}: It's 8:03.", after.first)
        assertTrue(after.third.startsWith("You: what time is it\nIris: It's 8:03."))
    }

    @Test
    fun aBuildWithoutTheWakeModelSaysSoAndPointsToTalk() {
        val idle = Notifier.Status(false, false, false, null, "", "", "", noWakeModel = true)
        val (title, text, expanded) = Notifier.statusText(idle)
        assertEquals("Hey Iris voice wake needs the Iris wake model; tap Talk instead.", text)
        assertEquals(text, expanded)
        assertEquals("${Branding.ASSISTANT} voice wake is off (no wake model)", title)
        assertFalse(text.contains("Say \"Hey Iris\""))  // never promises a wake word it cannot hear
        // a blocked microphone is a different, more urgent problem and wins
        assertTrue(Notifier.statusText(idle.copy(micBlocked = true)).second.startsWith("Android paused the microphone"))
        // with the model, the normal text names the wake phrase
        assertEquals("Say \"Hey Iris\" and your request.", Notifier.statusText(idle.copy(noWakeModel = false)).second)
    }

    @Test
    fun batterySaverStatusShowsPauseAndMuteTakesPrecedenceInText() {
        val saving = Notifier.Status(false, false, false, null, "", "", "", batterySaver = true)
        val (title, text, expanded) = Notifier.statusText(saving)
        assertEquals("${Branding.ASSISTANT} is paused (Battery Saver)", title)
        assertEquals("Battery Saver is on: \"${Branding.WAKE_PHRASE}\" is paused. Tap Talk in ${Branding.ASSISTANT}, or turn Battery Saver off.",
            text)
        assertEquals(text, expanded)

        val muted = Notifier.statusText(saving.copy(muted = true))
        assertEquals("Muted. Tap Unmute to listen for \"${Branding.WAKE_PHRASE}\" again.", muted.second)
        assertEquals(muted.second, muted.third)
    }
}
