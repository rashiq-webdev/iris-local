package com.jarvis.local.companion

import org.junit.Assert.*
import org.junit.Test
import java.io.File

class DeviceGrantsTest {
    private fun temp() = File.createTempFile("grants", ".json").also { it.deleteOnExit() }

    @Test fun readsTheGrantsFromAConnectInfoBody() {
        assertEquals(setOf("assistant", "files.write"), DeviceGrants.parse("""{"identity":"none","grants":["assistant","files.write"]}"""))
        assertEquals(emptySet<String>(), DeviceGrants.parse("""{"grants":[]}"""))
    }

    @Test fun anOlderPcOrABadBodyMeansUnknownNotNone() {
        // Unknown must stay null: the tile then asks the PC when used instead of being greyed for everyone.
        assertNull(DeviceGrants.parse("""{"identity":"none"}"""))
        assertNull(DeviceGrants.parse("not json"))
        assertNull(DeviceGrants.parse("""{"grants":"files.read"}"""))
    }

    @Test fun savedGrantsAreReadBackAndMissingFileIsUnknown() {
        val file = temp()
        file.delete()
        assertNull(DeviceGrants.load(file))
        DeviceGrants.save(file, setOf("files.read", "files.write"))
        assertEquals(setOf("files.read", "files.write"), DeviceGrants.load(file))
        file.writeText("garbage")
        assertNull(DeviceGrants.load(file))
    }

    @Test fun sendFileIsGreyedFromTheSavedGrants() {
        val paired = DeviceSnapshot(paired = true, pcReachable = null, grants = DeviceGrants.parse("""{"grants":["files.write"]}"""))
        assertEquals(Availability.NEEDS_GRANT, FeatureRegistry.availability("file_transfer", paired).availability)
        val both = paired.copy(grants = DeviceGrants.parse("""{"grants":["files.read","files.write"]}"""))
        assertEquals(Availability.AVAILABLE, FeatureRegistry.availability("file_transfer", both).availability)
    }
}
