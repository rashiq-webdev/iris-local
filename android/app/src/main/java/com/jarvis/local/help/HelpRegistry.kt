package com.jarvis.local.help

import com.jarvis.local.companion.FeatureRegistry
import com.jarvis.local.companion.FeatureTarget
import org.json.JSONObject

/**
 * The navigation registry of the phone's Help: the only way an article or a troubleshooting flow points at a screen.
 * Mirrors `jarvis_core/help_registry.py` (HelpRegistryDriftTest compares the tables). An action is
 * `{"action": <registered id>, "params": {<name>: <one of a fixed set of strings>}}` plus an optional short label.
 * There are no URLs, commands or free-form parameters; extra keys, non-string values and unknown ids are rejected.
 * Only `android.*` actions are shown on the phone. `desktop.*` actions of articles written for both platforms are
 * recognised and ignored (they describe the PC app). [resolve] gives the existing [FeatureTarget] the app's own
 * [com.jarvis.local.companion.FeatureIntents] / shell then opens; local actions and deep links are never navigation.
 */
object HelpRegistry {
    val TABS = listOf("home", "ai", "devices", "activity", "settings")
    val SCREENS = listOf("ai_hub", "this_phone", "lock_control")
    val CLASSIC = listOf("live", "screen", "pc", "home")
    val ANDROID_ACTIONS = listOf("android.open_tab", "android.open_screen", "android.open_classic", "android.open_feature")
    private val DESKTOP_ACTIONS = setOf("desktop.open_section", "desktop.open_ai_hub", "desktop.open_settings", "desktop.open_devices")
    private val ENTRY_KEYS = setOf("action", "params", "label")
    private const val MAX_LABEL = 80

    /** Features that open a tab, screen or classic tab (the ones a navigation action may name). */
    val NAVIGABLE_FEATURES: List<String> get() = FeatureRegistry.ALL
        .filter { it.target is FeatureTarget.Tab || it.target is FeatureTarget.Screen || it.target is FeatureTarget.Classic }
        .map { it.id }

    sealed interface Parsed {
        data class Ok(val entry: HelpNavEntry) : Parsed
        data object OtherPlatform : Parsed
        data class Invalid(val reason: String) : Parsed
    }

    private fun allowed(action: String): Pair<String, List<String>> = when (action) {
        "android.open_tab" -> "tab" to TABS
        "android.open_screen" -> "screen" to SCREENS
        "android.open_classic" -> "tab" to CLASSIC
        else -> "feature" to NAVIGABLE_FEATURES
    }

    /** Checks one raw JSON navigation entry. Never throws. */
    fun parse(raw: Any?): Parsed {
        val entry = raw as? JSONObject ?: return Parsed.Invalid("a navigation entry must be an object")
        val extra = entry.keys().asSequence().toSet() - ENTRY_KEYS
        if (extra.isNotEmpty()) return Parsed.Invalid("unknown keys ${extra.sorted()}")
        val action = entry.opt("action") as? String ?: return Parsed.Invalid("action must be a string")
        if (action in DESKTOP_ACTIONS) return Parsed.OtherPlatform
        if (action !in ANDROID_ACTIONS) return Parsed.Invalid("unknown action")
        val (name, values) = allowed(action)
        val paramsRaw = if (entry.has("params")) entry.opt("params") as? JSONObject ?: return Parsed.Invalid("params must be an object") else JSONObject()
        val params = mutableMapOf<String, String>()
        for (key in paramsRaw.keys()) {
            if (key != name) return Parsed.Invalid("$action: unknown parameter")
            val value = paramsRaw.opt(key) as? String
            if (value == null || value !in values) return Parsed.Invalid("$action: parameter must be one of the registered values")
            params[key] = value
        }
        if (name !in params) return Parsed.Invalid("$action: missing parameter")
        val label = mutableMapOf<String, String>()
        if (entry.has("label")) {
            val labelRaw = entry.opt("label")
            val pairs = when (labelRaw) {
                is String -> listOf("en" to labelRaw)
                is JSONObject -> {
                    if ((labelRaw.keys().asSequence().toSet() - setOf("en", "ta")).isNotEmpty()) return Parsed.Invalid("label languages must be en or ta")
                    labelRaw.keys().asSequence().map { it to labelRaw.opt(it) }.toList()
                }
                else -> return Parsed.Invalid("label must be short plain text")
            }
            for ((code, value) in pairs) {
                val text = (value as? String)?.let { HelpKb.cleanText(it) }
                if (text.isNullOrEmpty() || text.length > MAX_LABEL || HelpLimits.URL_RE.containsMatchIn(text)) return Parsed.Invalid("label must be short plain text")
                label[code] = text
            }
        }
        return Parsed.Ok(HelpNavEntry(action, params, label))
    }

    /** A navigation entry of a troubleshooting flow (built in code, so it is checked the same way). */
    fun nav(action: String, vararg params: Pair<String, String>): HelpNavEntry {
        val raw = JSONObject().put("action", action).put("params", JSONObject(params.toMap()))
        return (parse(raw) as? Parsed.Ok)?.entry ?: throw IllegalArgumentException("not a registered action: $action")
    }

    /** Where the app should go for a validated entry; null when it does not name a tab, screen or classic tab. */
    fun resolve(entry: HelpNavEntry): FeatureTarget? {
        val value = entry.params.values.firstOrNull() ?: return null
        return when (entry.action) {
            "android.open_tab" -> FeatureTarget.Tab(value)
            "android.open_screen" -> FeatureTarget.Screen(value)
            "android.open_classic" -> FeatureTarget.Classic(value)
            "android.open_feature" -> FeatureRegistry.get(value)?.target?.takeIf {
                it is FeatureTarget.Tab || it is FeatureTarget.Screen || it is FeatureTarget.Classic
            }
            else -> null
        }
    }

    /** The label to show: the language asked for, else English, else a plain default from the target. */
    fun label(entry: HelpNavEntry, lang: String): String {
        entry.label[lang]?.let { return it }
        entry.label["en"]?.let { return it }
        val value = entry.params.values.firstOrNull().orEmpty().replace('_', ' ')
        return "Open $value"
    }
}
