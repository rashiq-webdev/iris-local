package com.jarvis.local.companion

class FakeClock(var ms: Long = 1_700_000_000_000L) : Clock {
    override fun now() = ms
    fun advance(delta: Long) { ms += delta }
}

fun ev(id: String, seq: Long = 1, category: EventCategory = EventCategory.TASK, priority: EventPriority = EventPriority.NORMAL,
       title: String = "Title $id", body: String = "Body $id", device: String = "", expires: Long? = null,
       dedupe: String = "", group: String = "", private: Boolean = false, origin: String = "pc", time: Long = 1_700_000_000_000L,
       actions: List<EventAction> = emptyList()) =
    CompanionEvent(id, seq, time, category, priority, title, body, origin, device, expires, actions, dedupe, group, private)

class FakeApi : EventApi {
    val pages = ArrayDeque<FetchOutcome>()
    val fetches = ArrayList<Long>()
    val sent = ArrayList<QueuedOp>()
    var sendResult = SendOutcome.OK
    override fun fetch(since: Long, limit: Int): FetchOutcome { fetches.add(since); return pages.removeFirstOrNull() ?: FetchOutcome.Page(true, emptyList(), since, false, null) }
    override fun send(op: QueuedOp): SendOutcome { if (sendResult == SendOutcome.OK) sent.add(op); return sendResult }
}
