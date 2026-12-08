package com.jarvis.local.companion.ui

import com.jarvis.local.Branding
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AssistantStateTest {
    private val now = 10_000L

    @Test fun defaultIsIdle() = assertEquals(OrbState.IDLE, OrbStateMapper.map(AssistantSignals(), now))

    @Test fun approvalBeatsEverything() {
        val s = AssistantSignals(phase = Phase.LISTENING, speaking = true, approvalPending = true, errorUntil = now + 1)
        assertEquals(OrbState.WAITING_APPROVAL, OrbStateMapper.map(s, now))
    }

    @Test fun activeStatesOrder() {
        assertEquals(OrbState.SPEAKING, OrbStateMapper.map(AssistantSignals(phase = Phase.THINKING, speaking = true), now))
        assertEquals(OrbState.LISTENING, OrbStateMapper.map(AssistantSignals(phase = Phase.LISTENING), now))
        assertEquals(OrbState.EXECUTING, OrbStateMapper.map(AssistantSignals(phase = Phase.EXECUTING), now))
        assertEquals(OrbState.THINKING, OrbStateMapper.map(AssistantSignals(phase = Phase.THINKING), now))
    }

    @Test fun resultsFadeAfterTheirTime() {
        val done = AssistantSignals(completedUntil = now + 100)
        assertEquals(OrbState.COMPLETED, OrbStateMapper.map(done, now))
        assertEquals(OrbState.IDLE, OrbStateMapper.map(done, now + 100))
        val err = AssistantSignals(errorUntil = now + 100, completedUntil = now + 100)
        assertEquals(OrbState.ERROR, OrbStateMapper.map(err, now))
        assertEquals(now + 100, OrbStateMapper.nextExpiry(err, now))
        assertNull(OrbStateMapper.nextExpiry(AssistantSignals(), now))
    }

    @Test fun disconnectedAndSilentOnlyWhenNothingElseHappens() {
        assertEquals(OrbState.DISCONNECTED, OrbStateMapper.map(AssistantSignals(pcUnreachable = true, silentReason = "muted"), now))
        assertEquals(OrbState.DISCONNECTED, OrbStateMapper.map(AssistantSignals(paired = false), now))
        assertEquals(OrbState.SILENT, OrbStateMapper.map(AssistantSignals(silentReason = "muted"), now))
        assertEquals(OrbState.THINKING, OrbStateMapper.map(AssistantSignals(phase = Phase.THINKING, pcUnreachable = true), now))
    }

    // The literal strings the service sends to the card (JarvisService), pinned.
    @Test fun interpretsServiceStatusText() {
        fun p(status: String?, working: Boolean = true, reply: String? = null, prev: Phase = Phase.NONE) =
            StatusInterpreter.interpret(status, working, reply, prev)
        assertEquals(Phase.LISTENING, p("Listening…").phase)
        assertEquals(Phase.LISTENING, p("Listening… (say \"stop\" to finish)").phase)
        assertEquals(Phase.LISTENING, p("Sorry, I didn't catch that. Go ahead…").phase)
        assertEquals(Phase.LISTENING, p("Get ready…").phase)
        assertEquals(Phase.LISTENING, p("● Recording").phase)
        assertEquals(Phase.THINKING, p("Thinking…").phase)
        assertEquals(Phase.THINKING, p("Thinking on the phone…").phase)
        assertEquals(Phase.THINKING, p("Understanding…").phase)
        assertEquals(Phase.THINKING, p("Asking your PC…").phase)
        assertEquals(Phase.THINKING, p("Sending to your PC…").phase)
        assertEquals(Phase.THINKING, p("Still working on the previous request…").phase)
        assertEquals(Phase.WAITING_APPROVAL, p("Waiting for your OK…").phase)
        assertEquals(Phase.EXECUTING, p("open app…").phase)          // PhoneBrain step
        assertEquals(Phase.EXECUTING, p("tell time…").phase)
        assertEquals(Phase.EXECUTING, p("click — started").phase)    // PC /live step
        assertEquals(Phase.EXECUTING, p("Allowed — working on it…").phase)
        assertEquals(Phase.THINKING, p("something unknown").phase)   // unknown working text defaults to thinking
    }

    @Test fun nullStatusKeepsThePhase() {
        val r = StatusInterpreter.interpret(null, true, null, Phase.EXECUTING)
        assertEquals(Phase.EXECUTING, r.phase)
        assertTrue(r.keep)
        assertEquals(Phase.THINKING, StatusInterpreter.interpret("", true, null, Phase.NONE).phase)
    }

    @Test fun finishedStates() {
        val done = StatusInterpreter.interpret("", false, "It is 4 pm.", Phase.THINKING)
        assertEquals(Phase.NONE, done.phase); assertTrue(done.completed)
        for (e in listOf("Couldn't reach ${Branding.ASSISTANT} on the PC.", "Something went wrong.", "The microphone isn't available.",
            "This phone isn't paired with the PC.", "Recording failed: x")) {
            assertTrue(e, StatusInterpreter.interpret(e, false, null, Phase.THINKING).error)
        }
        for (calm in listOf("Stopped", "Okay.", "Denied", "Sorry, I didn't catch that.", "Stopped.")) {
            val r = StatusInterpreter.interpret(calm, false, null, Phase.THINKING)
            assertFalse(calm, r.error || r.completed)
        }
    }

    @Test fun reducedMotionAndPolicy() {
        assertTrue(AnimationPolicy.reducedMotion(0f, false))
        assertTrue(AnimationPolicy.reducedMotion(1f, true))
        assertFalse(AnimationPolicy.reducedMotion(1f, false))
        val m = AnimationIntensity.MEDIUM
        assertEquals(OrbMotion.NONE, AnimationPolicy.decide(OrbState.IDLE, true, false, m).motion)       // no idle frame loop (blink only)
        assertTrue(AnimationPolicy.decide(OrbState.IDLE, true, false, m).blink)
        assertFalse(AnimationPolicy.decide(OrbState.IDLE, true, false, m).continuous)
        for (st in OrbState.values()) {   // hidden, reduced motion or intensity off: no motion in any state
            assertFalse(AnimationPolicy.decide(st, false, false, m).moving)
            assertFalse(AnimationPolicy.decide(st, true, true, m).moving)
            assertFalse(AnimationPolicy.decide(st, true, false, AnimationIntensity.OFF).moving)
        }
        assertEquals(OrbMotion.NONE, AnimationPolicy.decide(OrbState.THINKING, false, false, m).motion)  // hidden
        assertEquals(OrbMotion.NONE, AnimationPolicy.decide(OrbState.THINKING, true, true, m).motion)    // reduced motion
        assertEquals(OrbMotion.NONE, AnimationPolicy.decide(OrbState.THINKING, true, false, AnimationIntensity.OFF).motion)
        assertEquals(OrbMotion.WAVE, AnimationPolicy.decide(OrbState.LISTENING, true, false, m).motion)
        assertEquals(OrbMotion.GLANCE, AnimationPolicy.decide(OrbState.THINKING, true, false, m).motion)
        assertEquals(OrbMotion.BREATHE, AnimationPolicy.decide(OrbState.WAITING_APPROVAL, true, false, m).motion)
        assertEquals(OrbMotion.SPIN, AnimationPolicy.decide(OrbState.EXECUTING, true, false, m).motion)
        for (s in listOf(OrbState.COMPLETED, OrbState.ERROR, OrbState.DISCONNECTED, OrbState.SILENT)) {
            assertEquals(OrbMotion.NONE, AnimationPolicy.decide(s, true, false, AnimationIntensity.HIGH).motion)
        }
        assertTrue(AnimationPolicy.decide(OrbState.THINKING, true, false, AnimationIntensity.HIGH).amplitude >
            AnimationPolicy.decide(OrbState.THINKING, true, false, AnimationIntensity.LOW).amplitude)
    }

    // ---- the hub

    private class Rec : CompanionSignalHub.Listener {
        val states = mutableListOf<OrbState>(); val replies = mutableListOf<String>(); val approvals = mutableListOf<String?>()
        var level = -1f
        val agent = mutableListOf<AgentApproval>()
        override fun onState(state: OrbState, signals: AssistantSignals) { states += state }
        override fun onLevel(level: Float) { this.level = level }
        override fun onReply(you: String?, reply: String) { replies += reply }
        override fun onApproval(summary: String?) { approvals += summary }
        override fun onAgentApprovals(items: List<AgentApproval>) { agent += items }
    }

    @Test fun hubFollowsACardConversation() {
        var t = 1_000L
        val hub = CompanionSignalHub { t }
        val rec = Rec(); hub.listener = rec
        hub.onShow("", "Listening…", "", true)
        hub.onShow("what time", "Thinking…", "", true)
        hub.onSpeaking(true)
        hub.onShow("what time", "", "It is 4.", false)
        hub.onSpeaking(false)
        assertEquals(listOf(OrbState.LISTENING, OrbState.THINKING, OrbState.SPEAKING, OrbState.COMPLETED), rec.states)
        assertEquals(listOf("It is 4."), rec.replies)
        assertEquals(t + CompanionSignalHub.RESULT_VISIBLE_MS, hub.nextExpiry())
        t += CompanionSignalHub.RESULT_VISIBLE_MS
        hub.tick()
        assertEquals(OrbState.IDLE, rec.states.last())
    }

    @Test fun hubDoesNotRepeatTheSameState() {
        val hub = CompanionSignalHub { 0 }
        val rec = Rec(); hub.listener = rec
        hub.onShow("", "Thinking…", "", true); hub.onShow("", "Understanding…", "", true)
        assertEquals(1, rec.states.size)
    }

    @Test fun approvalIsAnsweredExactlyOnce() {
        val hub = CompanionSignalHub { 0 }
        val rec = Rec(); hub.listener = rec
        val answers = mutableListOf<Boolean>()
        var cardClosed = 0
        val cardAnswer = hub.onApproval("Send the file?", { answers += it }, { cardClosed++ })
        assertEquals(OrbState.WAITING_APPROVAL, hub.state)
        assertEquals("Send the file?", hub.pendingApproval)
        assertTrue(hub.answerApproval(true))          // the orb answers
        cardAnswer(false)                              // the card's late tap on the same question is ignored
        assertFalse(hub.answerApproval(false))
        assertEquals(listOf(true), answers)
        assertEquals(1, cardClosed)
        assertEquals(OrbState.IDLE, hub.state)
        assertNull(hub.pendingApproval)
        assertEquals(listOf<String?>("Send the file?", null), rec.approvals)
    }

    @Test fun lateAnswerToOldQuestionDoesNotClearNewOne() {
        val hub = CompanionSignalHub { 0 }
        val old = hub.onApproval("first") { }
        hub.onApproval("second") { }
        old(true)
        assertEquals("second", hub.pendingApproval)
        assertEquals(OrbState.WAITING_APPROVAL, hub.state)
    }

    @Test fun approvalRemovedElsewhere() {
        val hub = CompanionSignalHub { 0 }
        hub.onApproval("x") { }
        hub.onApproval(null)
        assertFalse(hub.answerApproval(true))
        assertEquals(OrbState.IDLE, hub.state)
    }

    @Test fun answeredCardQuestionLeavesTheWaitingPhase() {
        val hub = CompanionSignalHub { 0 }
        hub.onShow("", "Waiting for your OK…", "", true)
        hub.onApproval("ok?") { }
        assertEquals(OrbState.WAITING_APPROVAL, hub.state)
        hub.onApproval(null)                              // expired or answered elsewhere, nothing else said yet
        assertEquals(OrbState.THINKING, hub.state)
    }

    @Test fun agentPromptsShowAsWaitingAndClear() {
        val hub = CompanionSignalHub { 0 }
        val rec = Rec(); hub.listener = rec
        val a = AgentApproval("p1", "Claude Code wants to use Bash", "ls", listOf("allow" to "Yes", "deny" to "No"))
        hub.onAgentApprovals(listOf(a))
        assertEquals(OrbState.WAITING_APPROVAL, hub.state)
        assertTrue(hub.anyApproval)
        hub.onAgentApprovals(listOf(a))                   // same set again: no repeat callback
        assertEquals(1, rec.agent.size)
        hub.onAgentApprovals(emptyList())
        assertEquals(OrbState.IDLE, hub.state)
        assertFalse(hub.anyApproval)
    }

    @Test fun answeringWithoutAQuestionDoesNothing() {
        assertFalse(CompanionSignalHub { 0 }.answerApproval(true))
    }

    @Test fun hideClearsActivityButKeepsConnectionFacts() {
        val hub = CompanionSignalHub { 0 }
        hub.setPaired(false)
        hub.onShow("", "Listening…", "", true); hub.onSpeaking(true)
        hub.onHide()
        assertEquals(OrbState.DISCONNECTED, hub.state)
        hub.reset()
        assertFalse(hub.current.paired)
    }

    @Test fun levelIsClampedAndForwarded() {
        val hub = CompanionSignalHub { 0 }
        val rec = Rec(); hub.listener = rec
        hub.onLevel(3f); assertEquals(1f, rec.level, 0f)
        hub.onLevel(-1f); assertEquals(0f, rec.level, 0f)
    }

    @Test fun silentAndConnectionSignals() {
        val hub = CompanionSignalHub { 0 }
        hub.setSilent("muted"); assertEquals(OrbState.SILENT, hub.state)
        hub.setPcUnreachable(true); assertEquals(OrbState.DISCONNECTED, hub.state)
        hub.setPcUnreachable(false); hub.setSilent(null); assertEquals(OrbState.IDLE, hub.state)
    }
}
