package com.jarvis.local.companion

import com.jarvis.local.Branding
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class CompanionPrefsTest {
    @Test fun defaultsAreOptIn() {
        val p = CompanionPrefs(MemoryStore()).current
        assertFalse(p.enabled); assertFalse(p.hidden); assertFalse(p.muted)
        assertEquals(Branding.ASSISTANT, p.assistantName); assertEquals("en", p.language); assertEquals(setOf("pc"), p.authorizedSources)
    }

    private fun full() = CompanionSettings(
        enabled = true, hidden = true, muted = true, assistantName = "Friday", preferredName = "Rashi", language = "ta",
        personality = Personality.CONCISE, accent = "#ff8800", size = 1.3f, opacity = 0.6f,
        positions = mapOf("portrait" to OrbPosition(0.9f, 0.4f), "landscape" to OrbPosition(0.1f, 0.2f)),
        animation = AnimationIntensity.LOW, notificationStyle = NotificationStyle.DETAILED,
        gestures = mapOf(GestureKind.TAP to "ask_jarvis", GestureKind.LONG_PRESS to "emergency_stop"),
        quietHours = QuietHours(TimeWindow(true, 23 * 60, 6 * 60 + 30), allowApprovals = true, allowReminders = false),
        workingHours = WorkingHours(TimeWindow(true, 600, 1080), setOf(1, 2, 3)),
        importantProjects = listOf("kenverse", "jarvis"), updateCategories = setOf("dev", "approval"),
        notificationFrequency = NotificationFrequency.LIMITED, briefingTimes = listOf(480, 1200),
        brains = mapOf(BrainSurface.VOICE to "fast", BrainSurface.PROACTIVE_SUMMARIES to "local"),
        authorizedSources = setOf("pc"),
    )

    @Test fun roundTripThroughStore() {
        val store = MemoryStore()
        CompanionPrefs(store).update { full() }
        val back = CompanionPrefs(store).current
        assertEquals(full().copy(accent = "#FF8800"), back)
    }

    @Test fun exportImportRoundTrip() {
        val a = CompanionPrefs(MemoryStore()); a.update { full() }
        val text = a.export()
        val b = CompanionPrefs(MemoryStore())
        assertTrue(b.import(text))
        assertEquals(a.current, b.current)
    }

    @Test fun importRejectsGarbageAndKeepsSettings() {
        val p = CompanionPrefs(MemoryStore()); p.update { it.copy(assistantName = "Keep") }
        assertFalse(p.import("not json")); assertFalse(p.import("{}")); assertFalse(p.import("""{"version":99}"""))
        assertEquals("Keep", p.current.assistantName)
    }

    @Test fun importValidatesAndDropsUnknownKeys() {
        val p = CompanionPrefs(MemoryStore())
        assertTrue(p.import("""{"version":1,"enabled":true,"size":9,"opacity":0,"language":"fr","accent":"red","assistant_name":"${"x".repeat(200)}",
            "api_key":"sk-secret","token":"abc","gestures":{"TAP":"rm -rf /","DOUBLE_TAP":"pc_files"},"update_categories":["dev","bogus"],
            "quiet_hours":{"window":{"enabled":true,"start":5000,"end":-5}}}"""))
        val s = p.current
        assertTrue(s.enabled); assertEquals(1.6f, s.size); assertEquals(0.3f, s.opacity); assertEquals("en", s.language)
        assertEquals("#00E5FF", s.accent); assertEquals(CompanionSettingsJson.MAX_NAME, s.assistantName.length)
        assertEquals(mapOf(GestureKind.DOUBLE_TAP to "pc_files"), s.gestures)  // a gesture can only open a known feature
        assertEquals(setOf("dev"), s.updateCategories)
        assertEquals(1439, s.quietHours.window.startMinute); assertEquals(0, s.quietHours.window.endMinute)
        val out = p.export()
        assertFalse(out.contains("sk-secret")); assertFalse(out.contains("api_key")); assertFalse(out.contains("token"))
    }

    @Test fun resetAndDeleteAll() {
        val store = MemoryStore()
        val p = CompanionPrefs(store); p.update { full() }
        p.reset(); assertEquals(CompanionSettings(), p.current); assertNotNull(store.get(CompanionPrefs.KEY))
        p.update { full() }; p.deleteAll(); assertEquals(CompanionSettings(), p.current); assertNull(store.get(CompanionPrefs.KEY))
        assertEquals(CompanionSettings(), CompanionPrefs(store).current)
    }

    @Test fun corruptStoreFallsBackToDefaults() {
        val store = MemoryStore(); store.put(CompanionPrefs.KEY, "{{{")
        assertEquals(CompanionSettings(), CompanionPrefs(store).current)
    }

    @Test fun flowEmitsUpdates() {
        val p = CompanionPrefs(MemoryStore()); p.update { it.copy(muted = true) }
        assertTrue(p.settings.value.muted)
    }

    @Test fun timeWindowCrossesMidnight() {
        val w = TimeWindow(true, 22 * 60, 7 * 60)
        assertTrue(w.contains(23 * 60)); assertTrue(w.contains(3 * 60)); assertFalse(w.contains(12 * 60)); assertFalse(w.contains(7 * 60))
        assertTrue(w.contains(22 * 60)); assertFalse(TimeWindow(false, 0, 1000).contains(5))
        val day = TimeWindow(true, 9 * 60, 17 * 60); assertTrue(day.contains(9 * 60)); assertFalse(day.contains(17 * 60))
    }

    @Test fun storeNeverHoldsSecretLikeKeys() {
        val store = MemoryStore(); CompanionPrefs(store).update { full() }
        val json = JSONObject(store.get(CompanionPrefs.KEY)!!)
        json.keys().forEach { k -> assertFalse(k, Regex("key|token|secret|password", RegexOption.IGNORE_CASE).containsMatchIn(k)) }
    }
}
