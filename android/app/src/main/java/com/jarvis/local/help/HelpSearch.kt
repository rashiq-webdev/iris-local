package com.jarvis.local.help

import kotlin.math.ln

/**
 * Offline search over the Help knowledge base: a line-by-line port of the built-in scorer of
 * `jarvis_core/help_search.py` (its `force_fallback` engine: a plain JVM and Android SQLite have no FTS5 guarantee).
 * Same tokenizer (ASCII words and Tamil words: Tamil letters are U+0B80..U+0BFF and a Tamil word must stay whole), same
 * stop words, light stemming, synonyms, field weights, coverage bonus, error-code priority, context boost and filters.
 * HelpParityTest checks the results against a fixture generated from the Python engine. The whole KB is indexed (the
 * inverse document frequency depends on the article set) and the platform filter applies to the results only.
 *
 * Tamil query words match by prefix, like the Python fallback: only words that occur somewhere in the KB score, so
 * Tamil search here is less forgiving than the PC's FTS5 engine (which also matches by prefix inside the index).
 * User text never builds code or a regular expression: it is only split into tokens and compared.
 */
object HelpText {
    const val MAX_QUERY_CHARS = 300
    const val MAX_QUERY_TOKENS = 24
    private val TOKEN_RE = Regex("[a-z0-9]+|[\u0B80-\u0BFF]+")

    private fun isAscii(token: String) = token.all { it.code < 128 }
    private fun isAsciiAlpha(token: String) = token.isNotEmpty() && token.all { it in 'a'..'z' || it in 'A'..'Z' }

    fun stem(token: String): String {
        if (isAscii(token) && isAsciiAlpha(token)) {
            if (token.length > 5 && token.endsWith("ing")) return token.dropLast(3)
            if (token.length > 4 && token.endsWith("ed")) return token.dropLast(2)
            if (token.length > 3 && token.endsWith("s") && !token.endsWith("ss")) return token.dropLast(1)
        }
        return token
    }

    /** Lower-cased word tokens: ASCII words and Tamil words. */
    fun tokenize(text: String): List<String> =
        TOKEN_RE.findAll(text.lowercase().replace("'", "").replace("\u2019", "")).map { it.value }.toList()

    fun terms(text: String): List<String> = tokenize(text).map(::stem)
    internal fun ascii(token: String) = isAscii(token)
}

data class HelpHit(
    val id: String, val title: String, val category: String, val score: Double, val summary: String,
    val experimental: Boolean, val match: List<String>, val languageShown: String, val tamilFallback: Boolean,
    val tamilReviewed: Boolean,
)

/** What a search may be narrowed by; `platform` "android" hides articles that are only about the PC app. */
data class HelpFilters(
    val category: String? = null, val difficulty: String? = null, val experimental: Boolean? = null,
    val platform: String? = null, val appVersion: String? = null,
)

/** Where the reader is: a feature id or screen name boosts matching articles (x1.35). */
data class HelpContext(val featureId: String? = null, val category: String? = null, val platform: String? = null)

class HelpSearchIndex(val kb: HelpKnowledgeBase) {
    private val articles: List<HelpArticle> = kb.all()
    private val tokens: List<Map<String, List<String>>> = articles.map { a -> fieldsOf(a).mapValues { HelpText.terms(it.value) } }
    private val phrases: List<List<Set<String>>> = articles.map { a ->
        listOf(a.title["en"].orEmpty(), *a.relatedQuestions.toTypedArray()).filter { it.isNotEmpty() }.map { HelpText.terms(it).toSet() }
    }
    private val errorIndex: Map<String, List<String>> = LinkedHashMap<String, MutableList<String>>().also { map ->
        articles.forEach { a -> a.errorCodes.forEach { map.getOrPut(it) { mutableListOf() }.add(a.id) } }
    }
    private val position: Map<String, Int> = articles.withIndex().associate { it.value.id to it.index }
    private val idf: Map<String, Double>

    init {
        val documentFrequency = HashMap<String, Int>()
        for (fields in tokens) {
            val seen = HashSet<String>()
            fields.values.forEach { seen.addAll(it) }
            for (term in seen) documentFrequency[term] = (documentFrequency[term] ?: 0) + 1
        }
        val count = maxOf(1, articles.size)
        idf = documentFrequency.mapValues { (_, n) -> ln(1 + (count - n + 0.5) / (n + 0.5)) }
    }

    private fun scores(termList: List<String>): Map<Int, Double> {
        val out = LinkedHashMap<Int, Double>()
        for ((index, fields) in tokens.withIndex()) {
            var total = 0.0
            for (term in termList) {
                val termIdf = idf[term] ?: 0.0
                if (termIdf == 0.0) continue
                for ((position, name) in FIELDS.withIndex()) {
                    val list = fields[name] ?: continue
                    if (list.isEmpty()) continue
                    val weight = WEIGHTS[position]
                    val norm = 1 + 0.15 * ln(1.0 + list.size)
                    if (term in list) {
                        total += termIdf * weight * (1 + ln(list.count { it == term }.toDouble())) / norm
                    } else if (!HelpText.ascii(term) && term.length >= 5) {
                        val prefix = term.substring(0, maxOf(3, term.length - 2))
                        if (list.any { it.startsWith(prefix) }) total += termIdf * weight * 0.8 / norm
                    }
                }
            }
            if (total != 0.0) out[index] = total
        }
        return out
    }

    /** Ranked hits for a natural-language query. Never throws on odd input. */
    fun search(query: String, lang: String = "en", context: HelpContext? = null, filters: HelpFilters? = null, limit: Int = 5): List<HelpHit> {
        val (primary, secondary) = analyse(query)
        val ctx = context ?: HelpContext()
        val flt = filters ?: HelpFilters()
        val codes = errorCodesIn(query)
        val base = LinkedHashMap<Int, Double>()
        if (primary.isNotEmpty()) scores(primary).forEach { (i, s) -> base[i] = (base[i] ?: 0.0) + s }
        if (secondary.isNotEmpty() && primary.isNotEmpty()) scores(secondary).forEach { (i, s) -> base[i] = (base[i] ?: 0.0) + SECONDARY_WEIGHT * s }
        val reasons = HashMap<Int, MutableList<String>>()
        for ((index, score) in base.toList()) {
            reasons[index] = mutableListOf("text")
            val queryTerms = primary.toSet()
            if (queryTerms.size >= 2) {
                val best = phrases[index].maxOfOrNull { (queryTerms intersect it).size.toDouble() / queryTerms.size } ?: 0.0
                if (best >= 0.6) {
                    base[index] = score + COVERAGE_BONUS * best * maxOf(1.0, score / 4)
                    reasons.getValue(index).add("question")
                }
            }
        }
        for (code in codes) for (articleId in errorIndex[code].orEmpty()) {
            val index = position[articleId] ?: continue
            base[index] = (base[index] ?: 0.0) + ERROR_CODE_PRIORITY
            reasons.getOrPut(index) { mutableListOf() }.add("error_code")
        }
        val hits = mutableListOf<Triple<Double, HelpArticle, List<String>>>()
        for ((index, score) in base) {
            val article = articles[index]
            if (!allowed(article, flt)) continue
            var multiplier = 1.0
            val why = reasons.getValue(index)
            if (!ctx.featureId.isNullOrEmpty() && ctx.featureId == article.featureId) { multiplier *= CONTEXT_FEATURE_BOOST; why.add("context") }
            if (ctx.category != null && ctx.category == article.category) multiplier *= 1.1
            if ((ctx.platform == "windows" || ctx.platform == "android") && article.platform != "both") {
                multiplier *= if (article.platform == ctx.platform) CONTEXT_PLATFORM_BOOST else CONTEXT_PLATFORM_PENALTY
            }
            hits.add(Triple(score * multiplier, article, why))
        }
        hits.sortWith(compareBy({ -it.first }, { it.second.id }))
        return hits.take(maxOf(0, limit)).map { (score, article, why) -> hit(article, score, why, lang) }
    }

    /** Articles that list this error code (exact; "http 403" and "403" both work). */
    fun lookupErrorCode(code: String, lang: String = "en", filters: HelpFilters? = null): List<HelpHit> {
        val upper = code.uppercase()
        val candidates = errorCodesIn(upper).ifEmpty { listOf(upper.replace(" ", "_")) }
        val found = candidates.flatMap { errorIndex[it].orEmpty() }.distinct()
        return found.mapNotNull { kb[it] }.filter { allowed(it, filters ?: HelpFilters()) }.map { hit(it, ERROR_CODE_PRIORITY, listOf("error_code"), lang) }
    }

    /** The article's own related list first, then the same feature, then the same category. */
    fun related(articleId: String, lang: String = "en", limit: Int = 5, filters: HelpFilters? = null): List<HelpHit> {
        val article = kb[articleId] ?: return emptyList()
        val order = LinkedHashSet<String>(article.related)
        articles.filter { it.id != article.id && it.featureId == article.featureId }.forEach { order.add(it.id) }
        articles.filter { it.id != article.id && it.category == article.category }.forEach { order.add(it.id) }
        return order.mapNotNull { kb[it] }.filter { allowed(it, filters ?: HelpFilters()) }.take(limit).map { hit(it, 0.0, listOf("related"), lang) }
    }

    /** The articles about what the reader is looking at (feature ids), beginners first. */
    fun forFeatures(featureIds: Set<String>, lang: String = "en", limit: Int = 5, filters: HelpFilters? = null): List<HelpHit> {
        val rank = mapOf("beginner" to 0, "standard" to 1, "advanced" to 2)
        return articles.filter { it.featureId in featureIds && allowed(it, filters ?: HelpFilters()) }
            .sortedWith(compareBy({ rank[it.difficulty] ?: 3 }, { it.id }))
            .take(limit).map { hit(it, 0.0, listOf("context"), lang) }
    }

    private fun allowed(article: HelpArticle, f: HelpFilters): Boolean {
        if (f.category != null && article.category != f.category) return false
        if (f.difficulty != null && article.difficulty != f.difficulty) return false
        if (f.experimental == false && article.experimental) return false
        if (f.experimental == true && !article.experimental) return false
        return article.appliesTo(f.appVersion, f.platform)
    }

    private fun hit(article: HelpArticle, score: Double, why: List<String>, lang: String): HelpHit {
        val view = article.render(lang)
        return HelpHit(article.id, view.part.title, article.category, score, view.part.summary, article.experimental, why.toList(),
            view.languageShown, view.tamilFallback, article.tamilReviewed && article.hasTamil)
    }

    companion object {
        const val SECONDARY_WEIGHT = 0.35
        const val COVERAGE_BONUS = 6.0
        const val CONTEXT_FEATURE_BOOST = 1.35
        const val CONTEXT_PLATFORM_BOOST = 1.1
        const val CONTEXT_PLATFORM_PENALTY = 0.8
        const val ERROR_CODE_PRIORITY = 1000.0

        val FIELDS = listOf("title", "keywords", "questions", "summary", "body", "tags", "title_ta", "text_ta", "keywords_ta", "errors")
        val WEIGHTS = listOf(8.0, 6.0, 6.0, 3.0, 1.0, 2.0, 8.0, 1.5, 6.0, 10.0)

        private val STOPWORDS: Set<String> = ("""a an the my your our their his her its i me we you he she it they this that these those is are was
were be been am do does did have has had to of in on at for from with by as and or but if then so than too very just also
can could would should will shall may might must not no cannot cant cant dont doesnt isnt wont wasnt didnt how what why
when where which who whom there here please help get got want need like about into out up down some any all more most""").split(Regex("\\s+")).filter { it.isNotEmpty() }.toSet()

        private val SYNONYM_GROUPS = listOf(
            listOf("ai", "model", "brain", "engine", "ollama", "llm"), listOf("phone", "android", "mobile"),
            listOf("computer", "pc", "laptop", "machine"), listOf("connect", "connection", "pair", "link", "reach", "disconnect"),
            listOf("hear", "listen", "microphone", "mic", "voice", "audio"), listOf("see", "view", "display", "screen", "remote"),
            listOf("floating", "orb", "overlay", "bubble"), listOf("disappear", "vanish", "missing", "gone", "hidden", "lost"),
            listOf("download", "pull", "install", "fetch"), listOf("stuck", "frozen", "freeze", "hang", "stall", "interrupt", "resume", "stopped"),
            listOf("slow", "lag", "laggy", "sluggish", "delay"), listOf("error", "fail", "failure", "broken", "problem", "issue", "wrong", "crash", "unavailable"),
            listOf("update", "upgrade"), listOf("private", "privacy", "secure", "security", "safe"), listOf("delete", "remove", "uninstall"),
            listOf("free", "cost", "price", "paid", "pay"), listOf("storage", "disk", "space", "drive"), listOf("memory", "ram", "vram"),
            listOf("battery", "background", "power"), listOf("migrate", "move", "transfer", "rename", "rebrand"), listOf("jarvis", "iris"),
        )
        private val PHRASE_SYNONYMS = listOf(
            "not working" to listOf("error", "problem", "fail", "broken"), "doesnt work" to listOf("error", "problem", "fail", "broken"),
            "hear me" to listOf("microphone", "mic", "voice", "listen"), "cant hear" to listOf("microphone", "mic", "voice", "listen"),
            "wont start" to listOf("startup", "launch", "open", "crash"), "how much" to listOf("cost", "free", "price"),
            "very slow" to listOf("lag", "memory", "performance"), "blank screen" to listOf("blank", "black", "dark", "privacy"),
            "black screen" to listOf("blank", "black", "dark", "privacy"), "hey iris" to listOf("wake", "phrase", "hey", "jarvis"),
            "what happened" to listOf("rename", "rebrand", "jarvis", "iris"),
        )
        private val GROUP_OF: Map<String, Set<String>> = HashMap<String, MutableSet<String>>().also { map ->
            for (group in SYNONYM_GROUPS) for (word in group) map.getOrPut(HelpText.stem(word)) { mutableSetOf() }.addAll(group.map(HelpText::stem))
        }
        private val CODE_TOKEN_RE = Regex("""\b(?:HTTP[ _-]?)?([45]\d\d)\b|\b(E[A-Z]{3,14}|WinError[ _]?\d+)\b|\b([A-Z][A-Z0-9_]{3,39})\b""")

        /** (primary terms, secondary terms): stop words removed, synonyms as lower-weight secondary terms. */
        fun analyse(query: String): Pair<List<String>, List<String>> {
            val words = HelpText.tokenize(query.take(HelpText.MAX_QUERY_CHARS))
            val flat = words.joinToString(" ")
            val primary = LinkedHashSet<String>()
            for (word in words) {
                if (word in STOPWORDS) continue
                primary.add(HelpText.stem(word))
            }
            val primaryList = primary.toList().take(HelpText.MAX_QUERY_TOKENS)
            val secondary = mutableListOf<String>()
            for ((phrase, extra) in PHRASE_SYNONYMS) if (flat.contains(phrase)) secondary.addAll(extra.map(HelpText::stem))
            for (term in primaryList) secondary.addAll((GROUP_OF[term] ?: emptySet()).sorted())
            val seen = primaryList.toMutableSet()
            val ordered = mutableListOf<String>()
            for (term in secondary) if (seen.add(term)) ordered.add(term)
            return primaryList to ordered.take(HelpText.MAX_QUERY_TOKENS * 2)
        }

        fun errorCodesIn(query: String): List<String> =
            CODE_TOKEN_RE.findAll(query.take(HelpText.MAX_QUERY_CHARS)).mapNotNull { m ->
                val status = m.groupValues[1]
                val errno = m.groupValues[2]
                val other = m.groupValues[3]
                val code = if (status.isNotEmpty()) "HTTP_$status" else errno.ifEmpty { other }
                code.takeIf { it.isNotEmpty() }?.replace(" ", "_")?.replace("-", "_")?.uppercase()
            }.toList()

        private fun fieldsOf(a: HelpArticle): Map<String, String> {
            val en = a.content.getValue("en")
            val ta = a.content["ta"] ?: HelpBlock("", "", emptyList())
            return linkedMapOf(
                "title" to a.title["en"].orEmpty(),
                "keywords" to a.keywords.joinToString(" "),
                "questions" to a.relatedQuestions.joinToString(" "),
                "summary" to en.summary,
                "body" to (listOf(en.body) + en.steps + a.troubleshooting.map { it["en"].orEmpty() }).joinToString(" "),
                "tags" to listOf(a.featureId.replace("_", " ").replace("-", " "), a.category.replace("-", " "), a.platform).joinToString(" "),
                "title_ta" to a.title["ta"].orEmpty(),
                "text_ta" to (listOf(ta.summary, ta.body) + ta.steps + a.troubleshooting.map { it["ta"].orEmpty() }).joinToString(" "),
                "keywords_ta" to a.keywordsTa.joinToString(" "),
                "errors" to a.errorCodes.joinToString(" ") { it.replace("_", " ") + " " + it },
            )
        }
    }
}
