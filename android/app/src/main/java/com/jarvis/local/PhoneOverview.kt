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

    enum class Permission(val label: String, val settings: Settings) {
        MICROPHONE("Microphone", Settings.APP),
        NOTIFICATIONS("Show notifications", Settings.NOTIFICATIONS),
        NOTIFICATION_LISTENER("Read phone notifications", Settings.NOTIFICATION_LISTENER),
        PHONE_CONTROL("Accessibility access for phone control", Settings.ACCESSIBILITY),
        MAKE_CALLS("Make calls", Settings.APP),
        ANSWER_CALLS("Answer calls", Settings.APP),
        PHONE_STATE("Read call status", Settings.APP),
        OVERLAY("Display over other apps", Settings.OVERLAY),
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
