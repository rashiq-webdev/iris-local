package com.jarvis.local.help

import com.jarvis.local.companion.FeatureRegistry
import com.jarvis.local.companion.FeatureTarget
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class HelpRegistryTest {
    private val python = HelpTestSupport.repo("jarvis_core/help_registry.py").readText()

    private fun tuple(name: String): List<String> {
        val body = Regex("""^$name = \(([^)]*)\)""", RegexOption.MULTILINE).find(python)!!.groupValues[1]
        return Regex("\"([a-z_]+)\"").findAll(body).map { it.groupValues[1] }.toList()
    }

    @Test fun theAllowListsMatchThePythonRegistry() {
        assertEquals(tuple("ANDROID_TABS"), HelpRegistry.TABS)
        assertEquals(tuple("ANDROID_SCREENS"), HelpRegistry.SCREENS)
        assertEquals(tuple("ANDROID_CLASSIC"), HelpRegistry.CLASSIC)
        val actions = Regex("""ActionSpec\("(android\.[a-z_]+)"""").findAll(python).map { it.groupValues[1] }.toList()
        assertEquals(actions, HelpRegistry.ANDROID_ACTIONS)
    }

    @Test fun navigableFeaturesMatchThePythonFeatureTable() {
        val table = Regex("""^ANDROID_FEATURES = \{(.*?)^\}""", setOf(RegexOption.MULTILINE, RegexOption.DOT_MATCHES_ALL)).find(python)!!.groupValues[1]
        val navigable = Regex("\"([a-z_]+)\": \\((?:True|False), \"(tab|screen|classic|local)\", \"([a-z_]+)\"\\)").findAll(table)
            .filter { it.groupValues[2] != "local" }.map { it.groupValues[1] }.toList()
        assertTrue(navigable.size > 20)
        assertEquals(navigable.sorted(), HelpRegistry.NAVIGABLE_FEATURES.sorted())
    }

    private fun parse(json: String) = HelpRegistry.parse(JSONObject(json))

    @Test fun validEntriesResolveToExistingTargets() {
        val tab = (parse("""{"action":"android.open_tab","params":{"tab":"devices"},"label":{"en":"Open Devices"}}""") as HelpRegistry.Parsed.Ok).entry
        assertEquals(FeatureTarget.Tab("devices"), HelpRegistry.resolve(tab))
        assertEquals("Open Devices", HelpRegistry.label(tab, "ta"))
        val screen = (parse("""{"action":"android.open_screen","params":{"screen":"ai_hub"}}""") as HelpRegistry.Parsed.Ok).entry
        assertEquals(FeatureTarget.Screen("ai_hub"), HelpRegistry.resolve(screen))
        val classic = (parse("""{"action":"android.open_classic","params":{"tab":"live"}}""") as HelpRegistry.Parsed.Ok).entry
        assertEquals(FeatureTarget.Classic("live"), HelpRegistry.resolve(classic))
        for (id in HelpRegistry.NAVIGABLE_FEATURES) {
            val e = (parse("""{"action":"android.open_feature","params":{"feature":"$id"}}""") as HelpRegistry.Parsed.Ok).entry
            assertEquals(FeatureRegistry.get(id)!!.target, HelpRegistry.resolve(e))
        }
    }

    @Test fun nothingElseIsAccepted() {
        val bad = listOf(
            """{"action":"android.open_tab","params":{"tab":"nope"}}""", """{"action":"android.open_tab"}""",
            """{"action":"android.open_tab","params":{"tab":"home","extra":"x"}}""", """{"action":"android.open_tab","params":{"tab":1}}""",
            """{"action":"android.open_tab","params":{"tab":"home"},"url":"x"}""", """{"action":"android.open_feature","params":{"feature":"voice_assistant"}}""",
            """{"action":"android.open_feature","params":{"feature":"pause_jarvis"}}""", """{"action":"shell.run","params":{"cmd":"calc"}}""",
            """{"action":"android.open_tab","params":{"tab":"home"},"label":{"fr":"x"}}""", """{"action":"android.open_tab","params":{"tab":"home"},"label":"see https://x.example"}""",
            """{"action":"android.open_tab","params":{"tab":"home"},"label":""}""", """{"action":"android.open_tab","params":{"tab":"home"},"label":${"\"" + "x".repeat(81) + "\""}}""",
        )
        for (b in bad) assertTrue(b, parse(b) is HelpRegistry.Parsed.Invalid)
        assertTrue(HelpRegistry.parse("string") is HelpRegistry.Parsed.Invalid)
        assertTrue(HelpRegistry.parse(null) is HelpRegistry.Parsed.Invalid)
    }

    @Test fun desktopActionsAreRecognisedAndNotShown() {
        assertTrue(parse("""{"action":"desktop.open_ai_hub","params":{"tab":"explore"}}""") is HelpRegistry.Parsed.OtherPlatform)
    }

    @Test fun noFeatureTargetThatIsNotATabScreenOrClassicTabResolves() {
        val deep = HelpNavEntry("android.open_feature", mapOf("feature" to "voice_assistant"), emptyMap())
        assertNull(HelpRegistry.resolve(deep))
        assertNull(HelpRegistry.resolve(HelpNavEntry("desktop.open_section", mapOf("section" to "chat"), emptyMap())))
        assertNotNull(HelpRegistry.resolve(HelpRegistry.nav("android.open_tab", "tab" to "home")))
    }
}
