package com.jarvis.local.companion

import com.jarvis.local.Branding
import org.junit.Assert.*
import org.junit.Test

class NotificationPolicyTest {
    private val now = 1_700_000_000_000L
    private val on = CompanionSettings(enabled = true)
    private fun env(minute: Int = 12 * 60, dnd: Interruption = Interruption.ALL, permitted: Boolean = true, legacy: Boolean = false,
                    recent: (EventCategory, Long) -> Int = { _, _ -> 0 }) =
        PolicyEnv(now, minute, 1, dnd, permitted, legacy, recent)
    private fun st(e: CompanionEvent, read: Boolean = false, notified: Boolean = false) = StoredEvent(e, now, read = read, notified = notified)
    private fun decide(e: CompanionEvent, s: CompanionSettings = on, env: PolicyEnv = env()) = NotificationPolicy.decide(st(e), s, env)

    @Test fun offUntilEnabled() {
        assertEquals(DecisionKind.HOLD, decide(ev("a", priority = EventPriority.IMPORTANT), CompanionSettings()).kind)
    }

    @Test fun channelsByPriority() {
        assertEquals(NotifyChannel.URGENT, decide(ev("a", category = EventCategory.APPROVAL, priority = EventPriority.URGENT)).channel)
        assertEquals(NotifyChannel.URGENT, decide(ev("a", category = EventCategory.SECURITY, priority = EventPriority.URGENT)).channel)
        assertEquals(NotifyChannel.IMPORTANT, decide(ev("a", priority = EventPriority.IMPORTANT)).channel)
        assertEquals(NotifyChannel.UPDATES, decide(ev("a", priority = EventPriority.NORMAL)).channel)
        assertTrue(NotifyChannel.URGENT.importance > NotifyChannel.UPDATES.importance)
        assertNotEquals(NotifyChannel.URGENT.id, NotifyChannel.IMPORTANT.id)
    }

    @Test fun infoNeverNotifiesAndIsMarkedFinal() {
        assertEquals(DecisionKind.SKIP, decide(ev("a", priority = EventPriority.INFO)).kind)
    }

    @Test fun neverRenotifiesOrNotifiesHandled() {
        assertEquals(DecisionKind.SKIP, NotificationPolicy.decide(st(ev("a"), notified = true), on, env()).kind)
        assertEquals(DecisionKind.SKIP, NotificationPolicy.decide(st(ev("a"), read = true), on, env()).kind)
        assertEquals(DecisionKind.SKIP, NotificationPolicy.decide(StoredEvent(ev("a"), now, dismissed = true), on, env()).kind)
        assertEquals(DecisionKind.SKIP, decide(ev("a", expires = now - 1)).kind)
        assertEquals(DecisionKind.HOLD, NotificationPolicy.decide(StoredEvent(ev("a"), now, snoozedUntilMs = now + 5), on, env()).kind)
    }

    @Test fun quietHoursHoldUnlessUserAllowedApprovalsOrReminders() {
        val quiet = on.copy(quietHours = QuietHours(TimeWindow(true, 22 * 60, 7 * 60)))
        val night = env(minute = 23 * 60)
        assertEquals(DecisionKind.HOLD, decide(ev("a", priority = EventPriority.IMPORTANT), quiet, night).kind)
        assertEquals(DecisionKind.HOLD, decide(ev("a", category = EventCategory.APPROVAL, priority = EventPriority.URGENT), quiet, night).kind)
        assertEquals(DecisionKind.HOLD, decide(ev("a", category = EventCategory.REMINDER, priority = EventPriority.IMPORTANT), quiet, night).kind)
        val allowA = quiet.copy(quietHours = quiet.quietHours.copy(allowApprovals = true))
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", category = EventCategory.APPROVAL, priority = EventPriority.URGENT), allowA, night).kind)
        assertEquals(DecisionKind.HOLD, decide(ev("a", category = EventCategory.REMINDER, priority = EventPriority.IMPORTANT), allowA, night).kind)
        val allowR = quiet.copy(quietHours = quiet.quietHours.copy(allowReminders = true))
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", category = EventCategory.REMINDER, priority = EventPriority.IMPORTANT), allowR, night).kind)
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", priority = EventPriority.IMPORTANT), quiet, env(minute = 12 * 60)).kind)  // outside the window
    }

    @Test fun doNotDisturbIsRespected() {
        val approval = ev("a", category = EventCategory.APPROVAL, priority = EventPriority.URGENT)
        assertEquals(DecisionKind.HOLD, decide(approval, env = env(dnd = Interruption.NONE)).kind)
        assertEquals(DecisionKind.HOLD, decide(approval, env = env(dnd = Interruption.ALARMS_ONLY)).kind)
        assertEquals(DecisionKind.HOLD, decide(approval, env = env(dnd = Interruption.PRIORITY)).kind)
        val allowed = on.copy(quietHours = QuietHours(allowApprovals = true))
        assertEquals(DecisionKind.HOLD, decide(approval, allowed, env(dnd = Interruption.NONE)).kind)  // total silence wins even when allowed
        assertEquals(DecisionKind.NOTIFY, decide(approval, allowed, env(dnd = Interruption.PRIORITY)).kind)
        assertEquals(DecisionKind.NOTIFY, decide(approval, env = env(dnd = Interruption.UNKNOWN)).kind)
    }

    @Test fun legacyApprovalNotificationIsNotDuplicated() {
        val approval = ev("a", category = EventCategory.APPROVAL, priority = EventPriority.URGENT)
        assertEquals(DecisionKind.SKIP, decide(approval, env = env(legacy = true)).kind)
        assertEquals(DecisionKind.NOTIFY, decide(approval, env = env(legacy = false)).kind)
    }

    @Test fun mutedAndPermissionAndCategoryFilters() {
        assertEquals(DecisionKind.HOLD, decide(ev("a", priority = EventPriority.IMPORTANT), on.copy(muted = true)).kind)
        assertEquals(DecisionKind.HOLD, decide(ev("a", priority = EventPriority.IMPORTANT), env = env(permitted = false)).kind)
        val onlyDev = on.copy(updateCategories = setOf("dev"))
        assertEquals(DecisionKind.SKIP, decide(ev("a", category = EventCategory.MODEL, priority = EventPriority.IMPORTANT), onlyDev).kind)
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", category = EventCategory.DEV, priority = EventPriority.IMPORTANT), onlyDev).kind)
        // security and approvals can't be filtered out
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", category = EventCategory.SECURITY, priority = EventPriority.URGENT), onlyDev).kind)
        assertEquals(DecisionKind.SKIP, decide(ev("a", origin = "cloud", priority = EventPriority.IMPORTANT)).kind)
    }

    @Test fun rateLimitPerCategory() {
        val limited = env(recent = { c, w -> if (c == EventCategory.TASK) 3 else 0 })
        assertEquals(DecisionKind.HOLD, decide(ev("a", priority = EventPriority.NORMAL), env = limited).kind)
        assertEquals("rate limited", decide(ev("a", priority = EventPriority.NORMAL), env = limited).reason)
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", category = EventCategory.DEV, priority = EventPriority.NORMAL), env = limited).kind)
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", priority = EventPriority.IMPORTANT), env = limited).kind)  // 3 < 6
        val windows = ArrayList<Long>()
        decide(ev("a"), env = env(recent = { _, w -> windows.add(w); 0 }))
        assertEquals(listOf(NotificationPolicy.TEN_MINUTES), windows)
    }

    @Test fun frequencySettingsTightenLimits() {
        val limitedFreq = on.copy(notificationFrequency = NotificationFrequency.LIMITED)
        assertEquals(DecisionKind.HOLD, decide(ev("a"), limitedFreq, env(recent = { _, _ -> 1 })).kind)
        val digest = on.copy(notificationFrequency = NotificationFrequency.DIGEST_ONLY)
        assertEquals("digest only", decide(ev("a", priority = EventPriority.NORMAL), digest).reason)
        assertEquals(DecisionKind.NOTIFY, decide(ev("a", priority = EventPriority.IMPORTANT), digest).kind)
    }

    @Test fun lockScreenIsGenericForPrivateAndSensitive() {
        assertTrue(decide(ev("a", private = true, priority = EventPriority.IMPORTANT)).lockScreenGeneric)
        assertTrue(decide(ev("a", category = EventCategory.APPROVAL, priority = EventPriority.URGENT), env = env(legacy = false)).lockScreenGeneric)
        assertTrue(decide(ev("a", category = EventCategory.PAIRING, priority = EventPriority.IMPORTANT)).lockScreenGeneric)
        assertFalse(decide(ev("a", category = EventCategory.MODEL, priority = EventPriority.IMPORTANT)).lockScreenGeneric)
        val e = ev("a", category = EventCategory.APPROVAL, title = "Allow rm -rf /secret?", body = "password hunter2 in /home/x", private = true)
        val lock = NotificationTemplates.lockScreen(e)
        assertFalse(lock.title.contains("rm")); assertFalse(lock.body.contains("hunter2")); assertFalse(lock.body.contains("secret"))
    }

    @Test fun shadeTextRedactsCodesAndStylesWork() {
        val e = ev("a", title = "Your verification code is 482913", body = "Use 482913 to sign in", group = "mail")
        val r = NotificationTemplates.render(e)
        assertFalse(r.title.contains("482913")); assertFalse(r.body.contains("482913"))
        assertEquals("", NotificationTemplates.render(e, NotificationStyle.MINIMAL).body)
        assertTrue(NotificationTemplates.render(e, NotificationStyle.DETAILED).body.contains("From mail"))
        assertEquals("Approval needed", NotificationTemplates.render(ev("b", category = EventCategory.APPROVAL, title = "")).title)
    }

    @Test fun groupSummaryAndDigestTemplates() {
        val list = (1..3).map { st(ev("t$it", category = EventCategory.TASK)) }
        assertEquals("3 new task updates", NotificationTemplates.groupSummary("g", list).body)
        assertEquals("1 new approval", NotificationTemplates.groupSummary("g", listOf(st(ev("x", category = EventCategory.APPROVAL)))).body)
        val d = NotificationTemplates.digest(list + st(ev("m", category = EventCategory.MODEL)))
        assertTrue(d.body.startsWith("4 updates")); assertTrue(d.body.contains("3 task update"))
    }

    @Test fun summaryRequestSeamIsOnlyASeam() {
        assertNull(SummaryProvider.NONE.summarize(SummaryRequest(SummaryRequest.Kind.DIGEST, listOf(ev("a")), "")))
    }

    // ---------------------------------------------------------------- engine

    private class FakeSink : NotificationSink {
        val posted = ArrayList<Pair<String, Decision>>(); val lock = ArrayList<Rendered>(); val summaries = ArrayList<String>(); val digests = ArrayList<Rendered>()
        val cancelled = ArrayList<String>()
        override fun post(stored: StoredEvent, decision: Decision, shade: Rendered, lockScreen: Rendered, groupKey: String) { posted.add(stored.id to decision); lock.add(lockScreen) }
        override fun postGroupSummary(groupKey: String, summary: Rendered, channel: NotifyChannel) { summaries.add(groupKey + ":" + summary.body) }
        override fun postDigest(summary: Rendered) { digests.add(summary) }
        override fun cancel(eventId: String) { cancelled.add(eventId) }
        override fun cancelAll() {}
    }

    private class Rig(settings: CompanionSettings, minute: Int = 12 * 60, dnd: Interruption = Interruption.ALL) {
        val clock = FakeClock(); val kv = MemoryStore()
        val store = EventStore(MemoryTextFile(), clock); val sink = FakeSink()
        val limiter = RateLimiter(kv, clock)
        var current = settings; var minuteOfDay = minute; var interruption = dnd
        val engine = NotifyEngine(store, { current }, { PolicyEnv(clock.now(), minuteOfDay, 1, interruption, true, false) }, limiter, sink, kv, clock = clock)
    }

    @Test fun engineNotifiesOnceAndNeverAgain() {
        val rig = Rig(on)
        rig.store.ingest(listOf(ev("a", 1, priority = EventPriority.IMPORTANT), ev("b", 2, priority = EventPriority.INFO)))
        val r = rig.engine.run()
        assertEquals(1, r.posted); assertEquals(1, r.skipped); assertEquals(listOf("a"), rig.sink.posted.map { it.first })
        assertEquals(0, rig.engine.run().posted)
        rig.store.ingest(listOf(ev("a2", 3, dedupe = "same", priority = EventPriority.IMPORTANT)))
        rig.engine.run()
        rig.store.ingest(listOf(ev("a3", 4, dedupe = "same", priority = EventPriority.IMPORTANT)))  // same dedupe key as a2
        assertEquals(0, rig.engine.run().posted)
        assertEquals(2, rig.sink.posted.size)
        assertEquals(2, rig.sink.summaries.size)
    }

    @Test fun engineRateLimitsAndFoldsIntoGroupSummary() {
        val rig = Rig(on)
        rig.store.ingest((1..6).map { ev("t$it", it.toLong(), category = EventCategory.TASK, priority = EventPriority.NORMAL, group = "build") })
        val r = rig.engine.run()
        assertEquals(3, r.posted); assertEquals(3, r.held)   // 3 per 10 minutes for ordinary updates
        assertEquals(listOf("build:3 new task updates"), rig.sink.summaries.takeLast(1).map { it })
        assertEquals(0, rig.engine.run().posted)             // still limited
        rig.clock.advance(NotificationPolicy.TEN_MINUTES + 1000)
        assertEquals(3, rig.engine.run().posted)             // held ones go out later, once
        assertEquals(0, rig.engine.run().posted)
    }

    @Test fun engineHoldsDuringQuietHoursThenPostsAfter() {
        val rig = Rig(on.copy(quietHours = QuietHours(TimeWindow(true, 22 * 60, 7 * 60))), minute = 23 * 60)
        rig.store.ingest(listOf(ev("a", 1, priority = EventPriority.IMPORTANT)))
        assertEquals(1, rig.engine.run().held); assertTrue(rig.sink.posted.isEmpty())
        rig.minuteOfDay = 8 * 60
        assertEquals(1, rig.engine.run().posted)
    }

    @Test fun engineDigestOnlyPostsOneDigestAtMostEveryThreeHours() {
        val rig = Rig(on.copy(notificationFrequency = NotificationFrequency.DIGEST_ONLY))
        rig.store.ingest(listOf(ev("a", 1), ev("b", 2)))
        val r = rig.engine.run()
        assertTrue(r.digest); assertEquals(1, rig.sink.digests.size); assertTrue(rig.sink.posted.isEmpty())
        rig.store.ingest(listOf(ev("c", 3)))
        assertFalse(rig.engine.run().digest)                 // too soon: waits in the feed
        rig.clock.advance(NotifyEngine.DIGEST_EVERY_MS + 1)
        assertTrue(rig.engine.run().digest)
    }

    @Test fun engineDoesNothingWhenOff() {
        val rig = Rig(CompanionSettings())
        rig.store.ingest(listOf(ev("a", 1, priority = EventPriority.URGENT, category = EventCategory.SECURITY)))
        assertEquals(NotifyReport(0, 0, 0), rig.engine.run()); assertTrue(rig.sink.posted.isEmpty())
    }

    @Test fun engineGivesLockScreenGenericText() {
        val rig = Rig(on)
        rig.store.ingest(listOf(ev("a", 1, category = EventCategory.SECURITY, priority = EventPriority.URGENT, title = "Login from 1.2.3.4", private = true)))
        rig.engine.run()
        assertEquals(Branding.ASSISTANT, rig.sink.lock.single().title); assertFalse(rig.sink.lock.single().body.contains("1.2.3.4"))
        assertTrue(rig.sink.posted.single().second.lockScreenGeneric)
    }

    @Test fun rateLimiterPersistsAndExpires() {
        val clock = FakeClock(); val kv = MemoryStore()
        val l = RateLimiter(kv, clock); l.record(EventCategory.DEV); l.record(EventCategory.DEV)
        assertEquals(2, RateLimiter(kv, clock).count(EventCategory.DEV, 1000))
        clock.advance(2000); assertEquals(0, l.count(EventCategory.DEV, 1000)); assertEquals(2, l.count(EventCategory.DEV, 5000))
        l.clear(); assertEquals(0, l.count(EventCategory.DEV, 5000))
    }
}
