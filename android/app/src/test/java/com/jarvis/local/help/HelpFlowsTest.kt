package com.jarvis.local.help

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HelpFlowsTest {
    private fun snap(vararg pairs: Pair<String, Any?>) = HelpSnapshot.from(mapOf(*pairs))

    @Test fun theFlowsPortedAreExactlyTheOnesWhoseArticleIsNotWindowsOnly() {
        // the rule scripts/gen_android_help_fixtures.py applies in Python; the fixture lists the result
        val fromFixture = HelpTestSupport.fixture().getJSONArray("phone_flows").let { a -> (0 until a.length()).map { a.getString(it) } }
        assertEquals(fromFixture.sorted(), HelpFlows.FLOW_IDS.sorted())
        for (id in HelpFlows.FLOW_IDS) {
            val article = HelpTestSupport.kb[HelpFlows.articleOf(id)!!]!!
            assertTrue(id, article.platform != "windows")
        }
        assertEquals(12, HelpFlows.FLOW_IDS.size)
    }

    @Test fun everyNextActionIsAnInstructionOrARegisteredAndroidNavigation() {
        for (id in HelpFlows.FLOW_IDS) {
            val worst = HelpFlows.run(id, snap(
                "connectivity" to "offline", "pairing" to "expired", "engine_health" to "down", "last_error_category" to "auth",
                "permissions" to mapOf("microphone" to "denied", "overlay" to "denied", "battery_optimization" to "optimized"),
                "services" to mapOf("audio_input" to "silent", "speech" to "failed", "bluetooth_audio" to "disconnected", "remote_latency" to "high",
                    "video_stream" to "failed", "remote_display" to "blank", "companion" to "missing", "background_service" to "stopped"),
                "free_memory_gb" to 1.0, "needed_memory_gb" to 8.0))
            assertEquals(id, "problem_found", worst.outcome)
            for (a in worst.steps.flatMap { it.nextActions }) when (a) {
                is HelpAction.Say -> assertTrue(a.text.isNotBlank() && !a.text.contains("{") && !a.text.contains("://"))
                is HelpAction.Nav -> assertTrue(HelpRegistry.resolve(a.entry) != null)
            }
        }
    }

    @Test fun anEmptySnapshotIsInconclusiveNotAProblem() {
        for (id in HelpFlows.FLOW_IDS) assertEquals(id, "inconclusive", HelpFlows.run(id, HelpSnapshot.from(null)).outcome)
    }

    @Test fun privacyModeIsExpectedBehaviour() {
        val r = HelpFlows.run("blank_remote_display", snap("services" to mapOf("privacy_mode" to "on")))
        assertEquals("expected_behavior", r.outcome)
        assertEquals("privacy_mode", r.primary)
    }

    @Test fun theAllowListDropsEverythingElse() {
        val s = HelpSnapshot.from(mapOf(
            "connectivity" to "C:\\Users\\someone\\secret", "pairing" to "paired", "token" to "abc", "last_error" to "HTTP 403 for 10.0.0.2",
            "last_error_category" to "permission", "free_memory_gb" to Double.NaN, "needed_memory_gb" to true, "free_storage_gb" to 12.345,
            "permissions" to mapOf("microphone" to "granted", "contacts" to "granted", "camera" to "maybe"),
            "services" to "not a map", "model_fits" to "yes", "on_battery" to false))
        val keys = s.entries().map { it.first }
        assertEquals(setOf("pairing", "on_battery", "free_storage_gb", "permission: microphone", "last error category"), keys.toSet())
        assertEquals(12.35, s.num("free_storage_gb")!!, 1e-9)
        assertFalse(s.entries().any { it.second.contains("Users") || it.second.contains("10.0.0.2") || it.second.contains("abc") })
    }

    @Test fun parityWithThePythonFlows() {
        val cases = HelpTestSupport.fixture().getJSONArray("flows")
        assertTrue(cases.length() > 150)
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            val snapshot = HelpSnapshot.from(HelpTestSupport.toMap(c.getJSONObject("snapshot")))
            val results = c.getJSONObject("results")
            for (id in HelpFlows.FLOW_IDS) {
                val want = results.getJSONObject(id)
                val got = HelpFlows.run(id, snapshot)
                val label = "$id ${c.getJSONObject("snapshot")}"
                assertEquals(label, want.getString("outcome"), got.outcome)
                assertEquals(label, if (want.isNull("primary")) null else want.getString("primary"), got.primary)
                val steps = want.getJSONArray("steps")
                assertEquals(label, (0 until steps.length()).map { steps.getJSONArray(it).getString(0) to steps.getJSONArray(it).getString(1) },
                    got.steps.map { it.id to it.status.wire })
                val actions = want.getJSONArray("actions")
                val expected = (0 until actions.length()).map { actions.getJSONArray(it) }.map { a ->
                    if (a.getString(0) == "say") "say:" + a.getString(1)
                    else "nav:" + a.getString(1) + ":" + a.getJSONObject(2).keys().asSequence().map { k -> "$k=${a.getJSONObject(2).getString(k)}" }.joinToString(",")
                }
                val actual = got.nextActions.map {
                    when (it) {
                        is HelpAction.Say -> "say:" + it.text
                        is HelpAction.Nav -> "nav:" + it.entry.action + ":" + it.entry.params.entries.joinToString(",") { e -> "${e.key}=${e.value}" }
                    }
                }
                assertEquals(label, expected, actual)
            }
        }
    }
}
