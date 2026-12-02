package com.jarvis.local

import java.util.Locale
import kotlin.math.roundToInt
import kotlin.math.roundToLong
import org.json.JSONArray
import org.json.JSONObject

/** GET /api/v1/ai-hub as the phone shows it: the PC's hardware, the model catalog with fits, and the download. */
internal data class AiHubState(
    val hardware: AiHubHardware = AiHubHardware(),
    val models: List<AiHubEntry> = emptyList(),
    /** Purpose ("voice", "balanced", "lite", "coding", "deep") -> catalog ids, best first. */
    val recommendations: Map<String, List<String>> = emptyMap(),
    val otherInstalled: List<AiHubOtherModel> = emptyList(),
    /** The Ollama tag of the everyday model. */
    val selected: String? = null,
    val download: AiHubDownload = AiHubDownload(),
    val freeGb: Double? = null,
    val canManage: Boolean = false,
) {
    /** The GPU memory Jarvis budgets for models (every fit carries the same figure). */
    val gpuBudgetGb: Double? get() = models.firstNotNullOfOrNull { it.fit.gpuBudgetGb }

    val selectedEntry: AiHubEntry? get() = selected?.let { tag -> models.firstOrNull { it.tag == tag } }

    val selectedLoaded: Boolean get() = selected != null && selected in hardware.loaded

    val installedModels: List<AiHubEntry> get() = models.filter { it.installed }

    val installedCount: Int get() = installedModels.size + otherInstalled.size

    fun entry(id: String): AiHubEntry? = models.firstOrNull { it.id == id }

    /** The catalog name for an Ollama tag, or the tag itself. */
    fun nameForTag(tag: String): String = models.firstOrNull { it.tag == tag }?.name ?: tag

    /** The first recommended model for a purpose, or null when nothing fits. */
    fun recommended(purpose: String): AiHubEntry? =
        recommendations[purpose].orEmpty().firstNotNullOfOrNull { entry(it) }

    /** The installed size of a catalog model (Ollama's figure, else the download size). */
    fun installedSizeGb(entry: AiHubEntry): Double? =
        hardware.installedSizes[entry.tag] ?: entry.downloadGb

    /** Whether a model may be deleted from this phone: not the everyday model, not loaded right now. */
    fun canDelete(tag: String?): Boolean =
        canManage && !tag.isNullOrBlank() && tag != selected && tag !in hardware.loaded

    private val BLOCKED = setOf("insufficient_memory", "insufficient_storage", "incompatible")

    /** What the row of a catalog model offers on the right. */
    fun action(entry: AiHubEntry): AiHubAction = when {
        entry.installed -> AiHubAction.Installed
        download.running && download.isFor(entry) -> AiHubAction.Downloading(download.progressPercent)
        canManage && entry.tag != null -> AiHubAction.Get(
            downloadGb = entry.downloadGb,
            outlined = entry.fit.isSlower,
            // A model that doesn't fit this PC (or its disk) can't be fetched from the phone either, like the desktop.
            enabled = !download.running && entry.fit.cls !in BLOCKED,
        )
        else -> AiHubAction.None
    }

    /** The download card: shown while a download runs or after the last one failed or was cancelled. */
    val showDownloadCard: Boolean get() = download.running || download.failed || download.cancelled
}

internal data class AiHubHardware(
    val gpuName: String? = null,
    val gpuDedicatedGb: Double? = null,
    val totalRamGb: Double? = null,
    val ollamaRunning: Boolean = false,
    val loaded: List<String> = emptyList(),
    /** Ollama tag -> size on disk, for the models Ollama lists. */
    val installedSizes: Map<String, Double> = emptyMap(),
) {
    val hasDedicatedGpu: Boolean get() = gpuName != null
}

internal data class AiHubFit(
    val cls: String = "",
    val placement: String? = null,
    val contextTokens: Long? = null,
    val needGb: Double? = null,
    val measured: Boolean = false,
    val gpuBudgetGb: Double? = null,
    val reasons: List<String> = emptyList(),
    val warnings: List<String> = emptyList(),
) {
    /** Runs, but not entirely on the graphics card (or the fit says it's slow). */
    val isSlower: Boolean get() = placement == "hybrid" || placement == "cpu" || cls == "slow"
}

internal data class AiHubEntry(
    val id: String,
    val name: String,
    val tag: String?,
    val downloadGb: Double?,
    val quantization: String?,
    val paramsB: Double?,
    val activeParamsB: Double?,
    val contextMaxTokens: Long?,
    val licenseName: String?,
    val licenseUrl: String?,
    /** Null: the catalog doesn't say. */
    val commercial: Boolean?,
    val restrictions: String?,
    val installed: Boolean,
    val loaded: Boolean,
    val fit: AiHubFit,
)

internal data class AiHubOtherModel(
    val tag: String,
    val sizeGb: Double?,
    val parameterSize: String?,
    val quantization: String?,
)

internal data class AiHubDownload(
    val model: String? = null,
    val id: String? = null,
    val name: String? = null,
    val running: Boolean = false,
    val state: String = "idle",
    val completedBytes: Long = 0,
    val totalBytes: Long = 0,
    val percent: Double? = null,
    val speedBps: Double? = null,
    val etaSeconds: Long? = null,
    val error: String? = null,
) {
    val failed: Boolean get() = !running && (state in FAILED_STATES || !error.isNullOrBlank()) && !cancelled
    val cancelled: Boolean get() = !running && state in CANCELLED_STATES

    /** Progress as 0..1, or null when the size isn't known yet (indeterminate). */
    val progress: Float?
        get() {
            val p = percent ?: if (totalBytes > 0) completedBytes * 100.0 / totalBytes else return null
            return (p / 100.0).coerceIn(0.0, 1.0).toFloat()
        }

    val progressPercent: Int? get() = progress?.let { (it * 100).roundToInt() }

    val displayName: String get() = name ?: model ?: id ?: "the model"

    fun isFor(entry: AiHubEntry): Boolean =
        (id != null && id == entry.id) || (model != null && model == entry.tag)

    private companion object {
        val FAILED_STATES = setOf("failed", "error", "errored")
        val CANCELLED_STATES = setOf("cancelled", "canceled")
    }
}

internal sealed interface AiHubAction {
    data object Installed : AiHubAction
    data class Downloading(val percent: Int?) : AiHubAction
    data class Get(val downloadGb: Double?, val outlined: Boolean, val enabled: Boolean) : AiHubAction
    data object None : AiHubAction
}

/** GET /api/v1/models/choice: the models the everyday brain can switch to (Ollama tags). */
internal data class AiHubChoices(val selected: String?, val options: List<String>)

/** The purposes of the Recommended tab, in the order shown. */
internal enum class AiHubPurpose(val key: String, val label: String) {
    VOICE("voice", "Voice"),
    EVERYDAY("balanced", "Everyday"),
    LITE("lite", "Lite"),
    CODING("coding", "Coding"),
    DEEP("deep", "Deep"),
}

internal object AiHubModel {
    /** Parse GET /api/v1/ai-hub. Never throws: missing or malformed fields become defaults. */
    fun parse(json: JSONObject?): AiHubState {
        if (json == null) return AiHubState()
        val hardware = json.opt("hardware") as? JSONObject
        val models = (json.opt("models") as? JSONArray).objects().mapNotNull(::parseEntry)
        val recommendations = linkedMapOf<String, List<String>>()
        (json.opt("recommendations") as? JSONObject)?.let { recs ->
            for (key in recs.keys()) {
                recommendations[key] = (recs.opt(key) as? JSONArray).strings()
            }
        }
        val others = (json.opt("other_installed") as? JSONArray).objects().mapNotNull { other ->
            val tag = other.str("tag") ?: return@mapNotNull null
            AiHubOtherModel(tag, other.num("size_gb"), other.str("parameter_size"), other.str("quantization"))
        }
        val storage = json.opt("storage") as? JSONObject
        return AiHubState(
            hardware = parseHardware(hardware),
            models = models,
            recommendations = recommendations,
            otherInstalled = others,
            selected = json.str("selected"),
            download = parseDownload(json.opt("download") as? JSONObject),
            freeGb = storage?.num("free_gb") ?: (hardware?.opt("storage") as? JSONObject)?.num("free_gb"),
            canManage = json.opt("can_manage") == true,
        )
    }

    /** Parse GET /api/v1/ai-hub/downloads ({"download": {...}, "history": [...]}). */
    fun parseDownloads(json: JSONObject?): AiHubDownload = parseDownload(json?.opt("download") as? JSONObject)

    fun parseChoices(json: JSONObject?): AiHubChoices = AiHubChoices(
        selected = json?.str("selected"),
        options = (json?.opt("options") as? JSONArray).objects().mapNotNull { it.str("name") }.distinct(),
    )

    private fun parseHardware(hw: JSONObject?): AiHubHardware {
        if (hw == null) return AiHubHardware()
        val gpus = (hw.opt("gpus") as? JSONArray).objects()
        val primaryIndex = (hw.opt("primary_gpu") as? Number)?.toInt()
        val primary = primaryIndex?.let { gpus.getOrNull(it) }
        // A discrete card: the primary one when it is discrete, else the first discrete card listed.
        val gpu = primary?.takeIf { it.opt("integrated") != true }
            ?: gpus.firstOrNull { it.opt("integrated") == false }
        val ollama = ((hw.opt("engines") as? JSONObject)?.opt("ollama") as? JSONObject)
        val sizes = linkedMapOf<String, Double>()
        for (model in (hw.opt("models") as? JSONArray).objects()) {
            val name = model.str("name") ?: continue
            model.num("size_gb")?.let { sizes[name] = it }
        }
        return AiHubHardware(
            gpuName = gpu?.str("name"),
            gpuDedicatedGb = gpu?.num("dedicated_vram_gb"),
            totalRamGb = (hw.opt("memory") as? JSONObject)?.num("total_gb"),
            ollamaRunning = ollama?.opt("running") == true,
            loaded = (hw.opt("loaded") as? JSONArray).strings(),
            installedSizes = sizes,
        )
    }

    private fun parseEntry(model: JSONObject): AiHubEntry? {
        val id = model.str("id") ?: return null
        val ollama = (model.opt("engines") as? JSONObject)?.opt("ollama") as? JSONObject
        val license = model.opt("license") as? JSONObject
        val fit = model.opt("fit") as? JSONObject
        return AiHubEntry(
            id = id,
            name = model.str("name") ?: ollama?.str("tag") ?: id,
            tag = ollama?.str("tag"),
            downloadGb = ollama?.num("download_gb"),
            quantization = ollama?.str("quantization"),
            paramsB = model.num("params_b"),
            activeParamsB = model.num("active_params_b"),
            contextMaxTokens = (model.opt("context") as? JSONObject)?.num("max_tokens")?.toLong(),
            licenseName = license?.str("name"),
            licenseUrl = license?.str("url"),
            commercial = license?.opt("commercial") as? Boolean,
            restrictions = license?.str("restrictions"),
            installed = model.opt("installed") == true,
            loaded = model.opt("loaded") == true,
            fit = AiHubFit(
                cls = fit?.str("class").orEmpty(),
                placement = fit?.str("placement"),
                contextTokens = fit?.num("context_tokens")?.toLong(),
                needGb = fit?.num("need_gb"),
                measured = fit?.opt("measured") == true,
                gpuBudgetGb = fit?.num("gpu_budget_gb"),
                reasons = (fit?.opt("reasons") as? JSONArray).strings(),
                warnings = (fit?.opt("warnings") as? JSONArray).strings(),
            ),
        )
    }

    private fun parseDownload(d: JSONObject?): AiHubDownload {
        if (d == null) return AiHubDownload()
        return AiHubDownload(
            model = d.str("model"),
            id = d.str("id"),
            name = d.str("name"),
            running = d.opt("running") == true,
            state = d.str("state")?.lowercase(Locale.ROOT) ?: "idle",
            completedBytes = d.num("completed")?.toLong()?.coerceAtLeast(0) ?: 0,
            totalBytes = d.num("total")?.toLong()?.coerceAtLeast(0) ?: 0,
            percent = d.num("percent"),
            speedBps = d.num("speed_bps")?.takeIf { it >= 0 },
            etaSeconds = d.num("eta_s")?.toLong()?.takeIf { it >= 0 },
            error = d.str("error"),
        )
    }

    // ---- Formatters ----

    /** "1.3", "19", "5.7", "292": one decimal below 100 GB (no ".0"), whole numbers above. */
    fun gb(value: Double?): String? {
        if (value == null || !value.isFinite()) return null
        if (value >= 100) return value.roundToLong().toString()
        val text = String.format(Locale.ROOT, "%.1f", value)
        return text.removeSuffix(".0")
    }

    fun bytesToGb(bytes: Long): String? = gb(bytes / 1e9)

    /** Bytes per second -> "21 MB/s" (one decimal under 10 MB/s). */
    fun speed(bps: Double?): String? {
        if (bps == null || !bps.isFinite() || bps <= 0) return null
        val mb = bps / 1e6
        val text = if (mb < 10) String.format(Locale.ROOT, "%.1f", mb).removeSuffix(".0") else mb.roundToLong().toString()
        return "$text MB/s"
    }

    /** Seconds -> "40 s", "3 min", "1 h 5 min". */
    fun eta(seconds: Long?): String? {
        if (seconds == null || seconds < 0) return null
        return when {
            seconds < 60 -> "$seconds s"
            seconds < 3600 -> "${(seconds + 30) / 60} min"
            else -> {
                val h = seconds / 3600
                val m = (seconds % 3600) / 60
                if (m == 0L) "$h h" else "$h h $m min"
            }
        }
    }

    /** "2.9 of 4.7 GB · 21 MB/s · about 1 min left", leaving out what isn't known. */
    fun progressLine(d: AiHubDownload): String {
        val parts = mutableListOf<String>()
        if (d.totalBytes > 0) parts += "${bytesToGb(d.completedBytes)} of ${bytesToGb(d.totalBytes)} GB"
        else if (d.completedBytes > 0) parts += "${bytesToGb(d.completedBytes)} GB"
        speed(d.speedBps)?.let { parts += it }
        eta(d.etaSeconds)?.let { parts += "about $it left" }
        return if (parts.isEmpty()) "Starting" else parts.joinToString(" · ")
    }

    /** The fit badge: its words and tone. */
    fun fitBadge(fit: AiHubFit): Pair<String, Tone> = when (fit.cls) {
        "compatible" -> (if (fit.placement == "cpu") "Fits the processor" else "Fits the GPU") to Tone.Ok
        "compatible_reduced_context" -> "Fits (2k context)" to Tone.Ok
        "cpu_fallback" -> (if (fit.placement == "hybrid") "GPU + RAM" else "Processor") to Tone.Warn
        "slow" -> "Slow" to Tone.Warn
        "experimental" -> "Experimental" to Tone.Warn
        "insufficient_memory" -> "Doesn't fit" to Tone.Danger
        "insufficient_storage" -> "Not enough disk" to Tone.Danger
        "incompatible" -> "Incompatible" to Tone.Danger
        else -> "Unknown fit" to Tone.Neutral
    }

    /** Where a model runs: "GPU", "GPU + RAM" or "CPU" (null when it doesn't run). */
    fun placementLabel(placement: String?): String? = when (placement) {
        "gpu" -> "GPU"
        "hybrid" -> "GPU + RAM"
        "cpu" -> "CPU"
        else -> null
    }

    /** The muted line under a Get button for a model that won't run fully on the graphics card. */
    fun slowerNote(fit: AiHubFit): String? = when {
        fit.placement == "hybrid" -> "Slower: runs partly from RAM"
        fit.placement == "cpu" -> "Slower: runs on the processor"
        fit.cls == "slow" -> "Slower on your PC"
        else -> null
    }

    /** "Measured 5.2 GB on the graphics card" or "About 1.5 GB". */
    fun needLine(fit: AiHubFit): String? {
        val need = gb(fit.needGb) ?: return null
        return if (fit.measured) "Measured $need GB on the graphics card" else "About $need GB"
    }

    /** "8.95B parameters", "25.2B parameters (3.8B active)". */
    fun paramsLine(entry: AiHubEntry): String? {
        val total = number(entry.paramsB) ?: return null
        val active = number(entry.activeParamsB)
        return if (active != null) "${total}B parameters (${active}B active)" else "${total}B parameters"
    }

    fun tokens(value: Long?): String? = value?.takeIf { it > 0 }?.let { String.format(Locale.US, "%,d", it) }

    /** The text of the download confirmation. */
    fun downloadConfirmText(entry: AiHubEntry): String {
        val sentences = mutableListOf<String>()
        val size = gb(entry.downloadGb)
        sentences += if (size != null) "$size GB from the Ollama library to your PC." else "From the Ollama library to your PC."
        entry.licenseName?.let { name ->
            sentences += when (entry.commercial) {
                true -> "Licence: $name (commercial use allowed)."
                false -> "Licence: $name (non-commercial use only)."
                null -> "Licence: $name."
            }
        }
        gb(entry.fit.needGb)?.let { need ->
            val memory = if (entry.fit.placement == "gpu") "graphics memory" else "memory"
            sentences += "About $need GB of $memory when it runs."
        }
        return sentences.joinToString(" ")
    }

    private fun number(value: Double?): String? {
        if (value == null || !value.isFinite() || value <= 0) return null
        return String.format(Locale.ROOT, "%.2f", value).trimEnd('0').trimEnd('.')
    }

    // ---- Defensive JSON access (JSONObject.optString turns null into "null") ----

    private fun JSONObject.str(key: String): String? = (opt(key) as? String)?.trim()?.takeIf { it.isNotEmpty() }

    private fun JSONObject.num(key: String): Double? = (opt(key) as? Number)?.toDouble()?.takeIf { it.isFinite() }

    private fun JSONArray?.objects(): List<JSONObject> =
        if (this == null) emptyList() else (0 until length()).mapNotNull { opt(it) as? JSONObject }

    private fun JSONArray?.strings(): List<String> =
        if (this == null) emptyList() else (0 until length()).mapNotNull { (opt(it) as? String)?.takeIf(String::isNotBlank) }
}
