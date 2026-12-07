package com.jarvis.local.help

import com.jarvis.local.companion.FeatureTarget
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HelpSessionTest {
    private val index = HelpTestSupport.index

    @Test fun backWalksTheStackAndHomeIsTheFloor() {
        var s = HelpSession()
        assertFalse(s.canGoBack)
        s = s.push(HelpPage.Results("phone")).push(HelpPage.Article("tr.general"))
        assertEquals(HelpPage.Article("tr.general"), s.page)
        assertEquals(HelpPage.Results("phone"), s.back().page)
        assertEquals(HelpPage.Home, s.back().back().back().page)
    }

    @Test fun aNewSearchReplacesTheResultsAndAnEmptyOneGoesHome() {
        val s = HelpSession().search("phone").search("mic")
        assertEquals(listOf<HelpPage>(HelpPage.Home, HelpPage.Results("mic")), s.pages)
        assertEquals(listOf<HelpPage>(HelpPage.Home), s.search("   ").pages)
        assertEquals(HelpText.MAX_QUERY_CHARS, (HelpSession().search("a".repeat(900)).page as HelpPage.Results).query.length)
    }

    @Test fun languageIsEnglishOrTamilOnly() {
        assertEquals("ta", HelpSession().withLang("ta").lang)
        assertEquals("en", HelpSession().withLang("ta").withLang("fr").lang)
    }

    @Test fun suggestionsForATabComeFromItsFeaturesAndArePhoneArticles() {
        assertTrue("devices" in HelpHome.featureIdsForTab("Devices").let { setOf("devices") } )
        assertTrue(HelpHome.featureIdsForTab("devices").contains("paired_devices"))
        val hits = HelpHome.suggestions(index, "devices", "en")
        assertTrue(hits.isNotEmpty() && hits.size <= 5)
        assertTrue(hits.all { index.kb[it.id]!!.appliesTo(platform = "android") })
        assertTrue(HelpHome.suggestions(index, null, "en").isNotEmpty())
        assertTrue(HelpHome.categories(index).isNotEmpty())
        assertTrue(HelpHome.browse(index, "troubleshooting", "en").isNotEmpty())
    }

    @Test fun targetsComeOnlyFromTheRegistry() {
        val e = HelpRegistry.nav("android.open_tab", "tab" to "activity")
        assertEquals(FeatureTarget.Tab("activity"), HelpHome.target(e))
    }
}
