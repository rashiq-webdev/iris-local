package com.jarvis.local.companion.ui

import com.jarvis.local.Branding
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrbConfigTest {
    @Test fun missingOrCorruptFileIsDisabled() {
        assertFalse(OrbConfig.fromJson(null).enabled)
        assertFalse(OrbConfig.fromJson("").enabled)
        assertFalse(OrbConfig.fromJson("{not json").enabled)
        assertFalse(OrbConfig.fromJson("[]").enabled)
        assertFalse(OrbConfig.fromJson("{\"enabled\": \"yes\"}").enabled)
        assertFalse(OrbConfig.read(File("does-not-exist-xyz.json")).enabled)
    }

    @Test fun disabledByDefault() {
        assertFalse(OrbConfig().enabled)
        assertFalse(OrbConfig.DISABLED.enabled)
    }

    @Test fun roundTrip() {
        val c = OrbConfig(enabled = true, paused = true, name = "Friday", accent = OrbAccent.AMBER, surface = OrbSurface.AMOLED,
            sizeDp = 64, opacityPercent = 70, intensity = AnimationIntensity.LOW, reducedMotion = true,
            updateStyle = UpdateStyle.OFF, pinned = listOf("chat", "voice"),
            gestures = GestureAssignments.DEFAULT.with(OrbGesture.DOUBLE_TAP, OrbAction.OPEN_CHAT),
            portrait = OrbPlacement(Edge.LEFT, 0.25f), landscape = OrbPlacement(Edge.RIGHT, 0.8f))
        assertEquals(c, OrbConfig.fromJson(c.toJson()))
    }

    @Test fun valuesAreClamped() {
        val c = OrbConfig(sizeDp = 500, opacityPercent = 0, name = "  \u0007  ", pinned = listOf("ok_1", "BAD ID", "ok_1")).sane()
        assertEquals(OrbConfig.SIZE_MAX, c.sizeDp)
        assertEquals(OrbConfig.OPACITY_MIN, c.opacityPercent)
        assertEquals(Branding.ASSISTANT, c.name)
        assertEquals(listOf("ok_1"), c.pinned)
        assertEquals(OrbConfig.SIZE_MIN, OrbConfig(sizeDp = -9).sane().sizeDp)
    }

    @Test fun unknownEnumsFallBackToDefaults() {
        val c = OrbConfig.fromJson("{\"enabled\":true,\"accent\":\"PINK\",\"intensity\":\"X\",\"portrait\":{\"edge\":\"TOP\",\"y\":9}}")
        assertTrue(c.enabled)
        assertEquals(OrbAccent.CYAN, c.accent)
        assertEquals(AnimationIntensity.MEDIUM, c.intensity)
        assertEquals(Edge.RIGHT, c.portrait.edge)
        assertEquals(1f, c.portrait.yFraction, 0f)
    }

    @Test fun positionsAreRememberedPerOrientation() {
        val c = OrbConfig().withPlacement(Orientation.PORTRAIT, OrbPlacement(Edge.LEFT, 0.1f))
            .withPlacement(Orientation.LANDSCAPE, OrbPlacement(Edge.RIGHT, 0.9f))
        assertEquals(OrbPlacement(Edge.LEFT, 0.1f), c.placement(Orientation.PORTRAIT))
        assertEquals(OrbPlacement(Edge.RIGHT, 0.9f), c.placement(Orientation.LANDSCAPE))
        val again = OrbConfig.fromJson(c.toJson())
        assertEquals(c.placement(Orientation.PORTRAIT), again.placement(Orientation.PORTRAIT))
        assertEquals(c.placement(Orientation.LANDSCAPE), again.placement(Orientation.LANDSCAPE))
    }

    @Test fun fileWriteAndReadBack() {
        val dir = java.nio.file.Files.createTempDirectory("orbcfg").toFile()
        try {
            val f = File(dir, "companion-overlay.json")
            assertTrue(OrbConfig.write(f, OrbConfig(enabled = true, name = "Ada")))
            assertEquals("Ada", OrbConfig.read(f).name)
            assertTrue(OrbConfig.read(f).enabled)
            f.writeText("garbage")
            assertFalse(OrbConfig.read(f).enabled)       // corrupt -> fail closed
        } finally { dir.deleteRecursively() }
    }

    @Test fun gestureAssignmentsAlwaysKeepAWayToOpenThePanel() {
        var g = GestureAssignments.DEFAULT
        g = g.with(OrbGesture.TAP, OrbAction.VOICE)
        assertEquals(OrbAction.OPEN_PANEL, g.action(OrbGesture.TAP))   // the only OPEN_PANEL was replaced: restored
        g = g.with(OrbGesture.DOUBLE_TAP, OrbAction.OPEN_PANEL).with(OrbGesture.TAP, OrbAction.OPEN_CHAT)
        assertEquals(OrbAction.OPEN_CHAT, g.action(OrbGesture.TAP))    // another gesture still opens it
        assertTrue(g.doubleTapUsed)
        assertFalse(g.with(OrbGesture.DOUBLE_TAP, OrbAction.NONE).doubleTapUsed)
    }

    @Test fun gestureAssignmentsParseSafely() {
        assertEquals(GestureAssignments.DEFAULT, GestureAssignments.fromStrings(null))
        val g = GestureAssignments.fromStrings(mapOf("TAP" to "NOPE", "LONG_PRESS" to "OPEN_CHAT", "WHAT" to "VOICE"))
        assertEquals(OrbAction.OPEN_PANEL, g.action(OrbGesture.TAP))
        assertEquals(OrbAction.OPEN_CHAT, g.action(OrbGesture.LONG_PRESS))
        val none = GestureAssignments.fromStrings(OrbGesture.values().associate { it.name to "NONE" })
        assertEquals(OrbAction.OPEN_PANEL, none.action(OrbGesture.TAP))
    }

    @Test fun untrustedTextIsCleaned() {
        assertEquals("", UntrustedText.sanitize(null))
        assertEquals("hello world", UntrustedText.sanitize("  hello \n\t world  "))
        assertEquals("abc", UntrustedText.sanitize("a‮b\u0000c"))      // bidi override and NUL removed
        val long = UntrustedText.sanitize("x".repeat(500), 50)
        assertEquals(50, long.length); assertTrue(long.endsWith("…"))
        val emoji = UntrustedText.sanitize("a".repeat(48) + "😀😀", 50)
        assertTrue(emoji.length <= 50 && !Character.isHighSurrogate(emoji[emoji.length - 1]))
    }

    private fun savedName(name: String?) = OrbConfig.fromJson(
        "{\"enabled\":true" + (if (name != null) ",\"name\":\"$name\"" else "") + "}").name

    @Test fun legacyJarvisNameMigratesToTheAssistantName() {
        assertEquals(Branding.ASSISTANT, savedName("Jarvis"))
        assertEquals(Branding.ASSISTANT, savedName("jarvis"))
        assertEquals(Branding.ASSISTANT, savedName("  JARVIS  "))
        assertEquals(Branding.ASSISTANT, savedName(""))
        assertEquals(Branding.ASSISTANT, savedName("   "))
        assertEquals(Branding.ASSISTANT, savedName(null))
    }

    @Test fun aNameTheUserTypedIsKept() {
        assertEquals("Friday", savedName("Friday"))
        assertEquals("Jarvis Jr", savedName("Jarvis Jr"))   // only the exact legacy default is migrated
        assertEquals("Ada", OrbConfig.fromJson(OrbConfig(enabled = true, name = "Ada").toJson()).name)
    }

    @Test fun migratedNameIsWrittenBackAsTheNewName() {
        val migrated = OrbConfig.fromJson("{\"enabled\":true,\"name\":\"Jarvis\"}")
        assertTrue(migrated.toJson().contains("\"name\":\"${Branding.ASSISTANT}\""))
    }
}
