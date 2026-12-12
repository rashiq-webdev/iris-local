package com.jarvis.local.help

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The query -> article expectations of tests/test_help_search.py, plus the parity fixture from the Python engine. */
class HelpSearchTest {
    private val index = HelpTestSupport.index
    private fun top(query: String, n: Int = 3, lang: String = "en") = index.search(query, lang, limit = n).map { it.id }

    private val phrases = mapOf(
        "my AI is not working" to "ai.not-working", "my phone cannot connect" to "con.phone-cannot-connect",
        "Iris cannot hear me" to "voice.cannot-hear-me", "I cannot see my computer" to "rd.cannot-see-computer",
        "the floating button disappeared" to "comp.button-disappeared", "the download is stuck" to "ai.download-interrupted",
        "my computer is very slow" to "ai.slow-computer",
    )
    private val other = mapOf(
        "What happened to Jarvis?" to "inst.what-happened-to-jarvis", "How do I migrate to IRIS?" to "inst.migrate-to-iris",
        "Hey Iris" to "voice.hey-iris", "Is it free?" to "gs.is-it-free", "Does it send my data to the cloud?" to "sec.cloud-off-by-default",
        "how do I stop everything" to "sec.emergency-stop", "the screen on my pc is black" to "rd.blank-display",
        "pairing code expired" to "con.pairing-failed", "which model should I download" to "ai.install-first-model",
    )
    private val tamil = mapOf(
        "என் கணினி மிகவும் மெதுவாக" to "ai.slow-computer", "மிதக்கும் பொத்தான் மறைந்துவிட்டது" to "comp.button-disappeared",
        "பதிவிறக்கம் நின்றுவிட்டது" to "ai.download-interrupted", "தொலைபேசி இணையவில்லை" to "con.phone-cannot-connect",
    )

    @Test fun beginnerPhrasesRankFirst() { for ((q, id) in phrases) assertEquals(q, listOf(id), top(q, 1)) }
    @Test fun otherQuestionsAreInTheTopThree() { for ((q, id) in other) assertTrue(q, id in top(q)) }
    @Test fun tamilQueriesFindTheirArticle() { for ((q, id) in tamil) assertTrue(q, id in top(q, lang = "ta")) }

    @Test fun errorCodesComeFirst() {
        assertEquals(listOf("ai.engine-unavailable"), top("ECONNREFUSED", 1))
        assertEquals(listOf("con.device-permissions"), top("error 403 forbidden", 1))
        assertEquals(listOf("con.pairing-failed"), top("HTTP 401", 1))
        assertEquals(listOf("con.file-transfer"), top("I get a 413", 1))
        assertEquals(listOf("ai.insufficient-storage"), top("ENOSPC", 1))
        assertEquals("ai.engine-unavailable", index.lookupErrorCode("econnrefused").first().id)
    }

    @Test fun plainHowToConnectQueriesFindThePairingGuide() {
        // Found by the usability personas: "connect" and similar searches gave only problem fixes.
        for (q in listOf("connect", "connect my phone", "how to connect my phone to my PC", "pair my phone", "add my PC", "link phone to computer"))
            assertTrue(q + " -> " + top(q), "con.pair-phone" in top(q))
    }

    @Test fun caseAndPunctuationDoNotMatter() {
        for (v in listOf("PHONE CANNOT CONNECT!!!", "  my   phone, cannot  connect?  ", "my phone can't connect")) assertTrue(v, "con.phone-cannot-connect" in top(v))
    }

    @Test fun theTokenizerKeepsTamilWordsWhole() {
        assertEquals(listOf("என்", "கணினி", "மிகவும்"), HelpText.tokenize("என் கணினி, மிகவும்!"))
        assertEquals(listOf("phone", "அ", "12"), HelpText.tokenize("Phone-அ 12"))
        assertEquals("connect", HelpText.stem("connecting"))
        assertEquals("கணினி", HelpText.stem("கணினி"))
    }

    @Test fun phoneFilterHidesWindowsOnlyArticlesAndOddInputNeverThrows() {
        val windowsOnly = HelpTestSupport.kb.all().first { it.platform == "windows" }
        val q = windowsOnly.title.getValue("en")
        assertTrue(index.search(q, limit = 10).any { it.id == windowsOnly.id })
        assertTrue(index.search(q, filters = HelpFilters(platform = "android"), limit = 40).none { it.id == windowsOnly.id })
        for (odd in listOf("", "   ", "!!!", "\"phone\" OR NOT *", "a".repeat(5000), "\u0000\u202e", "NEAR(phone) AND x:y")) index.search(odd)
    }

    @Test fun parityWithThePythonEngine() {
        val cases = HelpTestSupport.fixture().getJSONArray("search")
        assertTrue(cases.length() > 100)
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            val ctx = c.optJSONObject("context")
            val context = HelpContext(featureId = ctx?.optString("feature_id")?.ifEmpty { null } ?: ctx?.optString("screen")?.ifEmpty { null },
                platform = ctx?.optString("platform")?.ifEmpty { null })
            val platform = if (c.isNull("platform")) null else c.getString("platform")
            val hits = index.search(c.getString("query"), c.getString("lang"), context, platform?.let { HelpFilters(platform = it) }, limit = 8)
            val want = c.getJSONArray("hits")
            val label = "${c.getString("query")} [${c.getString("lang")}, $platform, $ctx]"
            assertEquals(label, (0 until want.length()).map { want.getJSONObject(it).getString("id") }, hits.take(want.length()).map { it.id })
            for (j in 0 until want.length()) {
                val w = want.getJSONObject(j)
                assertEquals(label, w.getDouble("score"), hits[j].score, 1e-4 * maxOf(1.0, w.getDouble("score")))
                assertEquals(label, w.getBoolean("tamil_fallback"), hits[j].tamilFallback)
                assertEquals(label, w.getString("language_shown"), hits[j].languageShown)
            }
        }
    }
}
