package com.jarvis.local

internal object SetupGuide {
    enum class Step(val title: String, val explanation: String, val optional: Boolean = false) {
        PC_ADDRESS(
            "Your PC's address",
            "The address of the PC running ${Branding.ASSISTANT}, for example its Tailscale name. Find it in ${Branding.DESKTOP_APP} under Devices.",
        ),
        WELCOME(
            "Set up this phone",
            "This guide walks you through the permissions ${Branding.ASSISTANT} uses on this phone. You can change your choices later in Android settings.",
        ),
        MICROPHONE(
            "Microphone",
            "${Branding.ASSISTANT} needs the microphone to hear “${Branding.WAKE_PHRASE}” and let you talk to it. Audio is processed on this phone and your PC. You can change microphone access later in Android settings.",
        ),
        NOTIFICATIONS(
            "Show notifications",
            "Notifications let ${Branding.ASSISTANT} show its listening card, calls from your PC, and alerts. You can change notification access later in Android settings.",
        ),
        PHONE_NOTIFICATIONS_TO_PC(
            "Phone notifications on your PC",
            "This access lets ${Branding.DESKTOP_APP} show this phone’s notifications. One-time codes and bank alerts are hidden by default, and ${Branding.ASSISTANT} stores none of your notifications. You can change this access later in Android settings.",
            optional = true,
        ),
        PHONE_CONTROL(
            "Phone control",
            "Android accessibility access lets ${Branding.ASSISTANT} open apps, tap, and type for you. It also lets your PC control a mirrored screen when you allow it. Turn this on only if you want it, and change it any time in Android settings.",
            optional = true,
        ),
        OVERLAY(
            "Display over other apps",
            "This access lets ${Branding.ASSISTANT} show its card over other apps when you say “${Branding.WAKE_PHRASE}”. You can change it later in Android settings.",
            optional = true,
        ),
        BACKGROUND(
            "Run in the background",
            "Some phones stop background apps to save battery. Allowing ${Branding.ASSISTANT} to run in the background keeps the wake word and the PC connection working. You can change this later in Android settings.",
            optional = true,
        ),
        DONE(
            "Setup complete",
            "You can return to This phone to review the permissions ${Branding.ASSISTANT} uses. You can change your choices later in Android settings.",
        ),
    }

    /** Where the app remembers that the guide was shown on first start. */
    const val SHOWN_KEY = "setup_guide_shown"

    /** Open the guide on start only for a fresh install: never shown before, and the phone isn't already set up
     *  (paired, the microphone given, or the old first-run prompts ran: checked by the caller). */
    fun showOnStart(alreadySetUp: Boolean, shownBefore: Boolean): Boolean = !alreadySetUp && !shownBefore

    fun steps(sdk: Int, needsAddress: Boolean = false): List<Step> =
        Step.entries.filter { step ->
            (step != Step.PC_ADDRESS || needsAddress) &&
                (step != Step.NOTIFICATIONS || sdk >= 33)
        }

    fun next(current: Step, steps: List<Step>): Step =
        steps.getOrNull(steps.indexOf(current).takeIf { it >= 0 }?.plus(1) ?: -1) ?: current

    fun previous(current: Step, steps: List<Step>): Step =
        steps.getOrNull(steps.indexOf(current) - 1) ?: current
}
