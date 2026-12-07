package com.jarvis.local

import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

/** One community model from GET /api/v1/ai-hub/community. Experimental by definition. */
internal data class CommunityItem(
    val id: String,
    /** The Ollama tag; null when the listing has none. */
    val tag: String?,
    val name: String,
    val category: String?,
    val modification: String?,
    val publisher: String?,
    val baseName: String?,
    val licenseName: String?,
    val downloadGb: Double?,
    val quantization: String?,
    val installed: Boolean,
    val active: Boolean,
    /** "chat_only", "tools" or "standard". */
    val level: String,
)

/** A model the owner imported on the PC (GGUF file, Ollama tag or endpoint). Read-only here. */
internal data class CommunityImport(
    val id: String,
    val kind: String?,
    val tag: String?,
    val name: String,
    val installed: Boolean,
    val active: Boolean,
    val level: String,
)

internal data class CommunityState(
    val models: List<CommunityItem> = emptyList(),
    val imports: List<CommunityImport> = emptyList(),
    /** The Ollama tag of the everyday model. */
    val selected: String? = null,
) {
    val installedModels: List<CommunityItem> get() = models.filter { it.installed }
}

internal data class ActiveSummary(val name: String?, val toolsAvailable: Boolean, val text: String)

internal object CommunityModel {
    const val PC_ONLY_NOTE =
        "Installing, allowing tools and testing happen on your PC in ${Branding.DESKTOP_APP} > AI Hub > Community."
    const val BANNER =
        "Experimental models. Community-modified models can be unreliable or unsafe. They start chat-only."
    const val EMPTY = "No community models are installed on your PC yet."

    /** Parse GET /api/v1/ai-hub/community. Never throws; entries without id or name are skipped. */
    fun parse(json: JSONObject?): CommunityState {
        if (json == null) return CommunityState()
        val models = (json.opt("models") as? JSONArray).objects().mapNotNull { m ->
            val id = m.str("id") ?: return@mapNotNull null
            val name = m.str("name") ?: return@mapNotNull null
            CommunityItem(
                id = id,
                tag = m.str("tag"),
                name = name,
                category = m.str("category"),
                modification = m.str("modification"),
                publisher = m.str("publisher"),
                baseName = (m.opt("base_model") as? JSONObject)?.str("name"),
                licenseName = (m.opt("license") as? JSONObject)?.str("name"),
                downloadGb = m.num("download_gb"),
                quantization = m.str("quantization"),
                installed = m.opt("installed") == true,
                active = m.opt("active") == true,
                level = m.str("level") ?: "chat_only",
            )
        }
        val imports = (json.opt("imports") as? JSONArray).objects().mapNotNull { m ->
            val id = m.str("id") ?: return@mapNotNull null
            val tag = m.str("tag")
            CommunityImport(
                id = id,
                kind = m.str("kind"),
                tag = tag,
                name = m.str("name") ?: tag ?: id,
                installed = m.opt("installed") == true,
                active = m.opt("active") == true,
                level = m.str("level") ?: "chat_only",
            )
        }
        return CommunityState(models, imports, json.str("selected"))
    }

    fun levelLabel(level: String?): String = when (level) {
        "tools" -> "Tools allowed"
        "standard" -> "Standard"
        else -> "Chat-only"
    }

    fun levelTone(level: String?): Tone = when (level) {
        "tools", "standard" -> Tone.Info
        else -> Tone.Neutral
    }

    fun toolsLine(item: CommunityItem): String = when (item.level) {
        "tools" -> "${Branding.ASSISTANT} tools allowed (every action is still checked)"
        "standard" -> "Standard model: ${Branding.ASSISTANT} tools allowed (every action is still checked)"
        else -> "Chat-only: it cannot use ${Branding.ASSISTANT} tools yet"
    }

    /** "Abliterated", "Uncensored fine-tune", "Community fine-tune" ... as short chip text. */
    fun categoryLabel(category: String?): String? = when (category) {
        null -> null
        "abliterated" -> "Abliterated"
        "uncensored" -> "Uncensored"
        "community-finetune" -> "Community fine-tune"
        else -> category.replace('-', ' ').replaceFirstChar { it.uppercase(Locale.ROOT) }
    }

    fun modificationLabel(modification: String?): String? = when (modification) {
        null -> null
        "uncensored-finetune" -> "Uncensored fine-tune"
        "fine-tune" -> "Fine-tune"
        "quantization-only" -> "Quantization only"
        else -> modification.replace('-', ' ').replaceFirstChar { it.uppercase(Locale.ROOT) }
    }

    /** Chips for a card: category and modification, without repeating the same word. */
    fun badges(item: CommunityItem): List<String> =
        listOfNotNull(categoryLabel(item.category), modificationLabel(item.modification))
            .distinctBy { it.lowercase(Locale.ROOT) }

    /** Which model the PC uses for everyday chat and whether Jarvis system tools are available with it. */
    fun activeSummary(hub: AiHubState?, community: CommunityState?): ActiveSummary {
        val selected = community?.selected
        if (community != null && selected != null) {
            val item = community.models.firstOrNull { it.active && it.tag == selected }
            if (item != null) return communitySummary(item.name, item.level)
            val imp = community.imports.firstOrNull { it.active && it.tag == selected }
            if (imp != null) return communitySummary(imp.name, imp.level)
        }
        val stable = hub?.selected
        if (stable != null) {
            return ActiveSummary(
                hub.nameForTag(stable), true,
                "Active model: ${hub.nameForTag(stable)}. System tools: available",
            )
        }
        return ActiveSummary(null, false, "Active model unknown")
    }

    private fun communitySummary(name: String, level: String): ActiveSummary {
        val tools = level == "tools"
        return ActiveSummary(
            name, tools,
            "Active model: $name (experimental). System tools: ${if (tools) "available" else "chat-only"}",
        )
    }

    /** The text of the "Use this model" confirmation. */
    fun selectConfirmText(item: CommunityItem): String {
        val parts = mutableListOf<String>()
        val by = item.publisher?.let { " by $it" }.orEmpty()
        val base = item.baseName?.let { ", based on $it" }.orEmpty()
        val licence = item.licenseName?.let { ", licence $it" }.orEmpty()
        parts += "${item.name} is an experimental community model$by$base$licence."
        parts += if (item.level == "chat_only" || item.level !in setOf("tools", "standard")) {
            "It starts chat-only. ${Branding.ASSISTANT} tools stay off until you allow them on your PC."
        } else {
            "${Branding.ASSISTANT} tools are allowed for it on your PC (every action is still checked)."
        }
        parts += "Your PC will use it for everyday chat."
        return parts.joinToString(" ")
    }

    /** Whether this phone may make [item] the PC's everyday model. */
    fun canSelect(item: CommunityItem, canManage: Boolean): Boolean =
        item.installed && item.tag != null && !item.active && canManage

    /** "2.1 GB · Q4_K_M" for a card, leaving out what isn't known. */
    fun sizeLine(item: CommunityItem): String? =
        listOfNotNull(AiHubModel.gb(item.downloadGb)?.let { "$it GB" }, item.quantization)
            .takeIf { it.isNotEmpty() }?.joinToString(" · ")

    fun importKindLabel(kind: String?): String? = when (kind) {
        "gguf" -> "GGUF file"
        "ollama" -> "Ollama model"
        "endpoint" -> "Endpoint"
        else -> null
    }

    // ---- Defensive JSON access (JSONObject.optString turns null into "null") ----

    private fun JSONObject.str(key: String): String? = (opt(key) as? String)?.trim()?.takeIf { it.isNotEmpty() }

    private fun JSONObject.num(key: String): Double? = (opt(key) as? Number)?.toDouble()?.takeIf { it.isFinite() }

    private fun JSONArray?.objects(): List<JSONObject> =
        if (this == null) emptyList() else (0 until length()).mapNotNull { opt(it) as? JSONObject }
}
