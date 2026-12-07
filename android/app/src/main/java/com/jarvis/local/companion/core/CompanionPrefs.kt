package com.jarvis.local.companion

import com.jarvis.local.Branding
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.json.JSONArray
import org.json.JSONObject

enum class Personality { CALM, FRIENDLY, CONCISE, FORMAL }
enum class AnimationIntensity { OFF, LOW, NORMAL, HIGH }
enum class NotificationStyle { MINIMAL, BALANCED, DETAILED }
enum class NotificationFrequency { INSTANT, LIMITED, DIGEST_ONLY }
enum class GestureKind { TAP, DOUBLE_TAP, LONG_PRESS, SWIPE_UP, SWIPE_DOWN, SWIPE_LEFT, SWIPE_RIGHT }
enum class BrainSurface { FLOATING_CHAT, VOICE, PROACTIVE_SUMMARIES }

/** Orb position as fractions of the screen (0..1), per orientation key ("portrait" / "landscape"). */
data class OrbPosition(val x: Float, val y: Float)

/** Minutes after midnight; a window that ends before it starts crosses midnight. */
data class TimeWindow(val enabled: Boolean = false, val startMinute: Int = 22 * 60, val endMinute: Int = 7 * 60) {
    fun contains(minuteOfDay: Int): Boolean {
        if (!enabled || startMinute == endMinute) return false
        return if (startMinute < endMinute) minuteOfDay in startMinute until endMinute
        else minuteOfDay >= startMinute || minuteOfDay < endMinute
    }
}

data class QuietHours(val window: TimeWindow = TimeWindow(), val allowApprovals: Boolean = false,
                      val allowReminders: Boolean = false)

data class WorkingHours(val window: TimeWindow = TimeWindow(false, 9 * 60, 18 * 60),
                        val days: Set<Int> = setOf(1, 2, 3, 4, 5))  // java.time DayOfWeek values, Monday = 1

/** Every setting of the Jarvis Companion. Plain values only: never a secret, token or key. */
data class CompanionSettings(
    val enabled: Boolean = false,          // opt-in: nothing runs until the user turns it on
    val hidden: Boolean = false,
    val muted: Boolean = false,
    val assistantName: String = Branding.ASSISTANT,
    val preferredName: String = "",
    val language: String = "en",           // "en" | "ta"
    val personality: Personality = Personality.CALM,
    val accent: String = "#00E5FF",
    val size: Float = 1f,                  // 0.6..1.6 of the default
    val opacity: Float = 0.9f,             // 0.3..1
    val positions: Map<String, OrbPosition> = emptyMap(),
    val animation: AnimationIntensity = AnimationIntensity.NORMAL,
    val notificationStyle: NotificationStyle = NotificationStyle.BALANCED,
    val gestures: Map<GestureKind, String> = emptyMap(),  // gesture -> feature id (FeatureRegistry)
    val quietHours: QuietHours = QuietHours(),
    val workingHours: WorkingHours = WorkingHours(),
    val importantProjects: List<String> = emptyList(),
    val updateCategories: Set<String> = EventCategory.entries.map { it.id }.toSet(),
    val notificationFrequency: NotificationFrequency = NotificationFrequency.INSTANT,
    val briefingTimes: List<Int> = emptyList(),          // minutes after midnight
    val brains: Map<BrainSurface, String> = emptyMap(),  // surface -> brain profile id ("" = default)
    val authorizedSources: Set<String> = setOf("pc"),
)

object CompanionSettingsJson {
    const val VERSION = 1
    const val MAX_NAME = 40
    const val MAX_LIST = 30

    fun toJson(s: CompanionSettings): JSONObject = JSONObject().apply {
        put("version", VERSION)
        put("enabled", s.enabled); put("hidden", s.hidden); put("muted", s.muted)
        put("assistant_name", s.assistantName); put("preferred_name", s.preferredName)
        put("language", s.language); put("personality", s.personality.name); put("accent", s.accent)
        put("size", s.size.toDouble()); put("opacity", s.opacity.toDouble())
        put("positions", JSONObject().also { o -> s.positions.forEach { (k, v) -> o.put(k, JSONObject().put("x", v.x.toDouble()).put("y", v.y.toDouble())) } })
        put("animation", s.animation.name); put("notification_style", s.notificationStyle.name)
        put("gestures", JSONObject().also { o -> s.gestures.forEach { (k, v) -> o.put(k.name, v) } })
        put("quiet_hours", JSONObject().put("window", window(s.quietHours.window))
            .put("allow_approvals", s.quietHours.allowApprovals).put("allow_reminders", s.quietHours.allowReminders))
        put("working_hours", JSONObject().put("window", window(s.workingHours.window)).put("days", JSONArray(s.workingHours.days.sorted())))
        put("important_projects", JSONArray(s.importantProjects))
        put("update_categories", JSONArray(s.updateCategories.sorted()))
        put("notification_frequency", s.notificationFrequency.name)
        put("briefing_times", JSONArray(s.briefingTimes))
        put("brains", JSONObject().also { o -> s.brains.forEach { (k, v) -> o.put(k.name, v) } })
        put("authorized_sources", JSONArray(s.authorizedSources.sorted()))
    }

    private fun window(w: TimeWindow) = JSONObject().put("enabled", w.enabled).put("start", w.startMinute).put("end", w.endMinute)

    /** Tolerant: unknown keys are ignored (so nothing unexpected is ever kept), bad values fall back to defaults. */
    fun fromJson(json: JSONObject, base: CompanionSettings = CompanionSettings()): CompanionSettings {
        fun <T : Enum<T>> enumOf(values: Array<T>, name: String, default: T) =
            values.firstOrNull { it.name == json.optString(name).uppercase() } ?: default
        fun strings(name: String, max: Int = MAX_LIST, len: Int = 80): List<String>? = json.optJSONArray(name)?.let { a ->
            (0 until a.length()).map { a.optString(it).trim().take(len) }.filter { it.isNotEmpty() }.distinct().take(max)
        }
        fun minute(v: Int) = v.coerceIn(0, 1439)
        fun win(o: JSONObject?, default: TimeWindow) = if (o == null) default else TimeWindow(
            o.optBoolean("enabled", default.enabled), minute(o.optInt("start", default.startMinute)), minute(o.optInt("end", default.endMinute)))
        val lang = json.optString("language", base.language).lowercase()
        val accent = json.optString("accent", base.accent)
        val knownCategories = EventCategory.entries.map { it.id }.toSet()
        val positions = json.optJSONObject("positions")?.let { o ->
            o.keys().asSequence().take(4).mapNotNull { k ->
                o.optJSONObject(k)?.let { p -> k.take(20) to OrbPosition(p.optDouble("x", 1.0).toFloat().coerceIn(0f, 1f), p.optDouble("y", 0.5).toFloat().coerceIn(0f, 1f)) }
            }.toMap()
        } ?: base.positions
        val gestures = json.optJSONObject("gestures")?.let { o ->
            GestureKind.entries.mapNotNull { g -> o.optString(g.name).takeIf { it.isNotEmpty() && FeatureRegistry.isFeatureId(it) }?.let { g to it } }.toMap()
        } ?: base.gestures
        val brains = json.optJSONObject("brains")?.let { o ->
            BrainSurface.entries.mapNotNull { b -> o.optString(b.name).takeIf { it.isNotEmpty() }?.let { b to it.take(60) } }.toMap()
        } ?: base.brains
        val quiet = json.optJSONObject("quiet_hours")
        val work = json.optJSONObject("working_hours")
        return CompanionSettings(
            enabled = json.optBoolean("enabled", base.enabled), hidden = json.optBoolean("hidden", base.hidden),
            muted = json.optBoolean("muted", base.muted),
            assistantName = json.optString("assistant_name", base.assistantName).trim().take(MAX_NAME).ifEmpty { Branding.ASSISTANT },
            preferredName = json.optString("preferred_name", base.preferredName).trim().take(MAX_NAME),
            language = if (lang == "en" || lang == "ta") lang else "en",
            personality = enumOf(Personality.entries.toTypedArray(), "personality", base.personality),
            accent = if (Regex("^#[0-9A-Fa-f]{6}$").matches(accent)) accent.uppercase() else base.accent,
            size = json.optDouble("size", base.size.toDouble()).toFloat().coerceIn(0.6f, 1.6f),
            opacity = json.optDouble("opacity", base.opacity.toDouble()).toFloat().coerceIn(0.3f, 1f),
            positions = positions,
            animation = enumOf(AnimationIntensity.entries.toTypedArray(), "animation", base.animation),
            notificationStyle = enumOf(NotificationStyle.entries.toTypedArray(), "notification_style", base.notificationStyle),
            gestures = gestures,
            quietHours = if (quiet == null) base.quietHours else QuietHours(win(quiet.optJSONObject("window"), base.quietHours.window),
                quiet.optBoolean("allow_approvals", false), quiet.optBoolean("allow_reminders", false)),
            workingHours = if (work == null) base.workingHours else WorkingHours(win(work.optJSONObject("window"), base.workingHours.window),
                work.optJSONArray("days")?.let { a -> (0 until a.length()).map { a.optInt(it) }.filter { it in 1..7 }.toSet() } ?: base.workingHours.days),
            importantProjects = strings("important_projects") ?: base.importantProjects,
            updateCategories = strings("update_categories")?.filter { it in knownCategories }?.toSet() ?: base.updateCategories,
            notificationFrequency = enumOf(NotificationFrequency.entries.toTypedArray(), "notification_frequency", base.notificationFrequency),
            briefingTimes = json.optJSONArray("briefing_times")?.let { a -> (0 until a.length()).map { minute(a.optInt(it)) }.distinct().sorted().take(6) } ?: base.briefingTimes,
            brains = brains,
            authorizedSources = strings("authorized_sources", 8, 20)?.map { it.lowercase() }?.toSet()?.ifEmpty { null } ?: base.authorizedSources,
        )
    }
}

/** The Companion's settings, persisted as one JSON value; observable through [settings]. */
class CompanionPrefs(private val store: KeyValueStore) {
    companion object { const val KEY = "companion.settings" }

    private val flow = MutableStateFlow(load())
    val settings: StateFlow<CompanionSettings> get() = flow

    val current: CompanionSettings get() = flow.value

    private fun load(): CompanionSettings = try {
        store.get(KEY)?.let { CompanionSettingsJson.fromJson(JSONObject(it)) } ?: CompanionSettings()
    } catch (_: Exception) { CompanionSettings() }

    @Synchronized fun update(change: (CompanionSettings) -> CompanionSettings): CompanionSettings {
        // run the change through the same validation as an import: out-of-range values are clamped
        val next = CompanionSettingsJson.fromJson(CompanionSettingsJson.toJson(change(flow.value)))
        store.put(KEY, CompanionSettingsJson.toJson(next).toString())
        flow.value = next
        return next
    }

    /** The settings as a JSON document the user can save (no secrets are ever in it). */
    fun export(): String = CompanionSettingsJson.toJson(current).toString(2)

    /** Replace the settings from an exported document. False (nothing changed) when it isn't one. */
    @Synchronized fun import(text: String): Boolean {
        val json = try { JSONObject(text) } catch (_: Exception) { return false }
        if (json.optInt("version", 0) !in 1..CompanionSettingsJson.VERSION) return false
        val next = CompanionSettingsJson.fromJson(json)
        store.put(KEY, CompanionSettingsJson.toJson(next).toString())
        flow.value = next
        return true
    }

    /** Back to the defaults (the Companion switches off, as on a fresh install). */
    @Synchronized fun reset() { store.put(KEY, CompanionSettingsJson.toJson(CompanionSettings()).toString()); flow.value = CompanionSettings() }

    /** Forget everything: the stored value is removed, not just reset. */
    @Synchronized fun deleteAll() { store.put(KEY, null); flow.value = CompanionSettings() }
}
