package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AiHubModelTest {
    /** A trimmed copy of the real GET /api/v1/ai-hub payload a phone saw (2026-12-02). */
    private val payload = """
        {"catalog":{"version":"2026.12.02"},
         "hardware":{
          "memory":{"total_gb":31.7,"available_gb":1.7},
          "gpus":[
           {"name":"Intel(R) UHD Graphics","integrated":true,"dedicated_vram_gb":0.1},
           {"name":"NVIDIA GeForce RTX 4070 Laptop GPU","integrated":false,"dedicated_vram_gb":7.8,"driver":"616.56"}],
          "primary_gpu":1,
          "storage":{"model_dir":null,"free_gb":292.4,"total_gb":951.6},
          "engines":{"ollama":{"endpoint":"http://127.0.0.1:11436","version":"0.40.16","running":true}},
          "models":[{"name":"qwen3.5:2b","size_gb":2.5},{"name":"qwen3.5:9b","size_gb":6.1}],
          "loaded":["qwen3.5:9b"],"errors":[]},
         "reflex_only":false,
         "models":[
          {"id":"qwen3.5-0.8b","name":"Qwen3.5 0.8B","params_b":0.75,"active_params_b":null,
           "engines":{"ollama":{"tag":"qwen3.5:0.8b","quantization":"Q8_0","download_gb":1.3}},
           "context":{"max_tokens":262144,"recommended_tokens":4096},
           "license":{"name":"Apache-2.0","url":"https://www.apache.org/licenses/LICENSE-2.0","commercial":true,"restrictions":""},
           "installed":false,"loaded":false,
           "fit":{"id":"qwen3.5-0.8b","class":"compatible","placement":"gpu","context_tokens":4096,"need_gb":1.5,
            "estimate":true,"measured":false,"gpu_budget_gb":5.65,"ram_budget_gb":27.7,
            "reasons":["Fits on the NVIDIA GeForce RTX 4070 Laptop GPU at 4096 tokens (needs about 1.5 GB, with 5.7 GB budgeted)."],
            "warnings":[]},"recommended_for":["lite"]},
          {"id":"qwen3.5-2b","name":"Qwen3.5 2B",
           "engines":{"ollama":{"tag":"qwen3.5:2b","download_gb":2.7}},
           "license":{"name":"Apache-2.0","commercial":true},
           "installed":true,"loaded":false,
           "fit":{"class":"compatible","placement":"gpu","need_gb":2.6,"gpu_budget_gb":5.65,"reasons":[],"warnings":[]}},
          {"id":"qwen3.5-9b","name":"Qwen3.5 9B","params_b":8.95,
           "engines":{"ollama":{"tag":"qwen3.5:9b","quantization":"Q4_K_M","download_gb":6.6}},
           "license":{"name":"Apache-2.0","commercial":true},
           "installed":true,"loaded":true,
           "fit":{"class":"compatible","placement":"gpu","context_tokens":4096,"need_gb":5.16,"estimate":false,
            "measured":true,"gpu_budget_gb":5.65,
            "reasons":["Fits on the NVIDIA GeForce RTX 4070 Laptop GPU at 4096 tokens (needs 5.2 GB, with 5.7 GB budgeted)."],
            "warnings":["Only 1.7 GB of RAM is currently available."]}},
          {"id":"qwen2.5-coder-3b","name":"Qwen2.5 Coder 3B",
           "engines":{"ollama":{"tag":"qwen2.5-coder:3b","download_gb":1.9}},
           "license":{"name":"Qwen Research License","commercial":false,
            "restrictions":"Non-commercial: research or evaluation purposes only; commercial use needs a separate licence from Alibaba Cloud."},
           "installed":false,"loaded":false,
           "fit":{"class":"compatible","placement":"gpu","need_gb":2.3,"reasons":[],"warnings":[]}},
          {"id":"qwen2.5-coder-7b","name":"Qwen2.5 Coder 7B",
           "engines":{"ollama":{"tag":"qwen2.5-coder:7b","download_gb":4.7}},
           "installed":false,"loaded":false,
           "fit":{"class":"compatible","placement":"gpu","need_gb":5.0,"reasons":[],"warnings":[]}},
          {"id":"gemma4-26b","name":"Gemma 4 26B (MoE)","params_b":25.2,"active_params_b":3.8,
           "engines":{"ollama":{"tag":"gemma4:26b","quantization":"Q4_K_M","download_gb":19}},
           "license":{"name":"Apache-2.0","commercial":true},
           "installed":false,"loaded":false,
           "fit":{"class":"cpu_fallback","placement":"hybrid","need_gb":18.1,"measured":false,"gpu_budget_gb":5.65,
            "reasons":["Fits the HYBRID memory budget of 33.4 GB (needs about 18.1 GB, 3.8B active parameters)."],
            "warnings":["Only 1.7 GB of RAM is currently available."]}},
          {"id":"gpt-oss-120b","name":"gpt-oss 120B",
           "engines":{"ollama":{"tag":"gpt-oss:120b","download_gb":65}},
           "installed":false,"loaded":false,
           "fit":{"class":"insufficient_memory","placement":null,"need_gb":60.3,
            "reasons":["Needs about 60.3 GB, exceeding the 33.4 GB combined memory budget."],"warnings":[]}}],
         "recommendations":{"lite":["qwen3.5-0.8b","qwen2.5-coder-1.5b","qwen3.5-2b"],
          "voice":["qwen3.5-9b","qwen3.5-2b"],"balanced":["qwen3.5-9b"],
          "coding":["qwen2.5-coder-7b"],"deep":["gemma4-26b"]},
         "other_installed":[],
         "selected":"qwen3.5:9b",
         "download":{"model":null,"id":null,"name":null,"running":false,"state":"idle","status":"idle",
          "completed":0,"total":0,"percent":null,"speed_bps":null,"eta_s":null,"error":null,
          "already_installed":false,"started":null},
         "storage":{"model_dir":null,"free_gb":313.928994816,"used_by_models_gb":9.234222362},
         "can_manage":true}
    """.trimIndent()

    private val hub = AiHubModel.parse(JSONObject(payload))

    @Test
    fun parsesTheHardwareOfThePc() {
        val hw = hub.hardware
        assertEquals("NVIDIA GeForce RTX 4070 Laptop GPU", hw.gpuName)
        assertEquals(7.8, hw.gpuDedicatedGb!!, 1e-9)
        assertEquals(31.7, hw.totalRamGb!!, 1e-9)
        assertTrue(hw.ollamaRunning)
        assertEquals(listOf("qwen3.5:9b"), hw.loaded)
        assertEquals("5.7", AiHubModel.gb(hub.gpuBudgetGb))
        assertEquals("314", AiHubModel.gb(hub.freeGb))  // the top-level storage, not hardware.storage
        assertTrue(hub.canManage)
    }

    @Test
    fun theEverydayBrainIsTheSelectedTagWithItsMeasuredNeed() {
        val brain = hub.selectedEntry!!
        assertEquals("Qwen3.5 9B", brain.name)
        assertTrue(hub.selectedLoaded)
        assertEquals("Measured 5.2 GB on the graphics card", AiHubModel.needLine(brain.fit))
        assertEquals("About 1.5 GB", AiHubModel.needLine(hub.entry("qwen3.5-0.8b")!!.fit))
        assertEquals("qwen9:unknown", hub.nameForTag("qwen9:unknown"))
    }

    @Test
    fun recommendationsPickTheFirstIdForEachPurpose() {
        assertEquals("Qwen3.5 9B", hub.recommended(AiHubPurpose.VOICE.key)!!.name)
        assertEquals("Qwen3.5 9B", hub.recommended(AiHubPurpose.EVERYDAY.key)!!.name)
        assertEquals("Qwen3.5 0.8B", hub.recommended(AiHubPurpose.LITE.key)!!.name)
        assertEquals("Qwen2.5 Coder 7B", hub.recommended(AiHubPurpose.CODING.key)!!.name)
        assertEquals("Gemma 4 26B (MoE)", hub.recommended(AiHubPurpose.DEEP.key)!!.name)
        assertNull(hub.recommended("nothing"))
    }

    @Test
    fun actionsFollowInstalledDownloadAndPermission() {
        assertEquals(AiHubAction.Installed, hub.action(hub.entry("qwen3.5-9b")!!))
        assertEquals(AiHubAction.Get(1.3, outlined = false, enabled = true), hub.action(hub.entry("qwen3.5-0.8b")!!))
        val gemma = hub.entry("gemma4-26b")!!
        assertEquals(AiHubAction.Get(19.0, outlined = true, enabled = true), hub.action(gemma))
        assertEquals("Slower: runs partly from RAM", AiHubModel.slowerNote(gemma.fit))

        val downloading = hub.copy(download = AiHubDownload(id = "qwen2.5-coder-7b", running = true, state = "running",
            completedBytes = 2_900_000_000, totalBytes = 4_700_000_000, percent = 62.0))
        assertEquals(AiHubAction.Downloading(62), downloading.action(downloading.entry("qwen2.5-coder-7b")!!))
        assertEquals(AiHubAction.Get(1.3, outlined = false, enabled = false),
            downloading.action(downloading.entry("qwen3.5-0.8b")!!))

        val viewer = hub.copy(canManage = false)
        assertEquals(AiHubAction.None, viewer.action(viewer.entry("qwen3.5-0.8b")!!))

        // A model that doesn't fit this PC can't be fetched (like the desktop).
        assertEquals(AiHubAction.Get(65.0, outlined = false, enabled = false), hub.action(hub.entry("gpt-oss-120b")!!))
    }

    @Test
    fun installedTabCountsAndDeleteRules() {
        assertEquals(2, hub.installedCount)
        assertEquals(listOf("qwen3.5-2b", "qwen3.5-9b"), hub.installedModels.map { it.id })
        assertEquals(2.5, hub.installedSizeGb(hub.entry("qwen3.5-2b")!!)!!, 1e-9)
        assertTrue(hub.canDelete("qwen3.5:2b"))
        assertFalse(hub.canDelete("qwen3.5:9b"))  // selected and loaded
        assertFalse(hub.copy(canManage = false).canDelete("qwen3.5:2b"))
    }

    @Test
    fun fitBadgesHaveWordsAndTones() {
        assertEquals("Fits the GPU" to Tone.Ok, AiHubModel.fitBadge(AiHubFit("compatible", "gpu")))
        assertEquals("Fits the processor" to Tone.Ok, AiHubModel.fitBadge(AiHubFit("compatible", "cpu")))
        assertEquals("Fits (2k context)" to Tone.Ok, AiHubModel.fitBadge(AiHubFit("compatible_reduced_context", "gpu")))
        assertEquals("GPU + RAM" to Tone.Warn, AiHubModel.fitBadge(hub.entry("gemma4-26b")!!.fit))
        assertEquals("Processor" to Tone.Warn, AiHubModel.fitBadge(AiHubFit("cpu_fallback", "cpu")))
        assertEquals("Slow" to Tone.Warn, AiHubModel.fitBadge(AiHubFit("slow", "hybrid")))
        assertEquals("Experimental" to Tone.Warn, AiHubModel.fitBadge(AiHubFit("experimental")))
        assertEquals("Doesn't fit" to Tone.Danger, AiHubModel.fitBadge(hub.entry("gpt-oss-120b")!!.fit))
        assertEquals("Not enough disk" to Tone.Danger, AiHubModel.fitBadge(AiHubFit("insufficient_storage")))
        assertEquals("Incompatible" to Tone.Danger, AiHubModel.fitBadge(AiHubFit("incompatible")))
        assertEquals("GPU", AiHubModel.placementLabel("gpu"))
        assertEquals("GPU + RAM", AiHubModel.placementLabel("hybrid"))
        assertNull(AiHubModel.placementLabel(null))
    }

    @Test
    fun licencesAndTheDownloadConfirmation() {
        val coder = hub.entry("qwen2.5-coder-3b")!!
        assertEquals(false, coder.commercial)
        assertEquals(
            "1.9 GB from the Ollama library to your PC. Licence: Qwen Research License (non-commercial use only). " +
                "About 2.3 GB of graphics memory when it runs.",
            AiHubModel.downloadConfirmText(coder),
        )
        assertEquals(
            "19 GB from the Ollama library to your PC. Licence: Apache-2.0 (commercial use allowed). " +
                "About 18.1 GB of memory when it runs.",
            AiHubModel.downloadConfirmText(hub.entry("gemma4-26b")!!),
        )
        assertNull(hub.entry("qwen3.5-0.8b")!!.restrictions)  // "" is no restriction
        assertEquals("25.2B parameters (3.8B active)", AiHubModel.paramsLine(hub.entry("gemma4-26b")!!))
        assertEquals("262,144", AiHubModel.tokens(hub.entry("qwen3.5-0.8b")!!.contextMaxTokens))
    }

    @Test
    fun idleDownloadParsesAndHidesTheCard() {
        val d = hub.download
        assertFalse(d.running)
        assertFalse(d.failed)
        assertNull(d.progress)
        assertFalse(hub.showDownloadCard)
    }

    @Test
    fun runningAndFailedDownloadsFromThePoll() {
        val running = AiHubModel.parseDownloads(JSONObject("""
            {"download":{"model":"qwen2.5-coder:7b","id":"qwen2.5-coder-7b","name":"Qwen2.5 Coder 7B","running":true,
             "state":"running","completed":2900000000,"total":4700000000,"percent":61.7,"speed_bps":21000000,"eta_s":86,
             "error":null},"history":[]}
        """))
        assertTrue(running.running)
        assertEquals(62, running.progressPercent)
        assertEquals("2.9 of 4.7 GB · 21 MB/s · about 1 min left", AiHubModel.progressLine(running))

        val failed = AiHubModel.parseDownloads(JSONObject(
            """{"download":{"name":"Gemma 4 26B","running":false,"state":"failed","error":"Not enough disk space"}}"""))
        assertTrue(failed.failed)
        assertEquals("Not enough disk space", failed.error)
        assertTrue(hub.copy(download = failed).showDownloadCard)

        val cancelled = AiHubModel.parseDownloads(JSONObject("""{"download":{"running":false,"state":"cancelled"}}"""))
        assertTrue(cancelled.cancelled)
        assertFalse(cancelled.failed)
    }

    @Test
    fun formatters() {
        assertEquals("1.3", AiHubModel.gb(1.3))
        assertEquals("19", AiHubModel.gb(19.0))
        assertEquals("5.2", AiHubModel.gb(5.16))
        assertNull(AiHubModel.gb(null))
        assertEquals("1.5 MB/s", AiHubModel.speed(1_500_000.0))
        assertNull(AiHubModel.speed(0.0))
        assertEquals("40 s", AiHubModel.eta(40))
        assertEquals("1 h 5 min", AiHubModel.eta(3_900))
        assertEquals("Starting", AiHubModel.progressLine(AiHubDownload(running = true)))
    }

    @Test
    fun choicesParse() {
        val choices = AiHubModel.parseChoices(JSONObject(
            """{"selected":"qwen3.5:9b","options":[{"name":"qwen3.5:9b","vram_mb":6000},{"name":"qwen3.5:2b"},{"x":1}]}"""))
        assertEquals("qwen3.5:9b", choices.selected)
        assertEquals(listOf("qwen3.5:9b", "qwen3.5:2b"), choices.options)
    }

    @Test
    fun badDataNeverThrows() {
        val empty = AiHubModel.parse(JSONObject("{}"))
        assertTrue(empty.models.isEmpty())
        assertNull(empty.hardware.gpuName)
        assertFalse(empty.canManage)
        assertNull(empty.selectedEntry)
        assertEquals(AiHubState(), AiHubModel.parse(null))

        val weird = AiHubModel.parse(JSONObject("""
            {"hardware":{"gpus":"no","primary_gpu":7,"memory":[],"loaded":[1,null,"a"]},
             "models":[{"name":"no id"},"text",{"id":"x","fit":"bad","engines":{"ollama":{"download_gb":"big"}}}],
             "recommendations":{"lite":"x","deep":[null,"x"]},"other_installed":[{"size_gb":1}],
             "selected":null,"download":{"completed":-5,"percent":"half"},"can_manage":"yes"}
        """))
        assertEquals(listOf("x"), weird.models.map { it.id })
        assertEquals("x", weird.models[0].name)
        assertNull(weird.models[0].downloadGb)
        assertEquals("Unknown fit" to Tone.Neutral, AiHubModel.fitBadge(weird.models[0].fit))
        assertEquals(listOf("a"), weird.hardware.loaded)
        assertTrue(weird.recommendations["lite"]!!.isEmpty())
        assertEquals("x", weird.recommended("deep")!!.id)
        assertTrue(weird.otherInstalled.isEmpty())
        assertNull(weird.selected)
        assertEquals(0L, weird.download.completedBytes)
        assertNull(weird.download.progress)
        assertFalse(weird.canManage)

        // A discrete card that isn't the primary one is still found; integrated only -> no GPU.
        val integrated = AiHubModel.parse(JSONObject(
            """{"hardware":{"gpus":[{"name":"UHD","integrated":true}],"primary_gpu":0}}"""))
        assertFalse(integrated.hardware.hasDedicatedGpu)
    }
}
