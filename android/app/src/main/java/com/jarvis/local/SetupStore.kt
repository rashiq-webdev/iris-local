package com.jarvis.local

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import java.util.Locale

/** Reads and writes the setup state (`onboarding_v1` in the `jarvis` preferences) and applies the chosen language. */
internal object SetupStore {
    private const val PREFS = "jarvis"

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** The launch decision (SetupGuide.decide) from this phone's real evidence; a first sight is saved at once, so a
     *  user who quits mid-setup is resumed instead of being counted as "already shown". */
    fun decide(context: Context): SetupGuide.Decision {
        val prefs = prefs(context)
        val legacy = SetupGuide.Legacy(
            shownBefore = prefs.getBoolean(SetupGuide.SHOWN_KEY, false),
            paired = try { Jarvis.deviceKey(context) != null } catch (_: Exception) { false },
            micGranted = context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED,
            askedOverlay = prefs.contains("asked_overlay"),
        )
        val decision = SetupGuide.decide(prefs.getString(SetupGuide.STATE_KEY, null), legacy)
        if (decision.persist) save(context, decision.state)
        return decision
    }

    fun load(context: Context): SetupGuide.State = decide(context).state

    fun save(context: Context, state: SetupGuide.State) {
        prefs(context).edit().putString(SetupGuide.STATE_KEY, SetupGuide.toJson(state)).apply()
    }

    /** The saved language only, read without touching anything else (used before the activity has a context). */
    private fun savedLanguage(context: Context): String =
        SetupGuide.fromJson(prefs(context).getString(SetupGuide.STATE_KEY, null))?.language ?: SetupGuide.LANG_SYSTEM

    /** The context the setup screens use: the chosen language, or the phone's own when it is "system". */
    fun localized(base: Context): Context {
        val tag = savedLanguage(base)
        if (tag == SetupGuide.LANG_SYSTEM) return base
        val config = Configuration(base.resources.configuration)
        config.setLocale(Locale.forLanguageTag(tag))
        return base.createConfigurationContext(config)
    }
}
