package com.jarvis.local.companion

import com.jarvis.local.Branding
import org.json.JSONArray
import org.json.JSONObject

/** Android's interruption filter (Do Not Disturb), without the Android types so the policy runs on the JVM. */
enum class Interruption { ALL, PRIORITY, ALARMS_ONLY, NONE, UNKNOWN }

/** Channels. Importance values are NotificationManager's: HIGH 4, DEFAULT 3, LOW 2. */
enum class NotifyChannel(val id: String, val title: String, val importance: Int) {
    URGENT("companion_urgent", "${Branding.ASSISTANT} urgent approvals", 4),
    IMPORTANT("companion_important", "${Branding.ASSISTANT} important updates", 3),
    UPDATES("companion_updates", "${Branding.ASSISTANT} updates", 2),
}

enum class DecisionKind { NOTIFY, HOLD, SKIP }

/** [HOLD]: not now (quiet hours, DND, rate limit, digest); it stays in the feed and may notify later.
 *  [SKIP]: never notify this one (feed only). [lockScreenGeneric]: the lock screen shows generic text. */
data class Decision(val kind: DecisionKind, val reason: String, val channel: NotifyChannel? = null,
                    val lockScreenGeneric: Boolean = true)

/** Everything the decision depends on, as plain values. */
data class PolicyEnv(
    val nowMs: Long,
    val minuteOfDay: Int,
    val dayOfWeek: Int,                       // java.time.DayOfWeek value, Monday = 1
    val interruption: Interruption = Interruption.ALL,
    val notificationsPermitted: Boolean = true,
    /** JarvisService already notifies Claude Code / Codex approvals with Allow/Deny: no second notification. */
    val legacyApprovalNotifications: Boolean = true,
    val recentCount: (EventCategory, Long) -> Int = { _, _ -> 0 },   // notifications posted for a category in the last N ms
)

object NotificationPolicy {
    const val TEN_MINUTES = 10 * 60_000L
    const val HOUR = 60 * 60_000L

    /** Categories whose content must never reach the lock screen (besides events marked private). */
    val SENSITIVE_CATEGORIES = setOf(EventCategory.APPROVAL, EventCategory.SECURITY, EventCategory.PAIRING)

    fun channelFor(event: CompanionEvent): NotifyChannel = when {
        event.category == EventCategory.APPROVAL && event.priority.level >= EventPriority.IMPORTANT.level -> NotifyChannel.URGENT
        event.priority == EventPriority.URGENT -> NotifyChannel.URGENT
        event.priority == EventPriority.IMPORTANT -> NotifyChannel.IMPORTANT
        else -> NotifyChannel.UPDATES
    }

    fun lockScreenGeneric(event: CompanionEvent) = event.private || event.category in SENSITIVE_CATEGORIES

    /** (max notifications, per window) for one category. */
    fun limit(priority: EventPriority, frequency: NotificationFrequency): Pair<Int, Long> = when (priority) {
        EventPriority.URGENT -> 20 to HOUR
        EventPriority.IMPORTANT -> (if (frequency == NotificationFrequency.INSTANT) 6 else 3) to TEN_MINUTES
        else -> if (frequency == NotificationFrequency.INSTANT) 3 to TEN_MINUTES else 1 to 3 * TEN_MINUTES
    }

    fun decide(stored: StoredEvent, settings: CompanionSettings, env: PolicyEnv): Decision {
        val event = stored.event
        val generic = lockScreenGeneric(event)
        fun skip(why: String) = Decision(DecisionKind.SKIP, why, null, generic)
        fun hold(why: String) = Decision(DecisionKind.HOLD, why, null, generic)
        if (!settings.enabled) return hold("companion is off")
        if (settings.muted) return hold("assistant muted")
        if (event.origin !in settings.authorizedSources) return skip("source not authorized")
        if (stored.notified) return skip("already notified")
        if (stored.dismissed || stored.read) return skip("already handled")
        if (stored.expired(env.nowMs)) return skip("expired")
        if (stored.snoozed(env.nowMs)) return hold("snoozed")
        // approvals and security always pass the category filter: hiding them would hide a decision waiting for the user
        if (event.category !in SENSITIVE_CATEGORIES && event.category.id !in settings.updateCategories) return skip("category switched off")
        if (event.priority == EventPriority.INFO) return skip("info only")
        if (event.category == EventCategory.APPROVAL && env.legacyApprovalNotifications) return skip("shown by the approval notification")
        if (!env.notificationsPermitted) return hold("notifications not permitted")

        val mayInterrupt = (event.category == EventCategory.APPROVAL && settings.quietHours.allowApprovals) ||
            (event.category == EventCategory.REMINDER && settings.quietHours.allowReminders)
        when (env.interruption) {
            Interruption.NONE, Interruption.ALARMS_ONLY -> return hold("do not disturb")
            Interruption.PRIORITY -> if (!mayInterrupt) return hold("do not disturb (priority only)")
            else -> {}
        }
        if (settings.quietHours.window.contains(env.minuteOfDay) && !mayInterrupt) return hold("quiet hours")

        if (settings.notificationFrequency == NotificationFrequency.DIGEST_ONLY && event.priority.level < EventPriority.IMPORTANT.level) {
            return hold("digest only")
        }
        val (max, window) = limit(event.priority, settings.notificationFrequency)
        if (env.recentCount(event.category, window) >= max) return hold("rate limited")
        return Decision(DecisionKind.NOTIFY, "ok", channelFor(event), generic)
    }

    /** Local minute of day / day of week helpers for the caller (kept here so tests share the conversion). */
    fun minuteOfDay(nowMs: Long, zone: java.time.ZoneId = java.time.ZoneId.systemDefault()): Int =
        java.time.Instant.ofEpochMilli(nowMs).atZone(zone).let { it.hour * 60 + it.minute }

    fun dayOfWeek(nowMs: Long, zone: java.time.ZoneId = java.time.ZoneId.systemDefault()): Int =
        java.time.Instant.ofEpochMilli(nowMs).atZone(zone).dayOfWeek.value
}

/** Notifications posted per category recently (persisted, so a process restart can't cause a burst). */
class RateLimiter(private val store: KeyValueStore, private val clock: Clock = Clock.SYSTEM) {
    companion object { const val KEY = "companion.ratelimit"; const val KEEP_MS = 60 * 60_000L }

    @Synchronized private fun load(): MutableMap<String, MutableList<Long>> {
        val out = HashMap<String, MutableList<Long>>()
        try {
            val json = JSONObject(store.get(KEY) ?: return out)
            json.keys().forEach { k -> json.optJSONArray(k)?.let { a -> out[k] = (0 until a.length()).map { a.optLong(it) }.toMutableList() } }
        } catch (_: Exception) { out.clear() }
        return out
    }

    @Synchronized fun record(category: EventCategory) {
        val all = load()
        val cutoff = clock.now() - KEEP_MS
        all.values.forEach { list -> list.removeAll { it < cutoff } }
        all.getOrPut(category.id) { ArrayList() }.add(clock.now())
        store.put(KEY, JSONObject().also { o -> all.forEach { (k, v) -> o.put(k, JSONArray(v)) } }.toString())
    }

    @Synchronized fun count(category: EventCategory, windowMs: Long): Int {
        val cutoff = clock.now() - windowMs
        return load()[category.id]?.count { it >= cutoff } ?: 0
    }

    fun clear() = store.put(KEY, null)
}

// ------------------------------------------------------------------------------------------------ templates

data class Rendered(val title: String, val body: String)

/** Fixed wording for simple events: no model involved. */
object NotificationTemplates {
    fun defaultTitle(category: EventCategory) = when (category) {
        EventCategory.DEV -> "Developer update"
        EventCategory.APPROVAL -> "Approval needed"
        EventCategory.TASK -> "Task update"
        EventCategory.REMINDER -> "Reminder"
        EventCategory.PC_HEALTH -> "PC health"
        EventCategory.PC_LINK -> "PC connection"
        EventCategory.MODEL -> "Model update"
        EventCategory.TRANSFER -> "File transfer"
        EventCategory.PAIRING -> "Device pairing"
        EventCategory.SECURITY -> "Security alert"
        EventCategory.BRIEFING -> "Briefing"
        EventCategory.CUSTOM -> "${Branding.ASSISTANT} update"
    }

    /** Title and text for the notification shade (unlocked). One-time codes are hidden (NotifyRedact). */
    fun render(event: CompanionEvent, style: NotificationStyle = NotificationStyle.BALANCED): Rendered {
        val title = com.jarvis.local.NotifyRedact.redact(event.title.ifBlank { defaultTitle(event.category) })
        val body = com.jarvis.local.NotifyRedact.redact(event.body)
        return when (style) {
            NotificationStyle.MINIMAL -> Rendered(title, "")
            NotificationStyle.BALANCED -> Rendered(title, body)
            NotificationStyle.DETAILED -> Rendered(title, listOf(body, event.group.takeIf { it.isNotBlank() }?.let { "From $it" }).filterNotNull().filter { it.isNotBlank() }.joinToString("\n"))
        }
    }

    /** What the lock screen shows for a sensitive or private event: no title, no body, no names. */
    fun lockScreen(event: CompanionEvent): Rendered = Rendered(Branding.ASSISTANT, when (event.category) {
        EventCategory.APPROVAL -> "An approval is waiting"
        EventCategory.SECURITY -> "A security alert is waiting"
        EventCategory.PAIRING -> "A device is waiting to pair"
        else -> if (event.priority == EventPriority.URGENT) "An urgent update is waiting" else "A new update is waiting"
    })

    fun groupSummary(key: String, events: List<StoredEvent>): Rendered {
        val n = events.size
        val category = events.firstOrNull()?.event?.category
        val noun = when (category) {
            EventCategory.APPROVAL -> if (n == 1) "approval" else "approvals"
            EventCategory.TASK -> if (n == 1) "task update" else "task updates"
            else -> if (n == 1) "update" else "updates"
        }
        return Rendered(Branding.ASSISTANT, "$n new $noun")
    }

    fun digest(events: List<StoredEvent>): Rendered {
        val byCategory = events.groupingBy { it.event.category }.eachCount()
        val parts = byCategory.entries.sortedByDescending { it.value }.take(3).map { "${it.value} ${defaultTitle(it.key).lowercase()}" }
        return Rendered("${Branding.ASSISTANT} digest", "${events.size} updates: ${parts.joinToString(", ")}")
    }
}

// ------------------------------------------------------------------------------------------------ summary seam

/** Later, a local model may write friendlier summaries. NOTHING here calls a model: this is only the seam. */
data class SummaryRequest(val kind: Kind, val events: List<CompanionEvent>, val brain: String, val maxChars: Int = 240) {
    enum class Kind { GROUP, DIGEST, DAILY_BRIEFING }
}

fun interface SummaryProvider {
    /** A summary, or null to use the deterministic template. */
    fun summarize(request: SummaryRequest): String?

    companion object { val NONE = SummaryProvider { null } }
}
