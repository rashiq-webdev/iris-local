package com.jarvis.local.companion

import com.jarvis.local.PcClient
import org.json.JSONArray
import org.json.JSONObject

// ------------------------------------------------------------------------------------------------ network seam

sealed interface FetchOutcome {
    data class Page(val enabled: Boolean, val events: List<CompanionEvent>, val cursor: Long, val more: Boolean, val nowMs: Long?,
                    val deviceId: String? = null) : FetchOutcome
    /** [retryable] false = don't hammer (the PC said no); [revoked] = the PC no longer knows this phone. */
    data class Failure(val retryable: Boolean = true, val revoked: Boolean = false, val code: Int = 0) : FetchOutcome
}

enum class SendOutcome { OK, RETRY, REJECTED }

enum class OpType(val path: String) { READ("read"), SNOOZE("snooze"), DISMISS("dismiss") }

/** A read / snooze / dismiss the user did, waiting to reach the PC. */
data class QueuedOp(val type: OpType, val ids: List<String>, val untilMs: Long = 0L)

/** The PC's companion API. The real one uses PcClient's device-key transport; tests use a fake. */
interface EventApi {
    fun fetch(since: Long, limit: Int): FetchOutcome
    fun send(op: QueuedOp): SendOutcome
}

/** GET/POST /api/v1/companion/... over the existing authenticated PC connection (LAN or Tailscale, device key). */
class PcEventApi(private val key: () -> String?, private val http: PcClient.Http = PcClient.Http.DEFAULT) : EventApi {
    companion object {
        const val BASE = "/api/v1/companion"

        /** Parses the reply of GET /events. 404 (an older PC) counts as "feed off". */
        fun parsePage(status: Int, body: String): FetchOutcome = when {
            status == 401 -> FetchOutcome.Failure(retryable = false, revoked = true, code = 401)
            status == 404 -> FetchOutcome.Page(false, emptyList(), 0, false, null)
            status == 403 || status in 400..499 -> FetchOutcome.Failure(retryable = false, code = status)
            status != 200 -> FetchOutcome.Failure(retryable = true, code = status)
            else -> try {
                val json = JSONObject(body)
                val array = json.optJSONArray("events") ?: JSONArray()
                val events = (0 until array.length()).mapNotNull { array.optJSONObject(it) }.mapNotNull { CompanionEvent.fromJson(it) }
                FetchOutcome.Page(json.optBoolean("enabled", false), events, json.optLong("cursor", 0L), json.optBoolean("more", false),
                    Iso.parse(json.optString("now")), json.optString("device").ifEmpty { null })
            } catch (_: Exception) { FetchOutcome.Failure(retryable = true, code = status) }
        }

        fun body(op: QueuedOp): JSONObject = when (op.type) {
            OpType.SNOOZE -> JSONObject().put("id", op.ids.firstOrNull().orEmpty()).put("until", Iso.format(op.untilMs))
            else -> JSONObject().put("ids", JSONArray(op.ids))
        }

        fun outcome(status: Int) = when {
            status in 200..299 -> SendOutcome.OK
            status == 401 || status == 429 || status >= 500 -> SendOutcome.RETRY
            else -> SendOutcome.REJECTED  // 4xx: the PC won't accept it later either (unknown id, feed off)
        }
    }

    override fun fetch(since: Long, limit: Int): FetchOutcome {
        val deviceKey = key() ?: return FetchOutcome.Failure(retryable = false)
        return try {
            val reply = http.call("$BASE/events?since=$since&limit=$limit", "GET", null, deviceKey, 20_000)
            parsePage(reply.status, reply.body)
        } catch (_: Exception) { FetchOutcome.Failure(retryable = true) }
    }

    override fun send(op: QueuedOp): SendOutcome {
        val deviceKey = key() ?: return SendOutcome.RETRY
        return try {
            outcome(http.call("$BASE/events/${op.type.path}", "POST", body(op).toString().toByteArray(), deviceKey, 15_000).status)
        } catch (_: Exception) { SendOutcome.RETRY }
    }
}

// ------------------------------------------------------------------------------------------------ offline queue

/** Read/snooze/dismiss the user did offline, kept in a small file and sent in order when the PC answers. */
class OfflineQueue(private val file: TextFile, private val max: Int = 200) {
    private val ops = ArrayList<QueuedOp>()

    init {
        try {
            file.read()?.let { text ->
                val array = JSONObject(text).optJSONArray("ops") ?: JSONArray()
                for (i in 0 until array.length()) {
                    val o = array.getJSONObject(i)
                    val type = OpType.entries.firstOrNull { it.name == o.optString("type") } ?: continue
                    val ids = o.optJSONArray("ids")?.let { a -> (0 until a.length()).map { a.optString(it) } } ?: continue
                    ops.add(QueuedOp(type, ids, o.optLong("until")))
                }
            }
        } catch (_: Exception) { ops.clear() }
    }

    @Synchronized fun size() = ops.size
    @Synchronized fun pending(): List<QueuedOp> = ops.toList()

    /** Adds an op, merging with a queued one of the same kind (reads and dismissals join; a newer snooze replaces). */
    @Synchronized fun add(op: QueuedOp) {
        if (op.ids.isEmpty()) return
        when (op.type) {
            OpType.SNOOZE -> { ops.removeAll { it.type == OpType.SNOOZE && it.ids == op.ids }; ops.add(op) }
            else -> {
                val index = ops.indexOfLast { it.type == op.type }
                if (index >= 0 && index == ops.lastIndex) ops[index] = op.copy(ids = (ops[index].ids + op.ids).distinct())
                else ops.add(op.copy(ids = op.ids.distinct()))
            }
        }
        while (ops.size > max) ops.removeAt(0)
        save()
    }

    /** Sends the queue in order; stops at the first RETRY (the rest stays). Returns how many were delivered or dropped. */
    @Synchronized fun flush(api: EventApi): FlushResult {
        var done = 0
        var blocked = false
        while (ops.isNotEmpty()) {
            when (api.send(ops.first())) {
                SendOutcome.OK, SendOutcome.REJECTED -> { ops.removeAt(0); done++ }
                SendOutcome.RETRY -> { blocked = true; break }
            }
        }
        save()
        return FlushResult(done, blocked)
    }

    @Synchronized fun clear() { ops.clear(); file.delete() }

    private fun save() {
        if (ops.isEmpty()) { file.delete(); return }
        file.write(JSONObject().put("ops", JSONArray(ops.map {
            JSONObject().put("type", it.type.name).put("ids", JSONArray(it.ids)).put("until", it.untilMs)
        })).toString())
    }

    data class FlushResult(val sent: Int, val blocked: Boolean)
}

// ------------------------------------------------------------------------------------------------ sync

/** Exponential backoff: base, 2x, 4x... up to [maxMs]; [jitter] returns 0..1 and adds up to 20%. */
class RetryPolicy(val baseMs: Long = 5_000L, val maxMs: Long = 15 * 60_000L, private val jitter: () -> Double = { Math.random() }) {
    fun delayAfter(failures: Int): Long {
        val shift = (failures - 1).coerceIn(0, 20)
        val raw = minOf(maxMs, baseMs shl shift)
        return minOf(maxMs, raw + (raw * 0.2 * jitter()).toLong())
    }
}

sealed interface SyncResult {
    data class Ok(val added: List<StoredEvent>, val pages: Int, val sentOps: Int) : SyncResult
    /** The PC has the feed switched off: nothing was stored. */
    object Disabled : SyncResult
    object Revoked : SyncResult
    data class Skipped(val retryAtMs: Long) : SyncResult
    data class Failed(val retryAtMs: Long, val retryable: Boolean) : SyncResult

    /** Whether the updates already on the phone may still be notified. A PC that is off is no reason to stay silent
     *  about them; a feed switched off or a revoked phone is (and the store is empty then). */
    val mayNotify: Boolean get() = this !is Disabled && this !is Revoked
}

/**
 * Cursor-based pull from the PC with a retry/backoff gate and an offline queue for the user's read/snooze/dismiss.
 * No threads or timers of its own: a caller (the WorkManager worker, or the ping hook through it) runs [sync] on a
 * background thread. After a failure the next attempts are refused until the backoff passes (unless [force]).
 */
class EventSync(
    private val store: EventStore,
    private val queue: OfflineQueue,
    private val api: EventApi,
    private val clock: Clock = Clock.SYSTEM,
    private val retry: RetryPolicy = RetryPolicy(),
    private val pageSize: Int = 50,
    private val maxPages: Int = 5,
) {
    private var failures = 0
    private var nextAttemptMs = 0L
    @Volatile var lastSuccessMs = 0L; private set

    // ---- the user's changes: applied here at once, delivered when the PC can be reached
    fun markRead(ids: Collection<String>) { if (store.markRead(ids) > 0) queue.add(QueuedOp(OpType.READ, ids.toList())) }

    fun markAllRead() {
        val ids = store.visible().filter { !it.read }.map { it.id }
        if (ids.isNotEmpty()) { store.markRead(ids); queue.add(QueuedOp(OpType.READ, ids)) }
    }

    fun dismiss(ids: Collection<String>) { if (store.dismiss(ids) > 0) queue.add(QueuedOp(OpType.DISMISS, ids.toList())) }

    fun snooze(id: String, untilMs: Long) { if (store.snooze(id, untilMs)) queue.add(QueuedOp(OpType.SNOOZE, listOf(id), untilMs)) }

    // ---- the pull
    fun sync(force: Boolean = false): SyncResult {
        val now = clock.now()
        if (!force && now < nextAttemptMs) return SyncResult.Skipped(nextAttemptMs)
        val flush = queue.flush(api)
        var added = ArrayList<StoredEvent>()
        var pages = 0
        var resetOnce = false
        while (pages < maxPages) {
            val since = store.cursor()
            when (val result = api.fetch(since, pageSize)) {
                is FetchOutcome.Failure -> {
                    if (result.revoked) {
                        store.deleteAll(); queue.clear()
                        nextAttemptMs = clock.now() + retry.maxMs
                        return SyncResult.Revoked
                    }
                    return failed(result.retryable)
                }
                is FetchOutcome.Page -> {
                    pages++
                    if (!result.enabled) {
                        store.setPcEnabled(false); queue.clear(); succeeded()
                        return SyncResult.Disabled
                    }
                    if (store.pcEnabled() != true) store.setPcEnabled(true)
                    result.deviceId?.let { store.setDeviceId(it) }
                    if (result.cursor < since && !resetOnce) {  // the PC's numbering restarted: read again, ids dedupe
                        resetOnce = true; store.setCursor(0); continue
                    }
                    added.addAll(store.ingest(result.events).added)
                    store.setCursor(result.cursor)
                    if (!result.more || result.events.isEmpty()) break
                }
            }
        }
        store.purgeExpired()
        if (flush.blocked) return failed(true)  // events came in, but the queued changes still can't be delivered
        succeeded()
        return SyncResult.Ok(added, pages, flush.sent)
    }

    private fun succeeded() { failures = 0; nextAttemptMs = 0; lastSuccessMs = clock.now() }

    private fun failed(retryable: Boolean): SyncResult {
        failures++
        val wait = if (retryable) retry.delayAfter(failures) else retry.maxMs
        nextAttemptMs = clock.now() + wait
        return SyncResult.Failed(nextAttemptMs, retryable)
    }

    fun failureCount() = failures
}
