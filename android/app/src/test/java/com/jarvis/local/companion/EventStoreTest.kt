package com.jarvis.local.companion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class EventStoreTest {
    private val clock = FakeClock()
    private val file = MemoryTextFile()
    private fun store(max: Int = 200) = EventStore(file, clock, max)

    @Test fun contractJsonParsesAndClamps() {
        val json = JSONObject("""{"id":"e1","seq":7,"time":"2026-12-06T10:00:00Z","category":"approval","priority":3,
            "title":"${"t".repeat(200)}","body":"${"b".repeat(500)}","origin":"pc","device":"","expires":"2026-12-06T11:00:00+05:30",
            "actions":[{"id":"a","label":"Review","target":"developer_approvals"},{"id":"b","label":"Run","target":"rm -rf /"},
            {"id":"c","label":"","target":"ask_jarvis"}],"dedupe_key":"k","group":"g","private":true}""")
        val e = CompanionEvent.fromJson(json)!!
        assertEquals(EventCategory.APPROVAL, e.category); assertEquals(EventPriority.URGENT, e.priority)
        assertEquals(80, e.title.length); assertEquals(240, e.body.length); assertTrue(e.private)
        assertEquals(listOf("developer_approvals"), e.actions.map { it.target })  // commands and blank labels dropped
        assertEquals(java.time.OffsetDateTime.parse("2026-12-06T11:00:00+05:30").toInstant().toEpochMilli(), e.expiresMs)
        assertNull(CompanionEvent.fromJson(JSONObject("""{"title":"x"}""")))
        assertEquals(EventCategory.CUSTOM, CompanionEvent.fromJson(JSONObject("""{"id":"z","category":"weird"}"""))!!.category)
        assertNull(CompanionEvent.fromJson(JSONObject("""{"id":"z","expires":null}"""))!!.expiresMs)
        // round trip
        assertEquals(e, CompanionEvent.fromJson(e.toJson()))
    }

    @Test fun dedupeById() {
        val s = store()
        val r = s.ingest(listOf(ev("a", 1), ev("a", 2), ev("b", 3)))
        assertEquals(2, r.added.size); assertEquals(1, r.duplicates); assertEquals(2, s.all().size)
        assertEquals(0, s.ingest(listOf(ev("a", 4))).added.size)
    }

    @Test fun dedupeByKeyUpdatesTextButNeverRenotifies() {
        val s = store()
        s.ingest(listOf(ev("a", 1, dedupe = "task:1", title = "Running")))
        s.markNotified("a")
        val r = s.ingest(listOf(ev("b", 2, dedupe = "task:1", title = "Finished")))
        assertTrue(r.added.isEmpty()); assertEquals(1, r.duplicates)
        assertEquals(1, s.all().size); assertEquals("Finished", s.get("a")!!.event.title); assertTrue(s.get("a")!!.notified)
        assertTrue(s.pendingToNotify().isEmpty())
    }

    @Test fun dismissedStaysAsTombstoneSoReconnectDoesNotResurrect() {
        val s = store()
        s.ingest(listOf(ev("a", 1))); s.dismiss(listOf("a"))
        assertTrue(s.visible().isEmpty())
        s.ingest(listOf(ev("a", 1)))
        assertTrue(s.visible().isEmpty()); assertEquals(0, s.unreadCount())
    }

    @Test fun expiredAreRejectedAndPurged() {
        val s = store()
        assertEquals(1, s.ingest(listOf(ev("old", 1, expires = clock.now() - 1))).rejected)
        s.ingest(listOf(ev("soon", 2, expires = clock.now() + 1000), ev("keep", 3)))
        assertEquals(2, s.visible().size)
        clock.advance(2000)
        assertEquals(1, s.visible().size)  // hidden even before purge
        assertEquals(1, s.purgeExpired()); assertNull(s.get("soon")); assertEquals(1, s.all().size)
    }

    @Test fun readUnreadAndMarkAll() {
        val s = store()
        s.ingest(listOf(ev("a", 1), ev("b", 2), ev("c", 3)))
        assertEquals(3, s.unreadCount()); assertEquals(3, s.unread.value)
        s.markRead(listOf("a")); assertEquals(2, s.unread.value)
        assertEquals(2, s.markAllRead()); assertEquals(0, s.unread.value); assertEquals(3, s.visible().size)
    }

    @Test fun snoozeHidesThenReturnsAndMayNotifyOnce() {
        val s = store()
        s.ingest(listOf(ev("a", 1))); s.markNotified("a")
        assertTrue(s.snooze("a", clock.now() + 60_000))
        assertTrue(s.visible().isEmpty()); assertEquals(0, s.unreadCount()); assertTrue(s.pendingToNotify().isEmpty())
        clock.advance(61_000)
        assertEquals(1, s.visible().size)
        assertEquals(listOf("a"), s.pendingToNotify().map { it.id })  // due: the user asked to be reminded
        assertFalse(s.snooze("missing", clock.now() + 1))
    }

    @Test fun snoozeIsBounded() {
        val s = store(); s.ingest(listOf(ev("a", 1)))
        s.snooze("a", clock.now() + 365L * 24 * 3600 * 1000)
        assertEquals(clock.now() + EventStore.MAX_SNOOZE_MS, s.get("a")!!.snoozedUntilMs)
    }

    @Test fun groupingByGroupOrCategory() {
        val s = store()
        s.ingest(listOf(ev("a", 1, group = "claude", time = 5), ev("b", 2, group = "claude", time = 6), ev("c", 3, category = EventCategory.MODEL, time = 7)))
        s.markRead(listOf("c"))
        val groups = s.grouped()
        assertEquals(listOf("claude", "model"), groups.map { it.key })  // unread groups first
        assertEquals(2, groups[0].events.size); assertEquals(2, groups[0].unread)
        assertEquals("b", groups[0].events.first().id)  // newest first
    }

    @Test fun boundedSizeDropsDismissedThenReadThenOldest() {
        val s = store(max = 4)
        s.ingest((1..4).map { ev("e$it", it.toLong(), time = it.toLong()) })
        s.markRead(listOf("e3")); s.dismiss(listOf("e4"))
        s.ingest(listOf(ev("e5", 5, time = 5)))
        assertNull(s.get("e4")); assertNotNull(s.get("e3"))
        s.ingest(listOf(ev("e6", 6, time = 6)))
        assertNull(s.get("e3")); assertEquals(4, s.all().size)
        s.ingest(listOf(ev("e7", 7, time = 7))); assertNull(s.get("e1"))  // then the oldest
    }

    @Test fun perDeviceAndSourceFilter() {
        val s = EventStore(file, clock, 200, allowedOrigins = { setOf("pc") })
        // device not known yet: the PC already filtered by who is asking
        assertEquals(1, s.ingest(listOf(ev("x", 1, device = "other"))).added.size)
        s.setDeviceId("me")
        val r = s.ingest(listOf(ev("a", 2, device = "me"), ev("b", 3, device = "other"), ev("c", 4, device = ""), ev("d", 5, origin = "cloud")))
        assertEquals(listOf("a", "c"), r.added.map { it.id }); assertEquals(2, r.rejected)
        assertEquals(5L, s.cursor())  // rejected events still advance the cursor
    }

    @Test fun ownerChangeWipesEvents() {
        val s = store(); s.bindOwner("pc1"); s.ingest(listOf(ev("a", 1)))
        s.bindOwner("pc1"); assertEquals(1, s.all().size)
        s.bindOwner("pc2"); assertTrue(s.all().isEmpty()); assertEquals(0L, s.cursor())
    }

    @Test fun disabledPcStoresNothingAndClears() {
        val s = store(); s.ingest(listOf(ev("a", 1)))
        s.setPcEnabled(false)
        assertTrue(s.all().isEmpty()); assertEquals(0, s.unread.value)
        assertEquals(1, s.ingest(listOf(ev("b", 2))).rejected); assertTrue(s.all().isEmpty())
        s.setPcEnabled(true); assertEquals(1, s.ingest(listOf(ev("b", 2))).added.size)
    }

    @Test fun persistsAcrossInstancesAndListenerFires() {
        val s = store(); var calls = 0
        s.addListener { calls++ }
        s.bindOwner("o"); s.ingest(listOf(ev("a", 9))); s.markRead(listOf("a")); s.snooze("a", clock.now() + 5000)
        assertTrue(calls >= 3)
        val again = store()
        assertEquals("o", again.owner()); assertEquals(9L, again.cursor()); assertEquals(1, again.all().size)
        assertFalse(again.get("a")!!.read); assertTrue(again.get("a")!!.snoozedUntilMs > 0)
    }

    @Test fun corruptFileIsIgnored() {
        file.write("garbage"); assertTrue(store().all().isEmpty())
    }

    @Test fun deleteAllRemovesFile() {
        val s = store(); s.ingest(listOf(ev("a", 1))); s.deleteAll()
        assertNull(file.read()); assertEquals(0, s.unread.value)
    }

    @Test fun pendingOrdersByPriority() {
        val s = store()
        s.ingest(listOf(ev("n", 1, priority = EventPriority.NORMAL), ev("u", 2, priority = EventPriority.URGENT), ev("i", 3, priority = EventPriority.IMPORTANT)))
        assertEquals(listOf("u", "i", "n"), s.pendingToNotify().map { it.id })
    }
}
