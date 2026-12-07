package com.jarvis.local.help

import com.jarvis.local.Branding
import java.text.Normalizer
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * The offline Help knowledge base on the phone: the same JSON files of `help/kb` the PC's Help Center uses (bundled into
 * the APK by the `syncHelpKb` Gradle task, never copied into the source tree), loaded and validated here the way
 * `jarvis_core/help_kb.py` does it. Article text is untrusted DATA: control and bidirectional-override characters are
 * stripped, text with a URL is refused, sizes are capped, unknown keys are rejected, and the only thing an article can
 * point at is a registered navigation action ([HelpRegistry]). Nothing here parses prose for commands or links.
 */
object HelpBrand {
    /** `{product}` and `{assistant}` are both the assistant name (help_brand.py), `{legacy}` the former name. */
    val placeholders = mapOf("product" to Branding.ASSISTANT, "assistant" to Branding.ASSISTANT, "legacy" to Branding.LEGACY_NAME)
    fun fill(text: String): String = PLACEHOLDER.replace(text) { placeholders[it.groupValues[1]] ?: it.value }
    internal val PLACEHOLDER = Regex("""\{([a-z_]+)\}""")
}

internal object HelpLimits {
    const val SCHEMA_VERSION = 1
    const val MAX_FILE_BYTES = 512 * 1024
    const val MAX_ARTICLES = 400
    const val MAX_TITLE = 120
    const val MAX_SUMMARY = 300
    const val MAX_BODY = 4000
    const val MAX_STEP = 400
    const val MAX_STEPS = 12
    const val MAX_LIST = 24
    const val MAX_KEYWORD = 60
    const val MAX_NAV = 6
    val CATEGORIES = listOf("getting-started", "ai-models", "connecting", "remote-desktop", "voice", "companion",
        "productivity", "privacy-security", "install-update", "troubleshooting")
    val DIFFICULTIES = listOf("beginner", "standard", "advanced")
    val PLATFORMS = listOf("windows", "android", "both")
    val LANGUAGES = listOf("en", "ta")
    val ARTICLE_KEYS = setOf("id", "title", "category", "platform", "app_versions", "feature_id", "difficulty", "content",
        "keywords", "related_questions", "related", "troubleshooting", "flow_id", "nav_actions", "experimental",
        "last_verified_commit", "tamil_reviewed", "error_codes", "keywords_ta")
    val REQUIRED_KEYS = setOf("id", "title", "category", "platform", "app_versions", "feature_id", "difficulty", "content",
        "keywords", "experimental", "last_verified_commit")
    val ID_RE = Regex("""^[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*$""")
    val VERSION_RE = Regex("""^\d+\.\d+\.\d+$""")
    val COMMIT_RE = Regex("""^[0-9a-f]{7,40}$""")
    val CODE_RE = Regex("""^[A-Z0-9_]{2,40}$""")
    val URL_RE = Regex("""(?:\b[a-z][a-z0-9+.-]{1,15}://|\bwww\.[a-z0-9-]+\.|\b(?:javascript|data|vbscript|file|mailto|tel):\S|\b[a-z0-9-]+\.(?:com|org|net|io|co|dev|app|ai)\b)""",
        RegexOption.IGNORE_CASE)
    val CONTROL_RE = Regex("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
}

/** One language of an article. */
data class HelpBlock(val summary: String, val body: String, val steps: List<String>)

/** A navigation entry that passed [HelpRegistry.validate]. [label] is plain text per language. */
data class HelpNavEntry(val action: String, val params: Map<String, String>, val label: Map<String, String>)

data class HelpArticle(
    val id: String,
    val title: Map<String, String>,
    val category: String,
    val platform: String,
    val minVersion: String,
    val maxVersion: String?,
    val featureId: String,
    val difficulty: String,
    val content: Map<String, HelpBlock>,
    val keywords: List<String>,
    val keywordsTa: List<String>,
    val relatedQuestions: List<String>,
    val related: List<String>,
    val troubleshooting: List<Map<String, String>>,
    val flowId: String?,
    /** Android navigation entries only: actions of other platforms are not shown on the phone. */
    val navActions: List<HelpNavEntry>,
    val experimental: Boolean,
    val tamilReviewed: Boolean,
    val errorCodes: List<String>,
) {
    val hasTamil: Boolean get() = !content["ta"]?.body.isNullOrEmpty() && !title["ta"].isNullOrEmpty()

    fun appliesTo(appVersion: String? = null, platform: String? = null): Boolean {
        if ((platform == "windows" || platform == "android") && this.platform != "both" && this.platform != platform) return false
        if (!appVersion.isNullOrEmpty()) {
            val value = versionTuple(appVersion) ?: return true
            if (compare(value, versionTuple(minVersion) ?: return true) < 0) return false
            val max = maxVersion?.let { versionTuple(it) }
            if (max != null && compare(value, max) > 0) return false
        }
        return true
    }

    /** What the reader sees in [lang] ("en", "ta" or "mixed"): Tamil falls back to English when there is none. */
    fun render(lang: String = "en"): HelpView {
        val wanted = if (lang == "en" || lang == "ta" || lang == "mixed") lang else "en"
        val fallback = (wanted == "ta" || wanted == "mixed") && !hasTamil
        val shown = if (wanted == "en" || fallback) "en" else if (wanted == "ta") "ta" else "en+ta"
        fun part(code: String): HelpPart {
            val block = content[code] ?: HelpBlock("", "", emptyList())
            return HelpPart(title[code].orEmpty(), block.summary, block.body, block.steps,
                troubleshooting.mapNotNull { it[code]?.takeIf { text -> text.isNotEmpty() } })
        }
        val main = if (shown == "en") part("en") else part("ta")
        val notice = when {
            fallback -> HelpNotice.TAMIL_UNAVAILABLE
            wanted != "en" && hasTamil && !tamilReviewed -> HelpNotice.TAMIL_NOT_REVIEWED
            else -> null
        }
        return HelpView(id, category, platform, featureId, difficulty, experimental, wanted, shown, fallback, tamilReviewed,
            main, if (shown == "en+ta") part("en") else null, notice, navActions, related, errorCodes, flowId)
    }

    private fun compare(a: List<Int>, b: List<Int>): Int {
        for (i in 0 until maxOf(a.size, b.size)) {
            val d = a.getOrElse(i) { 0 }.compareTo(b.getOrElse(i) { 0 })
            if (d != 0) return d
        }
        return 0
    }
}

enum class HelpNotice { TAMIL_NOT_REVIEWED, TAMIL_UNAVAILABLE }

data class HelpPart(val title: String, val summary: String, val body: String, val steps: List<String>, val troubleshooting: List<String>)

data class HelpView(
    val id: String, val category: String, val platform: String, val featureId: String, val difficulty: String,
    val experimental: Boolean, val languageRequested: String, val languageShown: String, val tamilFallback: Boolean,
    val tamilReviewed: Boolean, val part: HelpPart, val english: HelpPart?, val notice: HelpNotice?,
    val navActions: List<HelpNavEntry>, val related: List<String>, val errorCodes: List<String>, val flowId: String?,
)

internal fun versionTuple(text: String): List<Int>? =
    if (HelpLimits.VERSION_RE.matches(text)) text.split(".").map { it.toInt() } else null

class HelpKnowledgeBase(
    val version: String, val articles: LinkedHashMap<String, HelpArticle>, val problems: List<String>,
    /** Navigation entries dropped from otherwise good articles (an invalid action leaves the text). */
    val droppedActions: List<String> = emptyList(),
) {
    operator fun get(id: String): HelpArticle? = articles[id]
    val size: Int get() = articles.size
    fun all(): List<HelpArticle> = articles.values.toList()
    fun forPhone(): List<HelpArticle> = articles.values.filter { it.appliesTo(platform = "android") }
    fun byCategory(category: String): List<HelpArticle> = articles.values.filter { it.category == category }
}

object HelpKb {
    /** NFC, control and bidirectional-override characters removed, placeholders filled, trimmed. */
    fun cleanText(value: String): String =
        HelpBrand.fill(HelpLimits.CONTROL_RE.replace(Normalizer.normalize(value, Normalizer.Form.NFC), "")).trim()

    /**
     * Builds the knowledge base from the parsed files (each `{"schema_version": 1, "articles": [...]}`).
     * An article with a problem is left out and named in [HelpKnowledgeBase.problems] (the source KB has none: a test
     * checks it); an invalid or unknown navigation entry is dropped from an otherwise good article.
     */
    fun build(files: List<String>, manifest: String? = null): HelpKnowledgeBase {
        val problems = mutableListOf<String>()
        val dropped = mutableListOf<String>()
        val articles = LinkedHashMap<String, HelpArticle>()
        files.forEachIndexed { index, text ->
            val data = try { JSONObject(text) } catch (e: JSONException) { problems += "file $index: not valid JSON"; return@forEachIndexed }
            val list = data.optJSONArray("articles")
            if (data.optInt("schema_version", -1) != HelpLimits.SCHEMA_VERSION || list == null) {
                problems += "file $index: needs schema_version ${HelpLimits.SCHEMA_VERSION} and an articles list"
                return@forEachIndexed
            }
            for (i in 0 until list.length()) {
                val raw = list.optJSONObject(i)
                val found = mutableListOf<String>()
                val article = if (raw == null) { found += "article must be an object"; null } else validate(raw, found, dropped)
                problems += found
                if (article == null) continue
                if (articles.containsKey(article.id)) { problems += "${article.id}: duplicate id"; continue }
                articles[article.id] = article
            }
        }
        if (articles.size > HelpLimits.MAX_ARTICLES) problems += "too many articles (${articles.size})"
        val missing = articles.values.flatMap { a -> a.related.filter { it !in articles }.map { "${a.id}: related article '$it' does not exist" } }
        problems += missing
        val version = try { manifest?.let { JSONObject(it).optString("kb_version", "0") } ?: "0" } catch (e: JSONException) { "0" }
        return HelpKnowledgeBase(version, articles, problems, dropped)
    }

    private fun text(value: Any?, limit: Int, where: String, problems: MutableList<String>, allowEmpty: Boolean = false): String {
        if (value !is String) { problems += "$where: must be text"; return "" }
        val cleaned = cleanText(value)
        if (cleaned.isEmpty() && !allowEmpty) problems += "$where: empty"
        if (cleaned.length > limit) problems += "$where: too long (${cleaned.length} > $limit)"
        if (HelpLimits.URL_RE.containsMatchIn(cleaned)) problems += "$where: URLs are not allowed in help text"
        for (m in HelpBrand.PLACEHOLDER.findAll(value)) {
            if (m.groupValues[1] !in HelpBrand.placeholders) problems += "$where: unknown placeholder {${m.groupValues[1]}}"
        }
        return cleaned
    }

    private fun strings(array: JSONArray?, where: String, problems: MutableList<String>, limit: Int = HelpLimits.MAX_KEYWORD): List<String> {
        if (array == null) return emptyList()
        if (array.length() > HelpLimits.MAX_LIST) { problems += "$where: at most ${HelpLimits.MAX_LIST} items"; return emptyList() }
        return (0 until array.length()).map { text(array.opt(it), limit, "$where[$it]", problems) }
    }

    private fun block(raw: Any?, where: String, problems: MutableList<String>): HelpBlock {
        if (raw !is JSONObject) { problems += "$where: must be an object"; return HelpBlock("", "", emptyList()) }
        val extra = raw.keys().asSequence().toSet() - setOf("summary", "body", "steps")
        if (extra.isNotEmpty()) problems += "$where: unknown keys ${extra.sorted()}"
        val summary = text(raw.opt("summary") ?: "", HelpLimits.MAX_SUMMARY, "$where.summary", problems)
        val body = text(raw.opt("body") ?: "", HelpLimits.MAX_BODY, "$where.body", problems)
        val steps = raw.opt("steps") ?: JSONArray()
        val list = if (steps is JSONArray && steps.length() <= HelpLimits.MAX_STEPS) {
            (0 until steps.length()).map { text(steps.opt(it), HelpLimits.MAX_STEP, "$where.steps[$it]", problems) }
        } else { problems += "$where.steps: must be a list of at most ${HelpLimits.MAX_STEPS} items"; emptyList() }
        return HelpBlock(summary, body, list)
    }

    private fun validate(raw: JSONObject, problems: MutableList<String>, dropped: MutableList<String>): HelpArticle? {
        val ident = raw.opt("id") as? String
        val name = ident ?: "<no id>"
        val start = problems.size
        val keys = raw.keys().asSequence().toSet()
        (keys - HelpLimits.ARTICLE_KEYS).takeIf { it.isNotEmpty() }?.let { problems += "$name: unknown keys ${it.sorted()}" }
        (HelpLimits.REQUIRED_KEYS - keys).takeIf { it.isNotEmpty() }?.let { problems += "$name: missing keys ${it.sorted()}" }
        if (ident == null || !HelpLimits.ID_RE.matches(ident) || ident.length > 60) problems += "$name: id must look like 'group.topic-name'"

        val titleRaw = raw.opt("title") as? JSONObject
        val title = mutableMapOf<String, String>()
        if (titleRaw == null || (titleRaw.opt("en") as? String).isNullOrBlank()) problems += "$name: missing English title"
        else {
            (titleRaw.keys().asSequence().toSet() - HelpLimits.LANGUAGES.toSet()).takeIf { it.isNotEmpty() }?.let { problems += "$name: title languages must be en or ta" }
            for (code in HelpLimits.LANGUAGES) if (titleRaw.has(code)) title[code] = text(titleRaw.opt(code), HelpLimits.MAX_TITLE, "$name.title.$code", problems)
        }
        val category = raw.opt("category") as? String
        if (category !in HelpLimits.CATEGORIES) problems += "$name: unknown category"
        val platform = raw.opt("platform") as? String
        if (platform !in HelpLimits.PLATFORMS) problems += "$name: platform must be windows, android or both"
        val difficulty = raw.opt("difficulty") as? String
        if (difficulty !in HelpLimits.DIFFICULTIES) problems += "$name: difficulty must be beginner, standard or advanced"

        var minVersion = "0.0.0"
        var maxVersion: String? = null
        val versions = raw.opt("app_versions") as? JSONObject
        if (versions == null || (versions.keys().asSequence().toSet() - setOf("min", "max")).isNotEmpty() || versions.opt("min") !is String) {
            problems += "$name: app_versions must be {min, max}"
        } else {
            minVersion = versions.getString("min")
            maxVersion = if (versions.isNull("max")) null else versions.opt("max") as? String
            val bad = !HelpLimits.VERSION_RE.matches(minVersion) || (!versions.isNull("max") && (maxVersion == null || !HelpLimits.VERSION_RE.matches(maxVersion)))
            if (bad) { problems += "$name: app_versions must be X.Y.Z"; minVersion = "0.0.0"; maxVersion = null }
        }
        val featureId = raw.opt("feature_id") as? String
        if (featureId.isNullOrEmpty()) problems += "$name: missing feature_id"
        val experimental = raw.opt("experimental") as? Boolean
        if (experimental == null) problems += "$name: experimental must be true or false"
        val commit = raw.opt("last_verified_commit") as? String
        if (commit == null || !HelpLimits.COMMIT_RE.matches(commit)) problems += "$name: last_verified_commit must be a git commit hash"

        val contentRaw = raw.opt("content") as? JSONObject
        val content = mutableMapOf<String, HelpBlock>()
        if (contentRaw == null || !contentRaw.has("en")) problems += "$name: missing English content"
        else {
            (contentRaw.keys().asSequence().toSet() - HelpLimits.LANGUAGES.toSet()).takeIf { it.isNotEmpty() }?.let { problems += "$name: content languages must be en or ta" }
            content["en"] = block(contentRaw.opt("en"), "$name.content.en", problems)
            if (contentRaw.has("ta")) {
                content["ta"] = block(contentRaw.opt("ta"), "$name.content.ta", problems)
                if ("ta" !in title) problems += "$name: Tamil content needs a Tamil title"
            }
        }
        val tamilReviewed = raw.opt("tamil_reviewed")
        if (tamilReviewed != null && tamilReviewed !is Boolean) problems += "$name: tamil_reviewed must be true or false"
        if ("ta" in content && !raw.has("tamil_reviewed")) problems += "$name: Tamil content must say tamil_reviewed"

        val keywords = strings(raw.optJSONArray("keywords"), "$name.keywords", problems)
        if (keywords.isEmpty()) problems += "$name: keywords must not be empty"
        val keywordsTa = strings(raw.optJSONArray("keywords_ta"), "$name.keywords_ta", problems)
        val questions = strings(raw.optJSONArray("related_questions"), "$name.related_questions", problems, 160)
        val relatedRaw = raw.optJSONArray("related")
        val related = (0 until (relatedRaw?.length() ?: 0)).mapNotNull { relatedRaw!!.opt(it) as? String }
        if (relatedRaw != null && (related.size != relatedRaw.length() || related.size > HelpLimits.MAX_LIST)) problems += "$name: related must be a list of article ids"
        if (ident != null && ident in related) problems += "$name: related lists the article itself"

        val trouble = mutableListOf<Map<String, String>>()
        val troubleRaw = raw.optJSONArray("troubleshooting")
        if (troubleRaw != null) {
            if (troubleRaw.length() > HelpLimits.MAX_STEPS) problems += "$name: troubleshooting must be a short list"
            else for (i in 0 until troubleRaw.length()) {
                val item = troubleRaw.optJSONObject(i)
                if (item == null || !item.has("en") || (item.keys().asSequence().toSet() - HelpLimits.LANGUAGES.toSet()).isNotEmpty()) {
                    problems += "$name.troubleshooting[$i]: needs English text (en, optional ta)"; continue
                }
                trouble += HelpLimits.LANGUAGES.filter { item.has(it) }.associateWith { text(item.opt(it), HelpLimits.MAX_STEP, "$name.troubleshooting[$i].$it", problems) }
            }
        }
        val flowId = if (raw.has("flow_id")) raw.opt("flow_id") as? String ?: run { problems += "$name: flow_id must be text"; null } else null

        val nav = mutableListOf<HelpNavEntry>()
        val navRaw = raw.optJSONArray("nav_actions")
        if (navRaw != null) {
            if (navRaw.length() > HelpLimits.MAX_NAV) problems += "$name: nav_actions must be at most ${HelpLimits.MAX_NAV} entries"
            else for (i in 0 until navRaw.length()) {
                val entry = HelpRegistry.parse(navRaw.opt(i))
                when {
                    entry is HelpRegistry.Parsed.OtherPlatform -> Unit            // a PC action in an article for both: not shown here
                    entry is HelpRegistry.Parsed.Invalid -> dropped += "$name.nav_actions[$i]: ${entry.reason}"  // dropped, text kept
                    entry is HelpRegistry.Parsed.Ok -> nav += entry.entry
                }
            }
        }
        val codesRaw = raw.optJSONArray("error_codes")
        val codes = (0 until (codesRaw?.length() ?: 0)).mapNotNull { codesRaw!!.opt(it) as? String }
        if (codesRaw != null && (codes.size != codesRaw.length() || !codes.all { HelpLimits.CODE_RE.matches(it) })) problems += "$name: error_codes must be upper-case tokens"

        if (problems.size > start) return null
        return HelpArticle(ident!!, title, category!!, platform!!, minVersion, maxVersion, featureId!!, difficulty!!, content,
            keywords, keywordsTa, questions, related, trouble, flowId, nav, experimental!!, tamilReviewed as? Boolean ?: false, codes)
    }
}
