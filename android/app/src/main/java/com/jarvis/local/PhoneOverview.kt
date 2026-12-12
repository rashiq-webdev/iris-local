package com.jarvis.local

/** Keep status labels and settings destinations testable without Android. */
internal class PhoneOverview(
    private val paired: Boolean,
    private val pcAddress: String,
    private val switches: Map<Switch, Boolean>,
    private val permissions: Map<Permission, Boolean>,
    /** This build has no Hey Iris wake model (a public or CI build): Settings says so instead of showing nothing. */
    private val wakeModelMissing: Boolean = false,
) {
    enum class Settings { APP, NOTIFICATIONS, NOTIFICATION_LISTENER, ACCESSIBILITY, OVERLAY }

    enum class Switch(val label: String, val description: String, val needsConfirm: Boolean = false) {
        RING_MEDIA("Ring and media controls from PC", "Lets the PC ring this phone and control its music"),
        CALLS("Calls from PC", "Lets the PC make and answer calls on this phone", needsConfirm = true),
        NOTIFICATIONS("Send phone notifications to PC", "Lets the PC receive this phone’s notifications"),
        MIRROR_CONTROL(
            "Control mirrored screen from PC",
            "Lets the PC tap and swipe on this phone while its screen is mirrored",
            needsConfirm = true,
        ),
    }

    enum class Permission(val label: String, val settings: Settings, val why: String) {
        MICROPHONE("Microphone", Settings.APP, "Lets Iris hear you when you talk to it."),
        NOTIFICATIONS("Show notifications", Settings.NOTIFICATIONS, "Lets Iris show approval prompts and alerts on this phone."),
        NOTIFICATION_LISTENER("Read phone notifications", Settings.NOTIFICATION_LISTENER, "Lets Iris read this phone’s notifications so your PC can show them, only if you turn that on."),
        PHONE_CONTROL("Accessibility access for phone control", Settings.ACCESSIBILITY, "Lets Iris tap, type and scroll on this phone, only when you ask. Android calls this accessibility access."),
        MAKE_CALLS("Make calls", Settings.APP, "Lets Iris place a phone call when you ask it to."),
        ANSWER_CALLS("Answer calls", Settings.APP, "Lets Iris answer a call when you tell it to."),
        PHONE_STATE("Read call status", Settings.APP, "Lets Iris know when a call is ringing or in progress."),
        OVERLAY("Display over other apps", Settings.OVERLAY, "Lets the floating shortcut appear above other apps."),
    }

    sealed interface Row {
        data class Status(val label: String, val value: String) : Row
        data class Toggle(val id: Switch, val enabled: Boolean) : Row
        data class PermissionState(val permission: Permission, val allowed: Boolean) : Row {
            val settings: Settings?
                get() = permission.settings.takeUnless { allowed }
        }
        data object CheckForUpdates : Row
    }

    data class Section(val title: String, val rows: List<Row>)

    fun sections(): List<Section> = listOfNotNull(
        Section(
            "Connection to your PC",
            listOf(
                Row.Status("Paired with PC", if (paired) "Paired" else "Not paired"),
                Row.Status("PC address", pcAddress),
            ),
        ),
        if (wakeModelMissing) Section(Branding.WAKE_PHRASE, listOf(Row.Status("Voice wake", HeyIrisModel.NEEDS_MODEL))) else null,
        Section(
            "What your PC may do on this phone",
            switches.map { (id, enabled) -> Row.Toggle(id, enabled) },
        ),
        Section(
            "Android permissions",
            permissions.map { (permission, allowed) -> Row.PermissionState(permission, allowed) },
        ),
        Section(
            "App updates",
            listOf(Row.CheckForUpdates),
        ),
    )
}
