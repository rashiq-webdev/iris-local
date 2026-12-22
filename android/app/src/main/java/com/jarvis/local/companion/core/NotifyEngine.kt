package com.jarvis.local.companion

import com.jarvis.local.Branding

/** What actually shows notifications. The Android one is [CompanionNotifier]; tests use a fake. */
interface NotificationSink {
    /** [shade] is for the unlocked shade; [lockScreen] is the generic text for the lock screen. */
    fun post(stored: StoredEvent, decision: Decision, shade: Rendered, lockScreen: Rendered, groupKey: String)
    fun postGroupSummary(groupKey: String, summary: Rendered, channel: NotifyChannel)
    fun postDigest(summary: Rendered)
    fun cancel(eventId: String)
    fun cancelAll()
}

data class NotifyReport(val posted: Int, val held: Int, val skipped: Int, val digest: Boolean = false)

/**
 * Applies [NotificationPolicy] to the events waiting in the store and posts what it allows. Never re-notifies an
 * id/dedupe_key (the store's notified flag); a posted event is marked at once. Notifications only open screens
 * (see [CompanionNotifier]): nothing is ever run from an event.
 */
class NotifyEngine(
    private val store: EventStore,
    private val settings: () -> CompanionSettings,
    private val env: () -> PolicyEnv,
    private val limiter: RateLimiter,
    private val sink: NotificationSink,
    private val meta: KeyValueStore,
    private val summaries: SummaryProvider = SummaryProvider.NONE,
    private val clock: Clock = Clock.SYSTEM,
) {
    companion object {
        const val DIGEST_KEY = "companion.lastdigest"
        const val DIGEST_EVERY_MS = 3 * 60 * 60_000L
        fun groupKey(event: CompanionEvent) = event.group.ifEmpty { event.category.id }
    }

    private fun envWithLimits() = env().copy(recentCount = { category, window -> limiter.count(category, window) })

    /** When [run] is worth calling again without any news from the PC (a snooze or quiet hours end), or null. */
    fun nextWakeMs(): Long? = NotifyWake.next(store.all(), settings(), envWithLimits())

    @Synchronized fun run(): NotifyReport {
        val s = settings()
        if (!s.enabled) return NotifyReport(0, 0, 0)
        val withLimits = envWithLimits()
        var posted = 0; var held = 0; var skipped = 0
        val touchedGroups = LinkedHashMap<String, NotifyChannel>()
        val digestCandidates = ArrayList<StoredEvent>()
        for (stored in store.pendingToNotify()) {
            // the rate limit sees what this run already posted
            val decision = NotificationPolicy.decide(stored, s, withLimits)
            when (decision.kind) {
                DecisionKind.NOTIFY -> {
                    val event = stored.event
                    val key = groupKey(event)
                    sink.post(stored, decision, NotificationTemplates.render(event, s.notificationStyle), NotificationTemplates.lockScreen(event), key)
                    limiter.record(event.category)
                    store.markNotified(stored.id)
                    posted++
                    touchedGroups[key] = decision.channel ?: NotifyChannel.UPDATES
                }
                DecisionKind.HOLD -> { held++; if (decision.reason == "digest only") digestCandidates.add(stored) }
                DecisionKind.SKIP -> { store.markNotified(stored.id); skipped++ }
            }
        }
        for ((key, channel) in touchedGroups) {
            val members = store.visible().filter { it.notified && !it.read && groupKey(it.event) == key }
            val text = summaries.summarize(SummaryRequest(SummaryRequest.Kind.GROUP, members.map { it.event }, s.brains[BrainSurface.PROACTIVE_SUMMARIES].orEmpty()))
            sink.postGroupSummary(key, text?.let { Rendered(Branding.ASSISTANT, it.take(240)) } ?: NotificationTemplates.groupSummary(key, members), channel)
        }
        var digest = false
        if (digestCandidates.isNotEmpty() && clock.now() - (meta.get(DIGEST_KEY)?.toLongOrNull() ?: 0L) >= DIGEST_EVERY_MS) {
            sink.postDigest(NotificationTemplates.digest(digestCandidates))
            digestCandidates.forEach { store.markNotified(it.id) }
            meta.put(DIGEST_KEY, clock.now().toString())
            digest = true
        }
        return NotifyReport(posted, held, skipped, digest)
    }

    /** The user read, dismissed or snoozed an event: its notification goes away. */
    fun onHandled(ids: Collection<String>) = ids.forEach { sink.cancel(it) }
}
