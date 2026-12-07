package com.jarvis.local

import com.jarvis.local.SetupGuide.Goal
import com.jarvis.local.SetupGuide.Health
import com.jarvis.local.SetupGuide.Level
import com.jarvis.local.SetupGuide.Pc
import com.jarvis.local.SetupGuide.Step
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SetupGuideTest {
    private val everything = Goal.entries.toSet()

    @Test
    fun theElevenStagesAreInOrderAndEveryStepBelongsToOne() {
        assertEquals(11, SetupGuide.STAGE_COUNT)
        assertEquals(SetupGuide.Stage.entries.size, SetupGuide.STAGE_COUNT)
        assertEquals(
            listOf(
                "WELCOME", "LANGUAGE", "GOALS", "CONNECT", "CONNECTION", "MICROPHONE", "PHONE_CONTROL", "PC_NOTIFICATIONS",
                "BACKGROUND", "COMPANION", "NOTIFICATIONS", "FIRST_ACTION", "TOUR", "READY",
            ),
            Step.entries.map { it.name },
        )
        // Stage numbers never go backwards along the step order and use every number 1..11.
        val numbers = Step.entries.map { SetupGuide.stageNumber(it) }
        assertEquals(numbers.sorted(), numbers)
        assertEquals((1..11).toList(), numbers.distinct())
        // The four permission screens are one stage.
        assertEquals(1, listOf(Step.MICROPHONE, Step.PHONE_CONTROL, Step.PC_NOTIFICATIONS, Step.BACKGROUND).map { SetupGuide.stageNumber(it) }.distinct().size)
    }

    @Test
    fun theFixedStepsAreAlwaysThere() {
        val fixed = listOf(Step.WELCOME, Step.LANGUAGE, Step.GOALS, Step.CONNECT, Step.CONNECTION, Step.FIRST_ACTION, Step.TOUR, Step.READY)
        for (pc in Pc.entries) for (goals in listOf(emptySet(), everything)) for (sdk in listOf(26, 33, 35)) {
            val steps = SetupGuide.steps(sdk, goals, pc)
            assertTrue("$pc $goals $sdk", steps.containsAll(fixed))
        }
    }

    @Test
    fun permissionsAreAskedOnlyForWhatTheGoalsNeed() {
        assertEquals(
            listOf(Step.WELCOME, Step.LANGUAGE, Step.GOALS, Step.CONNECT, Step.CONNECTION, Step.NOTIFICATIONS, Step.FIRST_ACTION, Step.TOUR, Step.READY),
            SetupGuide.steps(33, setOf(Goal.ASK), Pc.PAIRED),
        )
        assertTrue(Step.MICROPHONE in SetupGuide.steps(33, setOf(Goal.TALK), Pc.PAIRED))
        assertTrue(Step.PHONE_CONTROL in SetupGuide.steps(33, setOf(Goal.PHONE_CONTROL), Pc.PAIRED))
        assertFalse(Step.PHONE_CONTROL in SetupGuide.steps(33, setOf(Goal.TALK), Pc.PAIRED))
        assertTrue(Step.PC_NOTIFICATIONS in SetupGuide.steps(33, setOf(Goal.PHONE_ALERTS), Pc.PAIRED))
        assertTrue(Step.COMPANION in SetupGuide.steps(33, setOf(Goal.COMPANION), Pc.PAIRED))
        assertTrue(Step.MICROPHONE in SetupGuide.steps(33, setOf(Goal.COMPANION), Pc.PAIRED))  // the orb's service needs it
    }

    @Test
    fun noComputerYetHidesWhatOnlyWorksWithOne() {
        val steps = SetupGuide.steps(33, everything, Pc.NONE)
        for (step in listOf(Step.PC_NOTIFICATIONS, Step.BACKGROUND, Step.COMPANION)) assertFalse(step.name, step in steps)
        // Local things stay.
        assertTrue(Step.MICROPHONE in steps)
        assertTrue(Step.PHONE_CONTROL in steps)
        assertTrue(Step.NOTIFICATIONS in steps)
        // Unknown counts as "maybe": the later steps are not hidden before the owner has chosen.
        assertTrue(Step.COMPANION in SetupGuide.steps(33, everything, Pc.UNKNOWN))
    }

    @Test
    fun notificationsStartAtApi33AndEasyLeavesOutBatteryJargon() {
        assertFalse(Step.NOTIFICATIONS in SetupGuide.steps(32, everything, Pc.PAIRED))
        assertTrue(Step.NOTIFICATIONS in SetupGuide.steps(33, everything, Pc.PAIRED))
        assertFalse(Step.BACKGROUND in SetupGuide.steps(33, everything, Pc.PAIRED, Level.EASY))
        assertTrue(Step.BACKGROUND in SetupGuide.steps(33, everything, Pc.PAIRED, Level.STANDARD))
    }

    @Test
    fun nextAndPreviousStayWithinTheListWhateverTheGoals() {
        for (sdk in listOf(32, 33)) for (pc in Pc.entries) for (goals in listOf(emptySet(), setOf(Goal.TALK), everything)) {
            val steps = SetupGuide.steps(sdk, goals, pc)
            assertEquals(Step.WELCOME, SetupGuide.previous(Step.WELCOME, steps))
            assertEquals(Step.READY, SetupGuide.next(Step.READY, steps))
            steps.zipWithNext().forEach { (current, next) ->
                assertEquals(next, SetupGuide.next(current, steps))
                assertEquals(current, SetupGuide.previous(next, steps))
            }
        }
    }

    @Test
    fun aSavedStepThatLeftTheListResumesAtTheNextOne() {
        // The owner saved at COMPANION, then the goals changed so it is no longer asked.
        val state = SetupGuide.State(current = Step.COMPANION, goals = setOf(Goal.ASK))
        val steps = SetupGuide.steps(33, state.goals, Pc.PAIRED)
        assertEquals(Step.NOTIFICATIONS, SetupGuide.resumeAt(state, steps))
        assertEquals(Step.GOALS, SetupGuide.resumeAt(state.copy(current = Step.GOALS), steps))
    }

    @Test
    fun goalsKnowWhatNeedsTheComputerFromTheRegistry() {
        assertFalse(Goal.ASK.needsPc)
        assertFalse(Goal.PHONE_CONTROL.needsPc)
        assertTrue(Goal.PC_REMOTE.needsPc)
        assertTrue(Goal.PHONE_ALERTS.needsPc)
        assertTrue(Goal.COMPANION.needsPc)
        assertEquals(listOf(Goal.PC_REMOTE), SetupGuide.goalsNeedingPc(setOf(Goal.ASK, Goal.PC_REMOTE)))
        // Every feature id a goal names exists in the registry.
        for (goal in Goal.entries) for (id in goal.featureIds) {
            assertTrue("$goal -> $id", com.jarvis.local.companion.FeatureRegistry.isFeatureId(id))
        }
    }

    @Test
    fun whatWorksWithoutAComputerIsOnlyWhatTheRegistryCallsLocal() {
        val works = SetupGuide.phoneOnlyFeatureIds()
        assertTrue("ask_jarvis" in works)
        assertTrue("remote_desktop" !in works)
        for (id in works) assertFalse(id, com.jarvis.local.companion.FeatureRegistry.get(id)!!.capability.needsPc)
        assertEquals(listOf("remote_desktop", "pc_files", "pc_status"), SetupGuide.featureIdsNeedingPc(setOf(Goal.PC_REMOTE)))
    }

    @Test
    fun theTourIsShorterOnEasy() {
        assertEquals(2, SetupGuide.tourStops(Level.EASY).size)
        assertEquals(4, SetupGuide.tourStops(Level.STANDARD).size)
        assertTrue(SetupGuide.TourStop.SETTINGS in SetupGuide.tourStops(Level.EASY))  // where setup status lives
    }

    // --- status ---------------------------------------------------------------------------------------------

    private fun health(items: List<SetupGuide.Item>, step: Step) = items.first { it.step == step }.health

    @Test
    fun statusComesFromWhatAndroidSaysNotFromWhatWasTicked() {
        val state = SetupGuide.State(done = true, goals = setOf(Goal.TALK, Goal.PHONE_CONTROL), pc = Pc.PAIRED,
            completed = setOf(Step.MICROPHONE), skipped = setOf(Step.PHONE_CONTROL))
        // The microphone was completed but is no longer allowed: it needs the owner again, not "done".
        val items = SetupGuide.status(state, SetupGuide.Facts(paired = true, granted = emptySet()), 33)
        assertEquals(Health.DONE, health(items, Step.CONNECT))
        assertEquals(Health.TODO, health(items, Step.MICROPHONE))
        assertEquals(Health.SKIPPED, health(items, Step.PHONE_CONTROL))
        assertEquals(Health.OFF, health(items, Step.PC_NOTIFICATIONS))
        assertTrue(SetupGuide.needsAttention(items))
        val granted = SetupGuide.status(state, SetupGuide.Facts(true, setOf(Step.MICROPHONE)), 33)
        assertEquals(Health.DONE, health(granted, Step.MICROPHONE))
    }

    @Test
    fun statusSaysNeedsComputerForWhatWaitsForOne() {
        val state = SetupGuide.State(done = true, goals = setOf(Goal.COMPANION, Goal.PHONE_ALERTS), pc = Pc.NONE)
        val items = SetupGuide.status(state, SetupGuide.Facts(paired = false, granted = emptySet()), 33)
        assertEquals(Health.SKIPPED, health(items, Step.CONNECT))
        assertEquals(Health.NEEDS_PC, health(items, Step.COMPANION))
        assertEquals(Health.NEEDS_PC, health(items, Step.PC_NOTIFICATIONS))
        assertEquals(Health.NEEDS_PC, health(items, Step.BACKGROUND))
        assertFalse(SetupGuide.needsAttention(items.filter { it.step == Step.COMPANION }))
    }

    @Test
    fun statusDropsNotificationsBelowApi33() {
        val items = SetupGuide.status(SetupGuide.State(), SetupGuide.Facts(false, emptySet()), 32)
        assertFalse(items.any { it.step == Step.NOTIFICATIONS })
        assertTrue(SetupGuide.status(SetupGuide.State(), SetupGuide.Facts(false, emptySet()), 33).any { it.step == Step.NOTIFICATIONS })
    }

    @Test
    fun aLostKeyIsNotPairedWhateverWasSaved() {
        val saved = SetupGuide.State(pc = Pc.PAIRED)
        assertEquals(Pc.UNKNOWN, SetupGuide.effectivePc(saved, paired = false))
        assertEquals(Pc.PAIRED, SetupGuide.effectivePc(SetupGuide.State(pc = Pc.NONE), paired = true))
        assertEquals(Pc.NONE, SetupGuide.effectivePc(SetupGuide.State(pc = Pc.NONE), paired = false))
        val items = SetupGuide.status(saved.copy(done = true), SetupGuide.Facts(false, emptySet()), 33)
        assertEquals(Health.TODO, health(items, Step.CONNECT))
    }
}
