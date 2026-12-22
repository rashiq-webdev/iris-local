package com.jarvis.local.companion

import org.junit.Assert.*
import org.junit.Test

class EventSyncTest {
    private val clock = FakeClock()
    private val store = EventStore(MemoryTextFile(), clock)
    private val queueFile = MemoryTextFile()
    private val queue = OfflineQueue(queueFile)
    private val api = FakeApi()
    private val sync = EventSync(store, queue, api, clock, RetryPolicy(1000, 60_000) { 0.0 }, pageSize = 2, maxPages = 3)

    private fun page(vararg events: CompanionEvent, cursor: Long = events.maxOfOrNull { it.seq } ?: 0, more: Boolean = false, enabled: Boolean = true) =
        FetchOutcome.Page(enabled, events.toList(), cursor, more, null)

    @Test fun pullsPagesWithCursor() {
        api.pages.add(page(ev("a", 1), ev("b", 2), more = true)); api.pages.add(page(ev("c", 3)))
        val r = sync.sync() as SyncResult.Ok
        assertEquals(listOf(0L, 2L), api.fetches); assertEquals(2, r.pages); assertEquals(3, r.added.size); assertEquals(3L, store.cursor())
        sync.sync(); assertEquals(3L, api.fetches.last())  // next run starts at the cursor
    }

    @Test fun reconnectDuplicatesAreNotNew() {
        api.pages.add(page(ev("a", 1), ev("b", 2)))
        sync.sync()
        api.pages.add(page(ev("b", 2), ev("c", 3), cursor = 3))
        val r = sync.sync() as SyncResult.Ok
        assertEquals(listOf("c"), r.added.map { it.id })
    }

    @Test fun serverCursorRestartReReadsFromZero() {
        api.pages.add(page(ev("a", 50), cursor = 50)); sync.sync()
        api.pages.add(page(cursor = 3)); api.pages.add(page(ev("n", 1), ev("m", 2), cursor = 2))
        val r = sync.sync() as SyncResult.Ok
        assertEquals(listOf(50L, 0L), api.fetches.takeLast(2)); assertEquals(2, r.added.size); assertEquals(2L, store.cursor())
    }

    @Test fun emptyPageWithMoreDoesNotLoopForever() {
        repeat(10) { api.pages.add(page(cursor = 0, more = true)) }
        sync.sync(); assertEquals(1, api.fetches.size)
    }

    @Test fun pagesAreBounded() {
        repeat(10) { i -> api.pages.add(page(ev("e$i", i + 1L), more = true)) }
        sync.sync(); assertEquals(3, api.fetches.size)
    }

    @Test fun disabledPcStoresNothing() {
        store.ingest(listOf(ev("old", 1)))
        api.pages.add(page(ev("a", 1), enabled = false))
        assertEquals(SyncResult.Disabled, sync.sync())
        assertTrue(store.all().isEmpty()); assertEquals(false, store.pcEnabled())
    }

    @Test fun failureBacksOffThenRecovers() {
        api.pages.add(FetchOutcome.Failure())
        val f = sync.sync() as SyncResult.Failed
        assertEquals(clock.now() + 1000, f.retryAtMs)
        assertTrue(sync.sync() is SyncResult.Skipped)          // too soon
        clock.advance(500); assertTrue(sync.sync() is SyncResult.Skipped)
        api.pages.add(FetchOutcome.Failure()); clock.advance(600)
        val f2 = sync.sync() as SyncResult.Failed; assertEquals(clock.now() + 2000, f2.retryAtMs)  // doubled
        clock.advance(2001); api.pages.add(page(ev("a", 1)))
        assertTrue(sync.sync() is SyncResult.Ok); assertEquals(0, sync.failureCount())
        api.pages.add(FetchOutcome.Failure()); sync.sync()
        assertEquals(1, sync.failureCount())  // reset after success
    }

    @Test fun forceIgnoresBackoff() {
        api.pages.add(FetchOutcome.Failure()); sync.sync()
        api.pages.add(page(ev("a", 1)))
        assertTrue(sync.sync(force = true) is SyncResult.Ok)
    }

    @Test fun backoffIsCapped() {
        val p = RetryPolicy(1000, 8000) { 1.0 }
        assertEquals(1200, p.delayAfter(1)); assertEquals(8000, p.delayAfter(10)); assertEquals(8000, p.delayAfter(100))
    }

    @Test fun storedUpdatesMayStillNotifyWhenThePcIsOff() {
        api.pages.add(FetchOutcome.Failure())
        assertTrue(sync.sync().mayNotify); assertTrue(sync.sync().mayNotify)   // failed, then skipped by the backoff
        assertFalse(SyncResult.Disabled.mayNotify); assertFalse(SyncResult.Revoked.mayNotify)
    }

    @Test fun nonRetryableFailureWaitsLong() {
        api.pages.add(FetchOutcome.Failure(retryable = false))
        val f = sync.sync() as SyncResult.Failed
        assertEquals(clock.now() + 60_000, f.retryAtMs)
    }

    @Test fun revokedWipesEverything() {
        store.bindOwner("o"); store.ingest(listOf(ev("a", 1))); sync.markRead(listOf("a"))
        api.pages.add(FetchOutcome.Failure(retryable = false, revoked = true))
        assertEquals(SyncResult.Revoked, sync.sync())
        assertTrue(store.all().isEmpty()); assertEquals(0, queue.size())
    }

    @Test fun offlineQueueKeepsActionsUntilDelivered() {
        store.ingest(listOf(ev("a", 1), ev("b", 2), ev("c", 3)))
        api.sendResult = SendOutcome.RETRY
        sync.markRead(listOf("a")); sync.markRead(listOf("b")); sync.dismiss(listOf("c")); sync.snooze("a", clock.now() + 5000)
        assertEquals(3, queue.size())  // reads merged
        assertEquals(listOf("a", "b"), queue.pending().first().ids)
        api.pages.add(page(ev("d", 4)))
        val r = sync.sync()
        assertTrue(r is SyncResult.Failed)                       // queue blocked: reported, events still ingested
        assertNotNull(store.get("d")); assertEquals(3, queue.size()); assertTrue(api.sent.isEmpty())
        clock.advance(10 * 60_000); api.sendResult = SendOutcome.OK
        val ok = sync.sync() as SyncResult.Ok
        assertEquals(3, ok.sentOps); assertEquals(0, queue.size())
        assertEquals(listOf(OpType.READ, OpType.DISMISS, OpType.SNOOZE), api.sent.map { it.type })
        assertNull(queueFile.read())
    }

    @Test fun queueSurvivesRestartAndDropsRejected() {
        val q1 = OfflineQueue(queueFile); q1.add(QueuedOp(OpType.READ, listOf("a"))); q1.add(QueuedOp(OpType.SNOOZE, listOf("a"), 123))
        val q2 = OfflineQueue(queueFile); assertEquals(2, q2.size())
        api.sendResult = SendOutcome.REJECTED
        // rejected ops are dropped but the loop must not spin: sendResult REJECTED never appends to sent
        val res = q2.flush(api); assertEquals(2, res.sent); assertFalse(res.blocked); assertEquals(0, q2.size())
    }

    @Test fun queueIsBoundedAndSnoozeReplaces() {
        val q = OfflineQueue(MemoryTextFile(), max = 3)
        q.add(QueuedOp(OpType.SNOOZE, listOf("a"), 1)); q.add(QueuedOp(OpType.SNOOZE, listOf("a"), 2))
        assertEquals(1, q.size()); assertEquals(2L, q.pending().first().untilMs)
        for (i in 1..6) { q.add(QueuedOp(OpType.SNOOZE, listOf("x$i"), i.toLong())) }
        assertEquals(3, q.size())
    }

    @Test fun requestBodiesMatchTheContract() {
        assertEquals("""{"ids":["a","b"]}""", PcEventApi.body(QueuedOp(OpType.READ, listOf("a", "b"))).toString())
        val snooze = PcEventApi.body(QueuedOp(OpType.SNOOZE, listOf("a"), 0)).toString()
        assertTrue(snooze.contains("\"id\":\"a\"") && snooze.contains("1970-01-01T00:00:00Z"))
        assertEquals(SendOutcome.OK, PcEventApi.outcome(200)); assertEquals(SendOutcome.RETRY, PcEventApi.outcome(503))
        assertEquals(SendOutcome.REJECTED, PcEventApi.outcome(400))
    }

    @Test fun parsesPcReplies() {
        val ok = PcEventApi.parsePage(200, """{"enabled":true,"events":[{"id":"a","seq":4,"title":"T"},{"nope":1}],"cursor":4,"more":true,"now":"2026-12-06T10:00:00Z","device":"d1"}""") as FetchOutcome.Page
        assertTrue(ok.enabled); assertEquals(1, ok.events.size); assertEquals(4L, ok.cursor); assertTrue(ok.more); assertEquals("d1", ok.deviceId)
        assertFalse((PcEventApi.parsePage(404, "") as FetchOutcome.Page).enabled)
        assertTrue((PcEventApi.parsePage(401, "") as FetchOutcome.Failure).revoked)
        assertFalse((PcEventApi.parsePage(403, "") as FetchOutcome.Failure).retryable)
        assertTrue((PcEventApi.parsePage(502, "") as FetchOutcome.Failure).retryable)
        assertTrue(PcEventApi.parsePage(200, "<html>") is FetchOutcome.Failure)
    }

    @Test fun learnsDeviceIdFromPc() {
        api.pages.add(FetchOutcome.Page(true, listOf(ev("a", 1, device = "me"), ev("b", 2, device = "you")), 2, false, null, deviceId = "me"))
        // the first page is ingested before the id is stored only if the store learned it earlier; learn first, then filter
        sync.sync()
        api.pages.add(page(ev("c", 3, device = "you"), ev("d", 4, device = "me")))
        val r = sync.sync() as SyncResult.Ok
        assertEquals(listOf("d"), r.added.map { it.id })
    }
}
