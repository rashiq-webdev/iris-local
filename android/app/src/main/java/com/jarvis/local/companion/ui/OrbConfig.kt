package com.jarvis.local.companion.ui

import com.jarvis.local.Branding
import java.io.File
import org.json.JSONArray
import org.json.JSONObject

enum class OrbAccent(val label: String, val argb: Long) {
    CYAN("Cyan", 0xFF22D3EE)   /* the brand accent, as in the icon */, GREEN("Green", 0xFF52E87C), AMBER("Amber", 0xFFF5B942), VIOLET("Violet", 0xFFA78BFA)
}

enum class OrbSurface(val label: String) { NAVY("Navy"), AMOLED("Black (AMOLED)") }

/** How an unread update is announced by the orb. Never a sound from the orb itself. */
enum class UpdateStyle(val label: String) { BADGE("Badge only"), BADGE_PEEK("Badge and a short peek"), OFF("Nothing") }

/**
 * Everything the user customizes, plus the opt-in switch and where the orb rests. Persisted as one JSON file the
 * service process reads fresh (SharedPreferences does not cross the app and :listener processes).
 * Fail-closed: a missing, unreadable or corrupt file means "disabled, defaults".
 */
data class OrbConfig(
    val enabled: Boolean = false,
    /** The user hid / paused the orb: it stays enabled but is not shown until resumed. */
    val paused: Boolean = false,
    val name: String = Branding.ASSISTANT,
    val accent: OrbAccent = OrbAccent.CYAN,
    val surface: OrbSurface = OrbSurface.NAVY,
    val sizeDp: Int = 56,
    val opacityPercent: Int = 90,
    val intensity: AnimationIntensity = AnimationIntensity.MEDIUM,
    val reducedMotion: Boolean = false,
    val updateStyle: UpdateStyle = UpdateStyle.BADGE,
    val gestures: GestureAssignments = GestureAssignments.DEFAULT,
    /** Shortcut ids the user pinned to the grid, in order. Empty = the host's defaults. */
    val pinned: List<String> = emptyList(),
    val portrait: OrbPlacement = OrbPlacement(Edge.RIGHT, 0.6f),
    val landscape: OrbPlacement = OrbPlacement(Edge.RIGHT, 0.5f),
) {
    fun placement(o: Orientation) = if (o == Orientation.LANDSCAPE) landscape else portrait

    fun withPlacement(o: Orientation, p: OrbPlacement): OrbConfig =
        if (o == Orientation.LANDSCAPE) copy(landscape = p.sane()) else copy(portrait = p.sane())

    /** Clamp every free-form value into its allowed range. */
    fun sane(): OrbConfig = copy(
        name = name.filter { !it.isISOControl() }.trim().take(20).ifEmpty { Branding.ASSISTANT },
        sizeDp = sizeDp.coerceIn(SIZE_MIN, SIZE_MAX),
        opacityPercent = opacityPercent.coerceIn(OPACITY_MIN, 100),
        pinned = pinned.filter { it.matches(ID) }.distinct().take(12),
        portrait = portrait.sane(), landscape = landscape.sane(),
    )

    fun toJson(): String = JSONObject().apply {
        put("v", 1); put("enabled", enabled); put("paused", paused); put("name", name)
        put("accent", accent.name); put("surface", surface.name); put("sizeDp", sizeDp)
        put("opacity", opacityPercent); put("intensity", intensity.name); put("reducedMotion", reducedMotion)
        put("updateStyle", updateStyle.name)
        put("gestures", JSONObject(gestures.toStrings()))
        put("pinned", JSONArray(pinned))
        put("portrait", placementJson(portrait)); put("landscape", placementJson(landscape))
    }.toString()

    companion object {
        const val SIZE_MIN = 40
        const val SIZE_MAX = 80
        const val OPACITY_MIN = 30
        private val ID = Regex("[a-z0-9_.-]{1,40}")
        val DISABLED = OrbConfig()

        /**
         * The saved Companion name from before the rename still says "Jarvis" (the default of that time, stored in the
         * file). A saved name that is empty or equals the legacy default (any case, trimmed) becomes the current
         * assistant name; a name the user typed themselves is kept as it is.
         */
        fun migrateName(saved: String?): String {
            val t = saved?.trim().orEmpty()
            return if (t.isEmpty() || t.equals(Branding.LEGACY_NAME, ignoreCase = true)) Branding.ASSISTANT else saved!!
        }

        private fun placementJson(p: OrbPlacement) = JSONObject().put("edge", p.edge.name).put("y", p.yFraction.toDouble())

        private fun placementFrom(o: JSONObject?, default: OrbPlacement): OrbPlacement {
            if (o == null) return default
            val edge = Edge.values().firstOrNull { it.name == o.optString("edge") } ?: default.edge
            val y = o.optDouble("y", default.yFraction.toDouble()).toFloat()
            return OrbPlacement(edge, y).sane()
        }

        /** Parse a saved file; anything wrong gives [DISABLED] (never an accidentally enabled orb). */
        fun fromJson(text: String?): OrbConfig {
            if (text.isNullOrBlank()) return DISABLED
            return try {
                val o = JSONObject(text)
                val d = OrbConfig()
                val gestures = o.optJSONObject("gestures")?.let { g -> g.keys().asSequence().associateWith { g.optString(it) } }
                OrbConfig(
                    enabled = o.optBoolean("enabled", false),
                    paused = o.optBoolean("paused", false),
                    name = migrateName(if (o.has("name")) o.optString("name") else null),
                    accent = OrbAccent.values().firstOrNull { it.name == o.optString("accent") } ?: d.accent,
                    surface = OrbSurface.values().firstOrNull { it.name == o.optString("surface") } ?: d.surface,
                    sizeDp = o.optInt("sizeDp", d.sizeDp),
                    opacityPercent = o.optInt("opacity", d.opacityPercent),
                    intensity = AnimationIntensity.values().firstOrNull { it.name == o.optString("intensity") } ?: d.intensity,
                    reducedMotion = o.optBoolean("reducedMotion", false),
                    updateStyle = UpdateStyle.values().firstOrNull { it.name == o.optString("updateStyle") } ?: d.updateStyle,
                    gestures = GestureAssignments.fromStrings(gestures),
                    pinned = o.optJSONArray("pinned")?.let { a -> (0 until a.length()).mapNotNull { a.optString(it).takeIf { s -> s.isNotEmpty() } } } ?: emptyList(),
                    portrait = placementFrom(o.optJSONObject("portrait"), d.portrait),
                    landscape = placementFrom(o.optJSONObject("landscape"), d.landscape),
                ).sane()
            } catch (_: Exception) { DISABLED }
        }

        fun read(file: File): OrbConfig = try { if (file.exists()) fromJson(file.readText()) else DISABLED } catch (_: Exception) { DISABLED }

        /** Write through a temp file so a crash cannot leave half a file (which would read back as disabled). */
        fun write(file: File, config: OrbConfig): Boolean = try {
            val tmp = File(file.parentFile, file.name + ".tmp")
            tmp.writeText(config.sane().toJson())
            if (!tmp.renameTo(file)) { file.writeText(config.sane().toJson()); tmp.delete() }
            true
        } catch (_: Exception) { false }
    }
}
