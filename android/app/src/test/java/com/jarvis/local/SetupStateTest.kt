package com.jarvis.local

import com.jarvis.local.SetupGuide.Goal
import com.jarvis.local.SetupGuide.Level
import com.jarvis.local.SetupGuide.Pc
import com.jarvis.local.SetupGuide.Source
import com.jarvis.local.SetupGuide.State
import com.jarvis.local.SetupGuide.Step
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The launch gate, the migration of existing installs, the versioned saved state and the transitions. */
class SetupStateTest {
    private val none = SetupGuide.Legacy(shownBefore = false, paired = false, micGranted = false, askedOverlay = false)

    // --- launch gate ------------------------------------------------------------------------------------------

    @Test
    fun aFreshInstallOpensSetupAtTheWelcomeAndSavesAtOnce() {
        val decision = SetupGuide.decide(null, none)
        assertTrue(decision.show)
        assertTrue(decision.persist)
        assertEquals(Step.WELCOME, decision.state.current)
        assertFalse(decision.state.done)
        assertEquals(Source.FRESH, decision.state.source)
    }

    @Test
    fun existingUsersAreNeverShownSetupAgain() {
        val evidence = listOf(
            none.copy(shownBefore = true),     // the old guide ran (or was started)
            none.copy(paired = true),          // already paired
            none.copy(micGranted = true),      // old first-run prompts gave the microphone
            none.copy(askedOverlay = true),    // old first-run prompts asked for the overlay
        )
        for (legacy in evidence) {
            val decision = SetupGuide.decide(null, legacy)
            assertFalse("$legacy", decision.show)
            assertTrue(decision.state.done)
            assertTrue(decision.state.legacy)
            assertTrue("saved so the answer is stable", decision.persist)
        }
    }

    @Test
    fun migrationKeepsPairingAndNothingElseIsInvented() {
        val paired = SetupGuide.decide(null, none.copy(paired = true)).state
        assertEquals(Pc.PAIRED, paired.pc)
        val unpaired = SetupGuide.decide(null, none.copy(shownBefore = true)).state
        assertEquals(Pc.UNKNOWN, unpaired.pc)
        assertTrue(unpaired.skipped.isEmpty() && unpaired.completed.isEmpty())
    }

    @Test
    fun aSavedStateWinsOverLegacyEvidenceBothWays() {
        val unfinished = SetupGuide.toJson(State(current = Step.GOALS))
        // The old guide marker is set the moment the old code started it: the user who quit mid-way resumes.
        val resumed = SetupGuide.decide(unfinished, none.copy(shownBefore = true, askedOverlay = true))
        assertTrue(resumed.show)
        assertFalse(resumed.persist)
        assertEquals(Step.GOALS, resumed.state.current)
        val finished = SetupGuide.toJson(State(done = true, source = Source.FINISHED, current = Step.READY))
        assertFalse(SetupGuide.decide(finished, none).show)
    }

    @Test
    fun aDamagedSavedStateCountsAsCompleteOnlyWithLegacyEvidence() {
        for (garbage in listOf("", "   ", "not json", "{", "[]", "{\"done\":true}", "{\"v\":0}", "{\"v\":\"x\"}")) {
            assertTrue("fresh for '$garbage'", SetupGuide.decide(garbage, none).show)
            val migrated = SetupGuide.decide(garbage, none.copy(paired = true))
            assertFalse("migrated for '$garbage'", migrated.show)
            assertTrue(migrated.persist)  // repaired
        }
    }

    @Test
    fun aNewerSavedVersionIsRespectedAndNotRewritten() {
        val future = """{"v":7,"done":false,"step":"TOUR","novel":"field","goals":["TALK","TELEPORT"],"completed":["WELCOME","LASER"]}"""
        val decision = SetupGuide.decide(future, none)
        assertTrue(decision.show)
        assertEquals(Step.TOUR, decision.state.current)
        assertEquals(setOf(Goal.TALK), decision.state.goals)
        assertEquals(setOf(Step.WELCOME), decision.state.completed)
        assertFalse(decision.persist)
        // A newer file that says nothing about done is not forced on anyone.
        assertFalse(SetupGuide.decide("""{"v":9}""", none).show)
    }

    @Test
    fun withNoAddressTheAppOnlyAsksForOneUnlessTheOwnerChoseNoComputer() {
        assertTrue(SetupGuide.needsAddressSetup(State(), hasAddress = false))
        assertTrue(SetupGuide.needsAddressSetup(State(done = true, pc = Pc.UNKNOWN), hasAddress = false))
        assertTrue(SetupGuide.needsAddressSetup(State(done = false, pc = Pc.NONE), hasAddress = false))  // unfinished: keep going
        assertFalse(SetupGuide.needsAddressSetup(State(done = true, pc = Pc.NONE), hasAddress = false))
        assertFalse(SetupGuide.needsAddressSetup(State(), hasAddress = true))
    }

    // --- saved form -------------------------------------------------------------------------------------------

    @Test
    fun theSavedFormRoundTripsEverythingAndCarriesTheVersion() {
        val state = State(
            done = true, source = Source.FINISHED, current = Step.READY, language = "ta", level = Level.EASY,
            goals = setOf(Goal.TALK, Goal.COMPANION), pc = Pc.NONE,
            completed = setOf(Step.WELCOME, Step.LANGUAGE), skipped = setOf(Step.MICROPHONE),
        )
        val text = SetupGuide.toJson(state)
        assertTrue(text.contains("\"v\":${SetupGuide.VERSION}"))
        assertEquals(state, SetupGuide.fromJson(text))
        assertEquals("onboarding_v1", SetupGuide.STATE_KEY)
    }

    @Test
    fun unknownLanguageFallsBackToTheSystemOne() {
        assertEquals(SetupGuide.LANG_SYSTEM, SetupGuide.fromJson("""{"v":1,"done":true,"lang":"klingon"}""")!!.language)
        assertEquals(SetupGuide.LANG_SYSTEM, SetupGuide.withLanguage(State(), "xx").language)
        assertEquals("ta", SetupGuide.withLanguage(State(), "ta").language)
    }

    @Test
    fun noMissingFieldCrashesTheReader() {
        val minimal = SetupGuide.fromJson("""{"v":1,"done":false}""")
        assertNotNull(minimal)
        assertEquals(Step.WELCOME, minimal!!.current)
        assertNull(SetupGuide.fromJson(null))
    }

    // --- transitions ------------------------------------------------------------------------------------------

    @Test
    fun walkingTheWholeFlowRecordsEachStepAndFinishesOnReady() {
        var state = State(goals = setOf(Goal.TALK))
        val steps = SetupGuide.steps(33, state.goals, Pc.PAIRED)
        var step = SetupGuide.resumeAt(state, steps)
        while (true) {
            val before = state
            state = SetupGuide.advance(state, step, skipped = false, steps = steps)
            if (step == Step.READY) {
                assertTrue(state.done)
                assertEquals(Source.FINISHED, state.source)
                break
            }
            assertFalse("done too early at $step", state.done)
            assertEquals(SetupGuide.next(step, steps), state.current)
            assertTrue(step in state.completed)
            assertTrue(before.current != state.current)
            step = state.current
        }
        assertEquals(steps.toSet(), state.completed)
    }

    @Test
    fun skippingIsRememberedAndDoingItLaterClearsIt() {
        val steps = SetupGuide.steps(33, setOf(Goal.TALK), Pc.PAIRED)
        val skipped = SetupGuide.advance(State(current = Step.MICROPHONE), Step.MICROPHONE, skipped = true, steps = steps)
        assertEquals(setOf(Step.MICROPHONE), skipped.skipped)
        assertFalse(Step.MICROPHONE in skipped.completed)
        val fixed = SetupGuide.mark(skipped, Step.MICROPHONE, skipped = false)
        assertTrue(fixed.skipped.isEmpty())
        assertTrue(Step.MICROPHONE in fixed.completed)
        assertEquals(skipped.current, fixed.current)  // running one step again never moves the saved position
    }

    @Test
    fun skipAllEndsSetupWithoutPretendingItFinished() {
        val state = SetupGuide.skipAll(State())
        assertTrue(state.done)
        assertEquals(Source.SKIPPED, state.source)
        assertFalse(SetupGuide.decide(SetupGuide.toJson(state), none).show)
        // Skipping on an already finished setup keeps how it ended.
        assertEquals(Source.FINISHED, SetupGuide.skipAll(State(done = true, source = Source.FINISHED)).source)
    }

    @Test
    fun runSetupAgainStartsOverButKeepsTheOwnersChoices() {
        val finished = State(done = true, source = Source.FINISHED, current = Step.READY, language = "ta",
            goals = setOf(Goal.COMPANION), pc = Pc.PAIRED, completed = setOf(Step.WELCOME), skipped = setOf(Step.MICROPHONE))
        val again = SetupGuide.restart(finished)
        assertFalse(again.done)
        assertEquals(Step.WELCOME, again.current)
        assertTrue(again.completed.isEmpty() && again.skipped.isEmpty())
        assertEquals("ta", again.language)
        assertEquals(setOf(Goal.COMPANION), again.goals)
        assertEquals(Pc.PAIRED, again.pc)
        assertTrue(SetupGuide.decide(SetupGuide.toJson(again), none).show)
    }

    @Test
    fun backNeverLeavesTheFlow() {
        val steps = SetupGuide.steps(33, setOf(Goal.ASK), Pc.PAIRED)
        assertEquals(Step.WELCOME, SetupGuide.back(State(current = Step.WELCOME), Step.WELCOME, steps).current)
        assertEquals(Step.GOALS, SetupGuide.back(State(current = Step.CONNECT), Step.CONNECT, steps).current)
    }

    @Test
    fun choosingNoComputerShortensTheRestOfTheFlow() {
        val goals = Goal.entries.toSet()
        val before = SetupGuide.steps(33, goals, Pc.UNKNOWN)
        val after = SetupGuide.steps(33, goals, SetupGuide.withPc(State(goals = goals), Pc.NONE).pc)
        assertTrue(after.size < before.size)
        assertEquals(before - setOf(Step.PC_NOTIFICATIONS, Step.BACKGROUND, Step.COMPANION), after)
    }
}
