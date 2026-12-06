package com.jarvis.local.companion

import org.json.JSONArray
import org.json.JSONObject

/** The user's own view of the registry: favorites, custom order, recents (persisted), categories and search. */
class FeatureLibrary(private val store: KeyValueStore, private val registry: List<Feature> = FeatureRegistry.ALL) {
    companion object {
        private const val KEY = "companion.features"
        const val MAX_RECENTS = 8
    }

    private data class State(val favorites: List<String>, val order: List<String>, val recents: List<String>)

    private val ids = registry.map { it.id }.toSet()
    private val byId = registry.associateBy { it.id }
    @Synchronized private fun load(): State {
        val json = try { store.get(KEY)?.let { JSONObject(it) } } catch (_: Exception) { null } ?: return State(emptyList(), emptyList(), emptyList())
        fun list(name: String) = json.optJSONArray(name)?.let { a -> (0 until a.length()).map { a.optString(it) } }
            ?.filter { it in ids }?.distinct() ?: emptyList()
        return State(list("favorites"), list("order"), list("recents"))
    }

    @Synchronized private fun save(state: State) {
        store.put(KEY, JSONObject().put("favorites", JSONArray(state.favorites)).put("order", JSONArray(state.order))
            .put("recents", JSONArray(state.recents)).toString())
    }

    fun favorites(): List<Feature> = load().favorites.mapNotNull { byId[it] }
    fun isFavorite(id: String) = id in load().favorites

    @Synchronized fun setFavorite(id: String, favorite: Boolean) {
        if (id !in ids) return
        val state = load()
        val next = if (favorite) (state.favorites - id) + id else state.favorites - id
        save(state.copy(favorites = next))
    }

    @Synchronized fun toggleFavorite(id: String): Boolean {
        val now = !isFavorite(id)
        setFavorite(id, now)
        return now
    }

    /** The user's own ordering of the favorites; ids not listed keep their place after the listed ones. */
    @Synchronized fun setOrder(order: List<String>) {
        save(load().copy(order = order.filter { it in ids }.distinct()))
    }

    /** All features of a category (or all), in the user's custom order first, then registry order. */
    fun ordered(category: FeatureCategory? = null): List<Feature> {
        val order = load().order
        val pool = registry.filter { category == null || it.category == category }
        val rank = order.withIndex().associate { it.value to it.index }
        return pool.sortedBy { rank[it.id] ?: (order.size + registry.indexOf(it)) }
    }

    fun byCategory(): Map<FeatureCategory, List<Feature>> = FeatureCategory.entries.associateWith { ordered(it) }

    @Synchronized fun recordUse(id: String) {
        if (id !in ids) return
        val state = load()
        save(state.copy(recents = (listOf(id) + state.recents.filter { it != id }).take(MAX_RECENTS)))
    }

    fun recents(): List<Feature> = load().recents.mapNotNull { byId[it] }

    @Synchronized fun clear() = store.put(KEY, null)

    /** Features matching every word of the query (title, summary, keywords, category); best matches first. */
    fun search(query: String): List<Feature> {
        val words = query.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }
        if (words.isEmpty()) return emptyList()
        return registry.mapNotNull { feature ->
            val title = feature.title.lowercase()
            val other = (listOf(feature.summary, feature.category.label) + feature.keywords).joinToString(" ").lowercase()
            var score = 0
            for (word in words) {
                score += when {
                    title.startsWith(word) -> 4
                    title.contains(word) -> 3
                    other.contains(word) -> 1
                    else -> return@mapNotNull null
                }
            }
            if (isFavorite(feature.id)) score += 1
            feature to score
        }.sortedWith(compareByDescending<Pair<Feature, Int>> { it.second }.thenBy { registry.indexOf(it.first) }).map { it.first }
    }
}
