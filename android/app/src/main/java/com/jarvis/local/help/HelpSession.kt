package com.jarvis.local.help

import com.jarvis.local.companion.FeatureRegistry
import com.jarvis.local.companion.FeatureTarget

/** One page of the in-app Help. Immutable; [HelpSession] keeps the stack so Back works. */
sealed interface HelpPage {
    data object Home : HelpPage
    /** [query] is what the reader typed; [category] narrows to one group when browsing. */
    data class Results(val query: String, val category: String? = null) : HelpPage
    data class Article(val id: String) : HelpPage
    /** A phone check: nothing is read until the reader taps (phase Ask -> Preview -> Result). */
    data class Check(val flowId: String, val phase: Phase = Phase.ASK, val snapshot: HelpSnapshot? = null) : HelpPage {
        enum class Phase { ASK, PREVIEW, RESULT }
    }
}

/**
 * The state of the Help sheet: the language and the page stack. Pure and immutable (JVM-tested), so the Compose layer
 * is only a view of it. The language applies to article text; the interface texts are English (Tamil interface texts
 * would be unreviewed translations).
 */
data class HelpSession(val lang: String = "en", val pages: List<HelpPage> = listOf(HelpPage.Home)) {
    val page: HelpPage get() = pages.last()
    val canGoBack: Boolean get() = pages.size > 1

    fun push(next: HelpPage): HelpSession = if (next == page) this else copy(pages = pages + next)
    fun back(): HelpSession = if (canGoBack) copy(pages = pages.dropLast(1)) else this
    fun replaceTop(next: HelpPage): HelpSession = copy(pages = pages.dropLast(1) + next)
    fun withLang(code: String): HelpSession = copy(lang = if (code == "ta") "ta" else "en")

    /** A typed query: an empty one goes home, anything else becomes the results page (replacing a results page). */
    fun search(query: String): HelpSession {
        val text = query.trim().take(HelpText.MAX_QUERY_CHARS)
        if (text.isEmpty()) return copy(pages = listOf(HelpPage.Home))
        val top = page
        return if (top is HelpPage.Results && top.category == null) replaceTop(HelpPage.Results(text)) else push(HelpPage.Results(text))
    }
}

/** What the Help home shows for the screen the reader came from, and the actions it may take. */
object HelpHome {
    private val PHONE = HelpFilters(platform = "android")

    /** Feature ids whose own screen is this shell tab (home, ai, devices, activity, settings). */
    fun featureIdsForTab(tab: String?): Set<String> =
        if (tab == null) emptySet()
        else FeatureRegistry.ALL.filter { (it.target as? FeatureTarget.Tab)?.tab == tab.lowercase() }.map { it.id }.toSet()

    /** Articles about this screen, beginners first, topped up with general ones; phone articles only. */
    fun suggestions(index: HelpSearchIndex, tab: String?, lang: String, limit: Int = 5): List<HelpHit> {
        val own = index.forFeatures(featureIdsForTab(tab), lang, limit, PHONE)
        if (own.size >= limit) return own
        val general = listOf("troubleshooting", "getting-started").flatMap { category ->
            index.kb.byCategory(category).filter { it.appliesTo(platform = "android") }.sortedBy { it.id }
                .map { index.search(it.title["en"].orEmpty(), lang, filters = PHONE.copy(category = category), limit = 1).firstOrNull() }
        }.filterNotNull()
        return (own + general).distinctBy { it.id }.take(limit)
    }

    fun browse(index: HelpSearchIndex, category: String, lang: String): List<HelpHit> =
        index.kb.byCategory(category).filter { it.appliesTo(platform = "android") }
            .sortedWith(compareBy({ listOf("beginner", "standard", "advanced").indexOf(it.difficulty) }, { it.id }))
            .map { hitOf(it, lang) }

    private fun hitOf(a: HelpArticle, lang: String): HelpHit {
        val v = a.render(lang)
        return HelpHit(a.id, v.part.title, a.category, 0.0, v.part.summary, a.experimental, listOf("browse"), v.languageShown, v.tamilFallback,
            a.tamilReviewed && a.hasTamil)
    }

    /** Category ids that have at least one article for the phone, in the KB's own order. */
    fun categories(index: HelpSearchIndex): List<String> =
        HelpLimits.CATEGORIES.filter { c -> index.kb.byCategory(c).any { it.appliesTo(platform = "android") } }

    val CATEGORY_LABELS = mapOf(
        "getting-started" to "Getting started", "ai-models" to "AI and models", "connecting" to "Connecting devices",
        "remote-desktop" to "Remote desktop", "voice" to "Voice assistant", "companion" to "Floating Companion",
        "productivity" to "Productivity", "privacy-security" to "Privacy and security", "install-update" to "Installation and updates",
        "troubleshooting" to "Troubleshooting",
    )

    /** The screen the app should open for a navigation entry, or null if it is not one the registry can resolve. */
    fun target(entry: HelpNavEntry): FeatureTarget? = HelpRegistry.resolve(entry)
}
