package com.jarvis.local.companion

import org.json.JSONArray
import org.json.JSONObject

enum class EventCategory(val id: String) {
    DEV("dev"), APPROVAL("approval"), TASK("task"), REMINDER("reminder"), PC_HEALTH("pc_health"), PC_LINK("pc_link"),
    MODEL("model"), TRANSFER("transfer"), PAIRING("pairing"), SECURITY("security"), BRIEFING("briefing"), CUSTOM("custom");

    companion object {
        fun fromId(id: String?) = entries.firstOrNull { it.id == id } ?: CUSTOM
    }
}

enum class EventPriority(val level: Int) {
    INFO(0), NORMAL(1), IMPORTANT(2), URGENT(3);

    companion object {
        fun fromLevel(level: Int) = entries.firstOrNull { it.level == level.coerceIn(0, 3) } ?: NORMAL
    }
}

/** A button on an event. [target] is a FeatureRegistry feature id: it opens that feature, it never runs anything. */
data class EventAction(val id: String, val label: String, val target: String)

/** One event from the PC (the shared contract). */
data class CompanionEvent(
    val id: String,
    val seq: Long,
    val timeMs: Long,
    val category: EventCategory,
    val priority: EventPriority,
    val title: String,
    val body: String,
    val origin: String = "pc",
    val device: String = "",       // "" = every authorized device, else one device id
    val expiresMs: Long? = null,
    val actions: List<EventAction> = emptyList(),
    val dedupeKey: String = "",
    val group: String = "",
    val private: Boolean = false,
) {
    fun toJson(): JSONObject = JSONObject().put("id", id).put("seq", seq).put("time", Iso.format(timeMs))
        .put("category", category.id).put("priority", priority.level).put("title", title).put("body", body)
        .put("origin", origin).put("device", device).put("expires", expiresMs?.let { Iso.format(it) } ?: JSONObject.NULL)
        .put("actions", JSONArray(actions.map { JSONObject().put("id", it.id).put("label", it.label).put("target", it.target) }))
        .put("dedupe_key", dedupeKey).put("group", group).put("private", private)

    companion object {
        const val MAX_TITLE = 80
        const val MAX_BODY = 240
        const val MAX_ACTIONS = 3

        /** Null when the JSON has no usable id. Lengths are clamped; unknown categories become "custom". */
        fun fromJson(json: JSONObject, fallbackTimeMs: Long = 0L): CompanionEvent? {
            val id = json.optString("id").trim().take(120)
            if (id.isEmpty()) return null
            val actions = json.optJSONArray("actions")?.let { a ->
                (0 until a.length()).mapNotNull { a.optJSONObject(it) }.mapNotNull { o ->
                    val target = o.optString("target")
                    val label = o.optString("label").trim().take(30)
                    // an action must open a known feature: anything else (a command, a URL) is dropped
                    if (label.isEmpty() || FeatureRegistry.alertTarget(target) == null) null else EventAction(o.optString("id").take(40), label, target)
                }.take(MAX_ACTIONS)
            } ?: emptyList()
            return CompanionEvent(
                id = id, seq = json.optLong("seq", 0L), timeMs = Iso.parse(json.optString("time")) ?: fallbackTimeMs,
                category = EventCategory.fromId(json.optString("category")),
                priority = EventPriority.fromLevel(json.optInt("priority", 1)),
                title = json.optString("title").trim().take(MAX_TITLE), body = json.optString("body").trim().take(MAX_BODY),
                origin = json.optString("origin", "pc").ifEmpty { "pc" }.take(20), device = json.optString("device", "").take(80),
                expiresMs = if (json.isNull("expires")) null else Iso.parse(json.optString("expires")),
                actions = actions, dedupeKey = json.optString("dedupe_key").take(120), group = json.optString("group").take(80),
                private = json.optBoolean("private", false),
            )
        }
    }
}

/** An event with this phone's own state: read, snoozed, dismissed, whether a notification was already shown. */
data class StoredEvent(
    val event: CompanionEvent,
    val receivedMs: Long,
    val read: Boolean = false,
    val dismissed: Boolean = false,
    val snoozedUntilMs: Long = 0L,
    val notified: Boolean = false,
) {
    val id get() = event.id
    fun expired(now: Long) = event.expiresMs?.let { it <= now } ?: false
    fun snoozed(now: Long) = snoozedUntilMs > now
    /** Shown in the feed: not dismissed, not expired, not snoozed. */
    fun visible(now: Long) = !dismissed && !expired(now) && !snoozed(now)

    fun toJson(): JSONObject = JSONObject().put("event", event.toJson()).put("received", receivedMs).put("read", read)
        .put("dismissed", dismissed).put("snoozed_until", snoozedUntilMs).put("notified", notified)

    companion object {
        fun fromJson(json: JSONObject): StoredEvent? {
            val event = CompanionEvent.fromJson(json.optJSONObject("event") ?: return null) ?: return null
            return StoredEvent(event, json.optLong("received"), json.optBoolean("read"), json.optBoolean("dismissed"),
                json.optLong("snoozed_until"), json.optBoolean("notified"))
        }
    }
}

data class EventGroup(val key: String, val events: List<StoredEvent>) {
    val unread get() = events.count { !it.read }
}
