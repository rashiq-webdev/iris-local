package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CommunityModelTest {
    private val payload = """
        {"models":[
          {"id":"a-abl","tag":"hf.co/a/abl:Q4","name":"Alpha Abliterated 8B","experimental":true,
           "category":"abliterated","modification":"abliterated","publisher":"alphalab",
           "base_model":{"name":"Llama 3.1 8B","publisher":"Meta","url":null},
           "license":{"name":"Llama 3.1 Community","url":null,"commercial":true,"restrictions":"","upstream":null},
           "download_gb":4.9,"quantization":"Q4_K_M","engines":["ollama"],
           "tool_calling":{"claimed_by_listing":true,"verified_by_jarvis":false},
           "known_limitations":["may ignore instructions"],"source_url":"https://example.invalid/a",
           "installed":true,"active":true,"level":"tools","checks":{"tool_calls":"passed"}},
          {"id":"b-unc","tag":"b-unc:latest","name":"Beta Uncensored","experimental":true,
           "category":"uncensored","modification":"uncensored-finetune","publisher":"betaworks",
           "base_model":{"name":"Qwen 3"},"license":{"name":"Apache-2.0"},
           "download_gb":2.0,"installed":true,"active":false,"level":"chat_only","checks":null},
          {"id":"c-off","tag":null,"name":"Gamma Reasoning","category":"reasoning","modification":"fine-tune",
           "installed":false,"active":false,"level":"chat_only"},
          {"id":"d-bad","tag":"d","installed":true},
          {"name":"No id"},
          "garbage", 7, null
        ],
        "imports":[
          {"id":"imp-1","kind":"gguf","tag":"my-gguf:latest","name":"My GGUF","size_gb":3.2,
           "installed":true,"active":false,"level":"chat_only","warnings":["unknown source"]},
          {"kind":"gguf"}
        ],
        "selected":"a-abl-tag","required_checks":["tool_calls"]}
    """.trimIndent()

    private fun parsed() = CommunityModel.parse(JSONObject(payload))

    private fun item(
        installed: Boolean = true,
        tag: String? = "t:1",
        active: Boolean = false,
        level: String = "chat_only",
    ) = CommunityItem(
        id = "x", tag = tag, name = "X Model", category = "abliterated", modification = "abliterated",
        publisher = "pub", baseName = "Base 7B", licenseName = "MIT", downloadGb = 1.0, quantization = "Q4",
        installed = installed, active = active, level = level,
    )

    @Test
    fun parsesModelsAndSkipsEntriesWithoutIdOrName() {
        val state = parsed()
        assertEquals(listOf("a-abl", "b-unc", "c-off"), state.models.map { it.id })
        val a = state.models[0]
        assertEquals("hf.co/a/abl:Q4", a.tag)
        assertEquals("Alpha Abliterated 8B", a.name)
        assertEquals("alphalab", a.publisher)
        assertEquals("Llama 3.1 8B", a.baseName)
        assertEquals("Llama 3.1 Community", a.licenseName)
        assertEquals(4.9, a.downloadGb!!, 0.001)
        assertEquals("Q4_K_M", a.quantization)
        assertTrue(a.installed)
        assertTrue(a.active)
        assertEquals("tools", a.level)
        assertEquals("chat_only", state.models[1].level)
        assertFalse(state.models[1].active)
    }

    @Test
    fun missingFieldsBecomeDefaultsAndNullTagIsAllowed() {
        val c = parsed().models[2]
        assertNull(c.tag)
        assertNull(c.publisher)
        assertNull(c.baseName)
        assertNull(c.licenseName)
        assertNull(c.downloadGb)
        assertFalse(c.installed)
        assertEquals(listOf("Reasoning", "Fine-tune"), CommunityModel.badges(c))
    }

    @Test
    fun parsesImports() {
        val state = parsed()
        assertEquals(1, state.imports.size)
        val imp = state.imports[0]
        assertEquals("My GGUF", imp.name)
        assertEquals("gguf", imp.kind)
        assertEquals("my-gguf:latest", imp.tag)
        assertTrue(imp.installed)
        assertEquals("a-abl-tag", state.selected)
        assertEquals(2, state.installedModels.size)
        assertEquals("GGUF file", CommunityModel.importKindLabel("gguf"))
    }

    @Test
    fun parseToleratesGarbage() {
        assertEquals(CommunityState(), CommunityModel.parse(null))
        assertEquals(CommunityState(), CommunityModel.parse(JSONObject()))
        val weird = CommunityModel.parse(
            JSONObject("""{"models":"x","imports":{"a":1},"selected":5}"""),
        )
        assertEquals(CommunityState(), weird)
        val nulls = CommunityModel.parse(
            JSONObject("""{"models":[{"id":"i","name":"N","tag":null,"license":"x","base_model":3,"level":null,"installed":"yes"}]}"""),
        )
        assertEquals(1, nulls.models.size)
        assertNull(nulls.models[0].tag)
        assertEquals("chat_only", nulls.models[0].level)
        assertFalse(nulls.models[0].installed)
    }

    @Test
    fun levelLabelAndToolsLine() {
        assertEquals("Chat-only", CommunityModel.levelLabel("chat_only"))
        assertEquals("Tools allowed", CommunityModel.levelLabel("tools"))
        assertEquals("Standard", CommunityModel.levelLabel("standard"))
        assertEquals("Chat-only", CommunityModel.levelLabel("weird"))
        assertEquals("Chat-only: it cannot use ${Branding.ASSISTANT} tools yet", CommunityModel.toolsLine(item()))
        assertEquals("${Branding.ASSISTANT} tools allowed (every action is still checked)",
            CommunityModel.toolsLine(item(level = "tools")))
    }

    @Test
    fun activeSummaryForCommunityModel() {
        val s = CommunityModel.activeSummary(null, CommunityState(
            models = listOf(item(tag = "t:1", active = true, level = "tools")), selected = "t:1"))
        assertEquals("X Model", s.name)
        assertTrue(s.toolsAvailable)
        assertEquals("Active model: X Model (experimental). System tools: available", s.text)

        val chat = CommunityModel.activeSummary(null, CommunityState(
            models = listOf(item(tag = "t:1", active = true)), selected = "t:1"))
        assertFalse(chat.toolsAvailable)
        assertEquals("Active model: X Model (experimental). System tools: chat-only", chat.text)

        val imported = CommunityModel.activeSummary(null, CommunityState(
            imports = listOf(CommunityImport("i", "gguf", "g:1", "My GGUF", true, true, "chat_only")), selected = "g:1"))
        assertEquals("My GGUF", imported.name)
        assertFalse(imported.toolsAvailable)
    }

    @Test
    fun activeSummaryForStableAndUnknown() {
        val hub = AiHubState(selected = "qwen3.5:9b")
        val community = CommunityState(models = listOf(item(tag = "t:1", active = false)), selected = "qwen3.5:9b")
        val s = CommunityModel.activeSummary(hub, community)
        assertEquals("qwen3.5:9b", s.name)
        assertTrue(s.toolsAvailable)
        assertEquals("Active model: qwen3.5:9b. System tools: available", s.text)

        val unknown = CommunityModel.activeSummary(null, null)
        assertNull(unknown.name)
        assertFalse(unknown.toolsAvailable)
        assertEquals("Active model unknown", unknown.text)
        assertEquals("Active model unknown", CommunityModel.activeSummary(AiHubState(), CommunityState()).text)
    }

    @Test
    fun selectConfirmTextExplainsTheRisk() {
        val text = CommunityModel.selectConfirmText(item())
        assertTrue(text, text.contains("experimental"))
        assertTrue(text, text.contains("pub"))
        assertTrue(text, text.contains("Base 7B"))
        assertTrue(text, text.contains("MIT"))
        assertTrue(text, text.contains("chat-only"))
        assertTrue(text, text.contains("PC"))
        assertFalse(text.contains("safe", ignoreCase = true))
    }

    @Test
    fun canSelectTruthTable() {
        assertTrue(CommunityModel.canSelect(item(), canManage = true))
        assertFalse(CommunityModel.canSelect(item(), canManage = false))
        assertFalse(CommunityModel.canSelect(item(installed = false), canManage = true))
        assertFalse(CommunityModel.canSelect(item(tag = null), canManage = true))
        assertFalse(CommunityModel.canSelect(item(active = true), canManage = true))
    }

    @Test
    fun sizeLine() {
        assertEquals("1 GB · Q4", CommunityModel.sizeLine(item()))
        assertNull(CommunityModel.sizeLine(item().copy(downloadGb = null, quantization = null)))
    }
}
