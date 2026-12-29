package com.jarvis.local

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/**
 * Guards for the branding constants (IRIS program P1a). Gradle runs unit tests with the module folder (android/app)
 * as the working directory.
 */
class BrandingTest {
    private fun module(path: String): File = File(path).takeIf { it.exists() } ?: File("app/$path")
    private fun text(path: String): String = module(path).readText()

    private fun xmlString(name: String): String {
        val match = Regex("""<string[^>]*\bname="$name"[^>]*>([^<]*)</string>""").find(text("src/main/res/values/branding.xml"))
        return requireNotNull(match) { "branding.xml has no string $name" }.groupValues[1]
    }

    @Test
    fun theTwoNamesAreDistinctAndTheWakePhraseIsHeyIris() {
        assertEquals("IRIS Local", Branding.PRODUCT)
        assertEquals("Iris", Branding.ASSISTANT)
        assertNotEquals(Branding.PRODUCT, Branding.ASSISTANT)
        assertEquals("Hey Iris", Branding.WAKE_PHRASE)   // owner's decision 2026-12-08: Hey Iris only
        assertEquals("Iris Setup", Branding.SETUP)
        assertEquals("Iris Help", Branding.HELP)
    }

    @Test
    fun theResourceNamesAgreeWithTheKotlinConstants() {
        assertEquals(Branding.PRODUCT, xmlString("brand_product_name"))
        assertEquals(Branding.ASSISTANT, xmlString("brand_assistant_name"))
        assertEquals(Branding.WAKE_PHRASE, xmlString("brand_wake_phrase"))
        assertEquals(Branding.TAGLINE, xmlString("brand_tagline"))
        assertEquals("${Branding.ASSISTANT}: phone notifications on the PC", xmlString("brand_label_notifications"))
        assertEquals("Send to ${Branding.ASSISTANT} PC", xmlString("brand_label_share"))
        assertEquals("${Branding.ASSISTANT} phone control", xmlString("brand_label_phone_control"))
        assertEquals("${Branding.ASSISTANT} (small)", xmlString("brand_label_widget_small"))
        assertEquals("${Branding.ASSISTANT} (wide)", xmlString("brand_label_widget_wide"))
    }

    @Test
    fun theMovedResourceStringsUseTheAssistantName() {
        val expected = mapOf(
            "companion_share_label" to "Ask ${Branding.ASSISTANT}",
            "companion_tile_label" to "${Branding.ASSISTANT} orb",
            "companion_widget_small_description" to "Unread ${Branding.ASSISTANT} alerts and three shortcuts.",
            "companion_widget_wide_description" to "Unread ${Branding.ASSISTANT} alerts and four shortcuts.",
            "companion_sc_ask_short" to "Ask ${Branding.ASSISTANT}",
            "companion_sc_ask_long" to "Ask ${Branding.ASSISTANT}",
            "companion_sc_voice_long" to "Talk to ${Branding.ASSISTANT} (Voice)",
            "companion_sc_pause_short" to "Pause ${Branding.ASSISTANT}",
            "companion_sc_pause_long" to "Pause ${Branding.ASSISTANT} (emergency stop)",
        )
        for ((name, value) in expected) assertEquals(name, value, xmlString(name))
        assertTrue(xmlString("phone_control_description").startsWith("Lets ${Branding.ASSISTANT} do what you ask"))
        val everyString = Regex("""<string[^>]*>([^<]*)</string>""").findAll(text("src/main/res/values/branding.xml"))
        for (match in everyString) {
            assertFalse(match.groupValues[1], match.groupValues[1].replace(Branding.WAKE_PHRASE, "").contains(Branding.LEGACY_NAME))
        }
    }

    @Test
    fun theManifestLabelsComeFromResourcesNotLiterals() {
        val manifest = text("src/main/AndroidManifest.xml")
        assertTrue(manifest.contains("""android:label="@string/brand_assistant_name""""))
        val literalLabels = Regex("""android:label="([^@"][^"]*)"""").findAll(manifest).map { it.groupValues[1] }.toList()
        for (label in literalLabels) assertFalse("literal label $label shows the old name", label.contains(Branding.LEGACY_NAME))
    }

    @Test
    fun internalIdentifiersAreUntouched() {
        val gradle = text("build.gradle.kts")
        assertTrue(gradle.contains("""namespace = "${Branding.Compat.APPLICATION_ID}""""))
        assertTrue(gradle.contains("""applicationId = "${Branding.Compat.APPLICATION_ID}""""))
        assertEquals("com.jarvis.local", Branding.Compat.APPLICATION_ID)
        val manifest = text("src/main/AndroidManifest.xml")
        for (component in listOf(".JarvisService", ".JarvisNotifications", ".companion.access.JarvisTileService",
            ".companion.access.JarvisWidgetSmall", ".companion.access.JarvisWidgetWide")) {
            assertTrue("$component renamed", manifest.contains("""android:name="$component""""))
        }
        assertTrue(manifest.contains("""android:scheme="${Branding.Compat.DEEP_LINK_SCHEME}""""))
        assertEquals("jarvis-connect-identity", Branding.Compat.KEYSTORE_IDENTITY_ALIAS)
        assertEquals("jarvis-brain-key", Branding.Compat.KEYSTORE_BRAIN_ALIAS)
        assertTrue(text("src/main/java/com/jarvis/local/DeviceIdentity.kt").contains(Branding.Compat.KEYSTORE_IDENTITY_ALIAS))
        assertTrue(text("src/main/java/com/jarvis/local/Secrets.kt").contains(Branding.Compat.KEYSTORE_BRAIN_ALIAS))
        assertTrue(text("src/main/java/com/jarvis/local/Iris.kt").contains(Branding.Compat.DEVICE_HEADER))
    }

    @Test
    fun theOldNameIsNotVisibleInTheCompanionStrings() {
        val res = module("src/main/res")
        val xmls = res.walkTopDown().filter { it.isFile && it.extension == "xml" && (it.name.startsWith("companion_") || it.name == "branding.xml" || it.name == "phone_control.xml") }.toList()
        assertTrue(xmls.isNotEmpty())
        for (f in xmls) {
            val body = f.readText().replace(Regex("<!--.*?-->", RegexOption.DOT_MATCHES_ALL), "")
            for (m in Regex(">([^<>@]+)</string>").findAll(body)) {
                assertFalse("${f.name}: ${m.groupValues[1]}", m.groupValues[1].replace(Branding.WAKE_PHRASE, "").contains(Branding.LEGACY_NAME, ignoreCase = true))
            }
            for (m in Regex("""android:(?:label|description|shortcut\w*Label|contentDescription)="([^"@][^"]*)"""").findAll(body)) {
                assertFalse("${f.name}: ${m.groupValues[1]}", m.groupValues[1].contains(Branding.LEGACY_NAME, ignoreCase = true))
            }
        }
        // Every manifest label that points at a resource resolves to a string without the old name.
        val manifestText = text("src/main/AndroidManifest.xml")
        val valuesText = File(res, "values").listFiles().orEmpty().joinToString(" ") { it.readText() }
        for (m in Regex("""android:label="@string/(\w+)"""").findAll(manifestText)) {
            val v = Regex("""<string[^>]*name="${m.groupValues[1]}"[^>]*>([^<]*)</string>""").find(valuesText)?.groupValues?.get(1)
            assertTrue("manifest label ${m.groupValues[1]} is not defined", v != null)
            assertFalse("manifest label ${m.groupValues[1]}: $v", v!!.contains(Branding.LEGACY_NAME, ignoreCase = true))
        }
        // Every shortcut label points at a defined resource.
        val allValues = File(res, "values").listFiles().orEmpty().joinToString(" ") { it.readText() }
        val shortcuts = text("src/main/res/xml/companion_shortcuts.xml")
        for (m in Regex("""Label="@string/(\w+)"""").findAll(shortcuts)) {
            val name = m.groupValues[1]
            val defined = allValues.contains("name=\"" + name + "\"")
            assertTrue("shortcut label $name is not defined", defined)
        }
    }

    @Test
    fun theOldNameIsNotVisibleInTheCompanionKotlinText() {
        // A string literal with the old name in it that is not an identifier (a class or log tag) is text a person could see.
        val root = module("src/main/java/com/jarvis/local/companion")
        val identifier = Regex("[A-Za-z0-9_.$:/-]+")
        var scanned = 0
        for (f in root.walkTopDown().filter { it.isFile && it.extension == "kt" }) {
            scanned++
            for ((n, raw) in f.readLines().withIndex()) {
                val line = raw.trim()
                if (line.startsWith("//") || line.startsWith("*") || line.startsWith("/*") || line.startsWith("import ")) continue
                for (m in Regex("\"([^\"]*)\"").findAll(raw.substringBefore(" // "))) {
                    val lit = m.groupValues[1]
                    if (lit.contains(Branding.LEGACY_NAME, ignoreCase = true) && (lit.equals(Branding.LEGACY_NAME, ignoreCase = true) || !identifier.matches(lit)) && !lit.contains("jarvis://")) fail("${f.name}:${n + 1} shows the old name: $lit")
                }
            }
        }
        assertTrue(scanned > 10)
    }

    @Test
    fun theOrbWindowTitleIsNotTheOldName() {
        assertFalse(text("src/main/java/com/jarvis/local/companion/ui/CompanionOverlayController.kt").contains("title = \"JarvisCompanion\""))
    }
}
