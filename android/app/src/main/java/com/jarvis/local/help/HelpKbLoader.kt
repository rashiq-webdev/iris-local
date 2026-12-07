package com.jarvis.local.help

import android.content.Context

/**
 * Loads the bundled knowledge base (the JSON files in assets/help/kb, copied from the repository's help/kb by the `syncHelpKb`
 * Gradle task at build time) and builds the search index once. Works fully offline; no network, no model.
 */
object HelpKbLoader {
    private const val DIR = "help/kb"
    private const val MANIFEST = "manifest.json"
    private const val TOURS = "tours.json"  // desktop guided tours: not an article file (as in help_kb.py)
    @Volatile private var cached: HelpSearchIndex? = null

    /** Builds the index; call from a background thread (about 300 KB of JSON). */
    fun load(context: Context): HelpSearchIndex = cached ?: synchronized(this) {
        cached ?: build(context).also { cached = it }
    }

    private fun build(context: Context): HelpSearchIndex {
        val assets = context.applicationContext.assets
        fun read(name: String): String? = try {
            assets.open("$DIR/$name").use { stream ->
                val bytes = stream.readNBytes(HelpLimits.MAX_FILE_BYTES + 1)
                if (bytes.size > HelpLimits.MAX_FILE_BYTES) null else String(bytes, Charsets.UTF_8)
            }
        } catch (e: java.io.IOException) { null }
        val names = (assets.list(DIR) ?: emptyArray()).filter { it.endsWith(".json") && it != MANIFEST && it != TOURS }.sorted()
        return HelpSearchIndex(HelpKb.build(names.mapNotNull(::read), read(MANIFEST)))
    }
}
