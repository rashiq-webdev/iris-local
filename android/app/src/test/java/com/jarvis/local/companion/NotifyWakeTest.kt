package com.jarvis.local.companion

import org.junit.Assert.*
import org.junit.Test

class NotifyWakeTest {
    private val now = 1_700_000_000_000L   // 20 s past a whole minute
    private val minute = 60_000L
    private val on = CompanionSettings(enabled = true)
    private val quiet = on.copy(quietHours = QuietHours(TimeWindow(true, 22 * 60, 7 * 60)))
    private fun env(minuteOfDay: Int = 12 * 60, dnd: Interruption = Interruption.ALL, permitted: Boolean = true, recent: Int = 0) =
        PolicyEnv(now, minuteOfDay, 1, dnd, permitted, false, { _, _ -> recent })
    private fun important(id: String, expires: Long? = null) = ev(id, priority = EventPriority.IMPORTANT, expires = expires)
    private fun snoozed(id: String, until: Long, expires: Long? = null) = StoredEvent(important(id, expires), now, snoozedUntilMs = until)

    @Test fun nothingWaitingMeansNoWake() {
        assertNull(NotifyWake.next(emptyList(), on, env()))
        val done = listOf(StoredEvent(important("a"), now, notified = true), StoredEvent(important("b"), now, read = true),
            snoozed("c", now + 10 * minute).copy(dismissed = true, read = true))
        assertNull(NotifyWake.next(done, on, env()))
    }

    @Test fun earliestSnoozeWins() {
        val events = listOf(snoozed("late", now + 90 * minute), snoozed("soon", now + 30 * minute))
        assertEquals(now + 30 * minute, NotifyWake.next(events, on, env()))
    }

    @Test fun offMeansNoWakeButMutedSnoozesStillReturnToTheFeed() {
        val events = listOf(snoozed("a", now + 30 * minute))
        assertNull(NotifyWake.next(events, on.copy(enabled = false), env()))
        assertEquals(now + 30 * minute, NotifyWake.next(events, on.copy(muted = true), env()))
    }

    @Test fun neverSoonerThanTheFloor() {
        assertEquals(now + NotifyWake.MIN_DELAY_MS, NotifyWake.next(listOf(snoozed("a", now + 5)), on, env()))
        assertEquals(now + NotifyWake.MIN_DELAY_MS, NotifyWake.next(listOf(StoredEvent(important("b"), now)), on, env()))  // due already
    }

    @Test fun anUpdateThatExpiresFirstIsNotWokenFor() {
        assertNull(NotifyWake.next(listOf(snoozed("a", now + 30 * minute, expires = now + 20 * minute)), on, env()))
        assertEquals(now + 30 * minute, NotifyWake.next(listOf(snoozed("a", now + 30 * minute, expires = now + 40 * minute)), on, env()))
    }

    @Test fun quietHoursEndOnTheMinuteAlsoAcrossMidnight() {
        val waiting = listOf(StoredEvent(important("a"), now))
        val start = now - now % minute
        assertEquals(start + 8 * 60 * minute, NotifyWake.next(waiting, quiet, env(23 * 60)))
        assertEquals(start + 30 * minute, NotifyWake.next(waiting, quiet, env(6 * 60 + 30)))
        // bedtime mode usually runs with quiet hours: look again when those end
        assertEquals(start + 8 * 60 * minute, NotifyWake.next(waiting, quiet, env(23 * 60, dnd = Interruption.NONE)))
    }

    @Test fun holdsWithoutAKnownEndPlanNoWake() {
        val waiting = listOf(StoredEvent(important("a"), now))
        assertNull(NotifyWake.next(waiting, on, env(dnd = Interruption.NONE)))
        assertNull(NotifyWake.next(waiting, on, env(recent = 100)))
        assertNull(NotifyWake.next(waiting, quiet.copy(muted = true), env(23 * 60)))
        assertNull(NotifyWake.next(waiting, quiet, env(23 * 60, permitted = false)))
    }

    // ---------------------------------------------------------------- with the engine and the store

    private class Sink : NotificationSink {
        val posted = ArrayList<String>()
        override fun post(stored: StoredEvent, decision: Decision, shade: Rendered, lockScreen: Rendered, groupKey: String) { posted.add(stored.id) }
        override fun postGroupSummary(groupKey: String, summary: Rendered, channel: NotifyChannel) {}
        override fun postDigest(summary: Rendered) {}
        override fun cancel(eventId: String) {}
        override fun cancelAll() {}
    }

    @Test fun snoozedUpdateReturnsOnceWithoutAnySync() {
        val clock = FakeClock(); val kv = MemoryStore(); val sink = Sink()
        val store = EventStore(MemoryTextFile(), clock)
        val engine = NotifyEngine(store, { on }, { PolicyEnv(clock.now(), 12 * 60, 1, Interruption.ALL, true, false) }, RateLimiter(kv, clock), sink, kv, clock = clock)
        store.ingest(listOf(important("a")))
        engine.run(); assertNull(engine.nextWakeMs())
        store.snooze("a", clock.now() + 60 * minute)
        val wake = engine.nextWakeMs()!!
        assertEquals(clock.now() + 60 * minute, wake)
        engine.run(); assertEquals(listOf("a"), sink.posted); assertEquals(0, store.unread.value)
        clock.ms = wake
        store.refresh(); assertEquals(1, store.unread.value)   // the badge comes back too
        engine.run(); assertEquals(listOf("a", "a"), sink.posted)
        assertNull(engine.nextWakeMs())
        engine.run(); assertEquals(2, sink.posted.size)
    }

    @Test fun rateLimitedLeftoversDoNotWakeThePhoneEveryMinute() {
        val clock = FakeClock(); val kv = MemoryStore()
        val store = EventStore(MemoryTextFile(), clock)
        val engine = NotifyEngine(store, { on }, { PolicyEnv(clock.now(), 12 * 60, 1, Interruption.ALL, true, false) }, RateLimiter(kv, clock), Sink(), kv, clock = clock)
        store.ingest((1..6).map { ev("t$it", it.toLong()) })
        assertEquals(3, engine.run().held)
        assertNull(engine.nextWakeMs())
    }
}
