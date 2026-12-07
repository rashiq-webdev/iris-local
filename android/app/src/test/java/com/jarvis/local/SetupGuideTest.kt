package com.jarvis.local

import com.jarvis.local.SetupGuide.Step
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SetupGuideTest {
    @Test
    fun theGuideOpensOnStartOnlyForAFreshInstall() {
        assertEquals(true, SetupGuide.showOnStart(alreadySetUp = false, shownBefore = false))
        assertEquals(false, SetupGuide.showOnStart(alreadySetUp = false, shownBefore = true))   // once
        assertEquals(false, SetupGuide.showOnStart(alreadySetUp = true, shownBefore = false))   // existing installs
    }

    @Test
    fun stepsAreInGuideOrder() {
        assertEquals(
            listOf(
                Step.WELCOME,
                Step.MICROPHONE,
                Step.NOTIFICATIONS,
                Step.PHONE_NOTIFICATIONS_TO_PC,
                Step.PHONE_CONTROL,
                Step.OVERLAY,
                Step.BACKGROUND,
                Step.DONE,
            ),
            SetupGuide.steps(33),
        )
    }

    @Test
    fun notificationsStartAtApi33() {
        val stepsAt33 = SetupGuide.steps(33)
        assertEquals(stepsAt33 - Step.NOTIFICATIONS, SetupGuide.steps(32))
        assertEquals(stepsAt33, SetupGuide.steps(35))
    }

    @Test
    fun nextAndPreviousStayWithinTheGuide() {
        for (sdk in listOf(32, 33)) {
            val steps = SetupGuide.steps(sdk)
            assertEquals(Step.WELCOME, SetupGuide.previous(Step.WELCOME, steps))
            assertEquals(Step.DONE, SetupGuide.next(Step.DONE, steps))
            steps.zipWithNext().forEach { (current, next) ->
                assertEquals(next, SetupGuide.next(current, steps))
                assertEquals(current, SetupGuide.previous(next, steps))
            }
        }
    }

    @Test
    fun everyStepNamesTheAssistantFromTheBrandingConstantsAndKeepsTheWakePhrase() {
        for (step in Step.entries) {
            val text = step.title + " " + step.explanation
            // The only place the legacy name may still appear is the unchanged wake phrase.
            val withoutWakePhrase = text.replace(Branding.WAKE_PHRASE, "")
            assertFalse("${step.name} still shows the legacy name", withoutWakePhrase.contains(Branding.LEGACY_NAME))
        }
        assertTrue(Step.WELCOME.explanation.contains(Branding.ASSISTANT))
        assertTrue(Step.MICROPHONE.explanation.contains("“${Branding.WAKE_PHRASE}”"))
        assertTrue(Step.OVERLAY.explanation.contains("“${Branding.WAKE_PHRASE}”"))
        assertTrue(Step.PC_ADDRESS.explanation.contains(Branding.DESKTOP_APP))
        assertTrue(Step.PHONE_NOTIFICATIONS_TO_PC.explanation.contains(Branding.DESKTOP_APP))
    }
}
