package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import javax.xml.parsers.DocumentBuilderFactory

/** The setup's text lives in resources: English and Tamil stay on the same keys, the same placeholders, and no hard-coded names. */
class SetupStringsTest {
    private fun load(path: String): Map<String, String> {
        val file = listOf(File(path), File("app/$path")).first { it.isFile }
        val doc = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(file)
        val nodes = doc.getElementsByTagName("string")
        return (0 until nodes.length).associate { nodes.item(it).attributes.getNamedItem("name").nodeValue to nodes.item(it).textContent }
    }

    private val english get() = load("src/main/res/values/setup_strings.xml")
    private val tamil get() = load("src/main/res/values-ta/setup_strings.xml")
    private val placeholder = Regex("""%\d\$[sd]""")

    @Test
    fun tamilHasEveryKeyEnglishHasAndNothingElse() {
        assertEquals(english.keys, tamil.keys)
        assertTrue(english.size > 100)
    }

    @Test
    fun placeholdersMatchKeyByKey() {
        for ((key, text) in english) {
            val en = placeholder.findAll(text).map { it.value }.toSet()
            val ta = placeholder.findAll(tamil.getValue(key)).map { it.value }.toSet()
            assertEquals("placeholders of $key", en, ta)
        }
    }

    @Test
    fun noStringTypesTheAssistantNameTheLegacyNameOrTheWakePhrase() {
        for ((key, text) in english + tamil) {
            assertFalse("$key hard-codes the assistant name", text.contains(Branding.ASSISTANT))
            assertFalse("$key hard-codes the product name", text.contains(Branding.PRODUCT))
            assertFalse("$key hard-codes the legacy name", text.contains(Branding.LEGACY_NAME))
            assertFalse("$key claims a wake phrase that does not work", text.contains("Hey Iris", ignoreCase = true))
        }
    }

    @Test
    fun theWakePhraseComesFromTheConstantAndOnlyWhereNeeded() {
        // setup_action_result takes the phone's answer as its second argument, not the phrase.
        val withWake = (english - "setup_action_result").filterValues { it.contains("%2\$s") }.keys
        assertEquals(setOf("setup_goal_talk_hint", "setup_perm_microphone_why"), withWake)
    }

    @Test
    fun tamilIsMarkedUnreviewed() {
        val file = listOf(File("src/main/res/values-ta/setup_strings.xml"), File("app/src/main/res/values-ta/setup_strings.xml")).first { it.isFile }
        assertTrue(file.readText(Charsets.UTF_8).contains("UNREVIEWED"))
    }

    @Test
    fun noTamilValueIsEmptyOrJustACopyOfTheEnglishOnePlainAscii() {
        for ((key, text) in tamil) {
            assertTrue("$key is empty", text.isNotBlank())
            // Brand words and the language name may stay Latin; whole sentences must not be left in English.
            val tamilLetters = text.count { it in '஀'..'௿' }
            if (text.length > 30) assertTrue("$key looks untranslated", tamilLetters > 0)
        }
    }

    @Test
    fun everyStepHasATitleAndAReasonResource() {
        // Each permission step has title, why and refused text; each stage has a title.
        for (name in listOf("microphone", "phone_control", "pc_notifications", "background")) {
            for (part in listOf("title", "why", "refused")) assertTrue("setup_perm_${name}_$part", "setup_perm_${name}_$part" in english)
        }
        for (key in listOf("setup_welcome_title", "setup_language_title", "setup_goals_title", "setup_connect_title",
            "setup_connection_title_paired", "setup_connection_title_none", "setup_companion_title", "setup_notifications_title",
            "setup_action_title", "setup_tour_title", "setup_ready_title", "setup_status_title")) assertTrue(key, key in english)
    }
}
