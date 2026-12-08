package com.jarvis.local

import com.jarvis.local.PhoneOverview.Permission
import com.jarvis.local.PhoneOverview.Row
import com.jarvis.local.PhoneOverview.Section
import com.jarvis.local.PhoneOverview.Settings
import com.jarvis.local.PhoneOverview.Switch
import org.junit.Assert.assertEquals
import org.junit.Test

class PhoneOverviewTest {
    @Test
    fun connectionStatusAndSwitchesAreGroupedBySection() {
        val address = "https://pc.example"
        val sections = PhoneOverview(
            paired = true,
            pcAddress = address,
            switches = linkedMapOf(Switch.CALLS to true, Switch.NOTIFICATIONS to false),
            permissions = emptyMap(),
        ).sections()

        assertEquals(
            listOf(
                Section(
                    "Connection to your PC",
                    listOf(Row.Status("Paired with PC", "Paired"), Row.Status("PC address", address)),
                ),
                Section(
                    "What your PC may do on this phone",
                    listOf(Row.Toggle(Switch.CALLS, true), Row.Toggle(Switch.NOTIFICATIONS, false)),
                ),
                Section("Android permissions", emptyList()),
                Section("App updates", listOf(Row.CheckForUpdates)),
            ),
            sections,
        )
    }

    @Test
    fun aBuildWithoutTheWakeModelSaysSoInSettings() {
        val sections = PhoneOverview(
            paired = true, pcAddress = "https://pc.example", switches = emptyMap(), permissions = emptyMap(),
            wakeModelMissing = true,
        ).sections()
        assertEquals(listOf("Connection to your PC", "Hey Iris"), sections.take(2).map { it.title })
        assertEquals(
            listOf(Row.Status("Voice wake", "Hey Iris voice wake needs the Iris wake model; tap Talk instead.")),
            sections[1].rows,
        )
        // with the model there is no extra section
        assertEquals(false, PhoneOverview(true, "x", emptyMap(), emptyMap()).sections().any { it.title == "Hey Iris" })
    }

    @Test
    fun onlyDeniedApplicablePermissionsHaveSettingsActions() {
        val sections = PhoneOverview(
            paired = false,
            pcAddress = "https://pc.example",
            switches = emptyMap(),
            permissions = linkedMapOf(Permission.MICROPHONE to true, Permission.PHONE_CONTROL to false),
        ).sections()

        assertEquals(Row.Status("Paired with PC", "Not paired"), sections.first().rows.first())
        val rows = sections.first { it.title == "Android permissions" }.rows.map { it as Row.PermissionState }
        assertEquals(listOf(Permission.MICROPHONE, Permission.PHONE_CONTROL), rows.map { it.permission })
        assertEquals(listOf(null, Settings.ACCESSIBILITY), rows.map { it.settings })
    }

    @Test
    fun onlyCallsAndMirrorControlRequireConfirmation() {
        assertEquals(
            setOf(Switch.CALLS, Switch.MIRROR_CONTROL),
            Switch.entries.filter { it.needsConfirm }.toSet(),
        )
    }
}
