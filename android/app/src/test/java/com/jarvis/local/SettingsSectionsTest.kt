package com.jarvis.local

import com.jarvis.local.PhoneOverview.Permission
import com.jarvis.local.PhoneOverview.Row
import com.jarvis.local.PhoneOverview.Settings
import com.jarvis.local.PhoneOverview.Switch
import org.junit.Assert.assertEquals
import org.junit.Test

class SettingsSectionsTest {
    @Test
    fun overviewKeepsSectionOrderAndRows() {
        val address = "http://192.0.2.10:8765"
        val switches = linkedMapOf(
            Switch.RING_MEDIA to true,
            Switch.CALLS to false,
            Switch.NOTIFICATIONS to true,
            Switch.MIRROR_CONTROL to false,
        )
        val overview = PhoneOverview(
            paired = true,
            pcAddress = address,
            switches = switches,
            permissions = linkedMapOf(Permission.MICROPHONE to true, Permission.OVERLAY to false),
        )

        assertEquals(
            listOf(
                PhoneOverview.Section(
                    "Connection to your PC",
                    listOf(Row.Status("Paired with PC", "Paired"), Row.Status("PC address", address)),
                ),
                PhoneOverview.Section(
                    "What your PC may do on this phone",
                    switches.map { (id, enabled) -> Row.Toggle(id, enabled) },
                ),
                PhoneOverview.Section(
                    "Android permissions",
                    listOf(Row.PermissionState(Permission.MICROPHONE, true), Row.PermissionState(Permission.OVERLAY, false)),
                ),
                PhoneOverview.Section("App updates", listOf(Row.CheckForUpdates)),
            ),
            overview.sections(),
        )
    }

    @Test
    fun callsAndMirrorControlRequireConfirmationWhenEnabled() {
        assertEquals(setOf(Switch.CALLS, Switch.MIRROR_CONTROL), Switch.values().filter { it.needsConfirm }.toSet())
    }

    @Test
    fun missingPermissionsExposeTheirSettingsDestination() {
        Permission.values().forEach { permission ->
            assertEquals(permission.settings, Row.PermissionState(permission, false).settings)
            assertEquals(null as Settings?, Row.PermissionState(permission, true).settings)
        }
    }
}
