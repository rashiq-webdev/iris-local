package com.jarvis.local.companion

import org.junit.Assert.*
import org.junit.Test

class FeatureRegistryTest {
    /** Every screen name in the PC's TARGETS, read from its source: a new one there must open something here. */
    @Test fun everyScreenAPcAlertNamesOpensSomething() {
        val source = generateSequence(java.io.File("").absoluteFile) { it.parentFile }
            .map { java.io.File(it, "jarvis_core/companion_events.py") }.first { it.exists() }.readText()
        val names = Regex("""TARGETS = \(([^)]*)\)""").findAll(source).map { it.groupValues[1] }.first { "approvals" in it }
            .let { list -> Regex("\"([a-z_]+)\"").findAll(list).map { it.groupValues[1] }.toList() }
        assertTrue(names.size >= 13)
        for (name in names) assertNotNull(name, FeatureRegistry.alertTarget(name))
        assertEquals(FeatureTarget.Screen("claude_codex"), FeatureRegistry.alertTarget("claude_code"))
        assertNull(FeatureRegistry.alertTarget("rm -rf"))
    }

    private val paired = DeviceSnapshot(paired = true, pcReachable = true, grants = setOf("camera"),
        permissions = setOf("android.permission.RECORD_AUDIO"))

    @Test fun idsAreUniqueAndEveryCategoryHasFeatures() {
        assertEquals(FeatureRegistry.ALL.size, FeatureRegistry.ALL.map { it.id }.toSet().size)
        FeatureCategory.entries.forEach { assertTrue(it.name, FeatureRegistry.inCategory(it).isNotEmpty()) }
    }

    @Test fun targetsNeverCarryCommandsAndLocalActionsAreKnown() {
        for (f in FeatureRegistry.ALL) {
            when (val t = f.target) {
                is FeatureTarget.LocalAction -> assertTrue(f.id, t.actionId in LocalActions.ALL)
                is FeatureTarget.Tab -> assertTrue(t.tab in setOf("home", "ai", "devices", "activity", "settings"))
                is FeatureTarget.Screen -> assertTrue(t.screen in setOf("ai_hub", "this_phone", "lock_control", "pc_live", "iris_live", "pc_tools", "pc_files", "pc_mic", "pc_sound", "pc_cam", "pc_talk", "pc_senses", "claude_codex"))
                is FeatureTarget.Classic -> assertTrue(t.tab in setOf("live", "screen", "pc", "home"))
                is FeatureTarget.DeepLink -> assertTrue(t.uri.startsWith("https://") || t.uri.startsWith("jarvis://"))
            }
        }
    }

    @Test fun unstableFeaturesAreNeverReportedAvailable() {
        val everything = DeviceSnapshot(true, true, null, FeatureRegistry.ALL.flatMap { it.capability.permissions }.toSet(),
            AccessKind.entries.toSet(), FeatureRegistry.ALL.flatMap { it.capability.switches }.toSet())
        for (f in FeatureRegistry.ALL.filter { !it.stable }) {
            assertEquals(f.id, Availability.EXPERIMENTAL, FeatureRegistry.availability(f, everything).availability)
        }
        for (f in FeatureRegistry.ALL.filter { it.stable }) {
            assertEquals(f.id, Availability.AVAILABLE, FeatureRegistry.availability(f, everything).availability)
        }
    }

    @Test fun unpairedPhoneNeedsPc() {
        val s = FeatureRegistry.availability("pc_status", DeviceSnapshot())
        assertEquals(Availability.NEEDS_PC, s.availability); assertTrue(s.reason.contains("Pair"))
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("ask_jarvis", DeviceSnapshot()).availability)
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("pause_jarvis", DeviceSnapshot()).availability)
    }

    @Test fun unreachablePcNeedsPc() {
        val s = FeatureRegistry.availability("remote_desktop", paired.copy(pcReachable = false))
        assertEquals(Availability.NEEDS_PC, s.availability)
        assertTrue(s.reason.contains("reached"))
    }

    @Test fun missingGrantIsReportedOnlyWhenGrantsAreKnown() {
        assertEquals(Availability.NEEDS_GRANT, FeatureRegistry.availability("pc_files", paired).availability)
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("pc_files", paired.copy(grants = setOf("files.read"))).availability)
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("pc_files", paired.copy(grants = null)).availability)
    }

    @Test fun sendingAFileNeedsBothFileGrants() {
        // The PC lists shared folders with files.read and takes the upload with files.write; a device with only one is refused.
        assertEquals(Availability.NEEDS_GRANT, FeatureRegistry.availability("file_transfer", paired.copy(grants = setOf("files.write"))).availability)
        assertEquals(Availability.NEEDS_GRANT, FeatureRegistry.availability("file_transfer", paired.copy(grants = setOf("files.read"))).availability)
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("file_transfer", paired.copy(grants = setOf("files.read", "files.write"))).availability)
    }

    @Test fun microphoneAndAccessNeeded() {
        val noMic = paired.copy(permissions = emptySet())
        assertEquals(Availability.NEEDS_PERMISSION, FeatureRegistry.availability("voice_assistant", noMic).availability)
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("voice_assistant", paired).availability)
        val sync = paired.copy(grants = setOf("notifications"))
        val s = FeatureRegistry.availability("notification_sync", sync)
        assertEquals(Availability.NEEDS_PERMISSION, s.availability); assertTrue(s.reason.contains("notification access"))
        val access = sync.copy(access = setOf(AccessKind.NOTIFICATION_LISTENER))
        assertEquals(Availability.NEEDS_PERMISSION, FeatureRegistry.availability("notification_sync", access).availability)  // switch still off
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("notification_sync", access.copy(switchesOn = setOf("notifications-to-pc"))).availability)
    }

    @Test fun unknownFeatureIsUnavailable() {
        assertEquals(Availability.UNAVAILABLE, FeatureRegistry.availability("nope", paired).availability)
    }

    @Test fun libraryFavoritesOrderRecentsSearchPersist() {
        val store = MemoryStore()
        val lib = FeatureLibrary(store)
        assertTrue(lib.toggleFavorite("pc_files")); lib.setFavorite("ask_jarvis", true); lib.setFavorite("bogus", true)
        assertEquals(listOf("pc_files", "ask_jarvis"), lib.favorites().map { it.id })
        lib.setOrder(listOf("pc_files", "ask_jarvis", "bogus"))
        assertEquals("pc_files", lib.ordered().first().id)
        assertEquals(FeatureRegistry.ALL.size, lib.ordered().size)
        assertEquals("ask_jarvis", lib.ordered(FeatureCategory.INTELLIGENCE).first().id)
        for (i in 1..12) lib.recordUse(FeatureRegistry.ALL[i].id)
        lib.recordUse("ask_jarvis")
        assertEquals(FeatureLibrary.MAX_RECENTS, lib.recents().size); assertEquals("ask_jarvis", lib.recents().first().id)
        val again = FeatureLibrary(store)  // persisted
        assertEquals(listOf("pc_files", "ask_jarvis"), again.favorites().map { it.id }); assertEquals("ask_jarvis", again.recents().first().id)
        assertFalse(again.toggleFavorite("pc_files")); assertEquals(listOf("ask_jarvis"), again.favorites().map { it.id })
        assertEquals("pause_jarvis", lib.search("pause").first().id)
        assertEquals("pc_camera", lib.search("webcam").first().id)
        assertTrue(lib.search("zzzzzz").isEmpty()); assertTrue(lib.search("  ").isEmpty())
        assertTrue(lib.search("remote pc").isNotEmpty())  // category words match
        lib.clear(); assertTrue(lib.favorites().isEmpty())
    }
}
