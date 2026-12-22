package com.jarvis.local.companion

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.json.JSONArray
import org.json.JSONObject

data class IngestResult(val added: List<StoredEvent>, val duplicates: Int, val rejected: Int)

/**
 * The phone's copy of the PC's events: one JSON file in app-private storage, bounded, no database. Kept per owner
 * (the paired PC + this device): another owner's events are wiped, never shown. Thread safe.
 *
 * Rejected on the way in: another device's events, sources the user hasn't authorized, expired events.
 * Deduplicated by id and by dedupe_key (a repeat updates the stored text but is never "new" again, so it is never
 * notified twice).
 */
class EventStore(
    private val file: TextFile,
    private val clock: Clock = Clock.SYSTEM,
    private val maxEvents: Int = 200,
    private val allowedOrigins: () -> Set<String> = { setOf("pc") },
) {
    companion object {
        const val DISMISSED_KEEP_MS = 7L * 24 * 3600 * 1000   // dismissed events stay as tombstones (dedupe after reconnect)
        const val MAX_SNOOZE_MS = 7L * 24 * 3600 * 1000
    }

    private val events = LinkedHashMap<String, StoredEvent>()
    private var owner = ""
    private var deviceValue = ""   // this phone's device id at the PC, once the PC has told us (empty = not known yet)
    private var cursorValue = 0L
    private var pcEnabledValue: Boolean? = null
    private val listeners = java.util.concurrent.CopyOnWriteArrayList<() -> Unit>()
    private val unreadFlow = MutableStateFlow(0)

    /** Unread, visible events: observe for a badge. */
    val unread: StateFlow<Int> get() = unreadFlow

    init { load(); refreshUnread() }

    // ---------------------------------------------------------------- state

    @Synchronized fun cursor(): Long = cursorValue
    @Synchronized fun pcEnabled(): Boolean? = pcEnabledValue
    @Synchronized fun owner(): String = owner

    /** Wipes everything when the owner changed (another PC or another paired device): events never cross owners. */
    fun bindOwner(newOwner: String) {
        val changed = synchronized(this) {
            if (owner == newOwner) false else { events.clear(); cursorValue = 0; pcEnabledValue = null; deviceValue = ""; owner = newOwner; save(); true }
        }
        if (changed) changed()
    }

    /** The PC told us which device we are: events addressed to another device are then refused. */
    fun setDeviceId(id: String) { synchronized(this) { if (deviceValue != id) { deviceValue = id; save() } } }

    fun setCursor(value: Long) { synchronized(this) { cursorValue = value; save() } }

    /** The PC said enabled:false: store nothing, show nothing. */
    fun setPcEnabled(enabled: Boolean) {
        var wiped = false
        synchronized(this) {
            pcEnabledValue = enabled
            if (!enabled && events.isNotEmpty()) { events.clear(); wiped = true }
            if (!enabled) cursorValue = 0
            save()
        }
        if (wiped || !enabled) changed()
    }

    // ---------------------------------------------------------------- ingest

    fun ingest(incoming: List<CompanionEvent>): IngestResult {
        val added = ArrayList<StoredEvent>()
        var duplicates = 0
        var rejected = 0
        synchronized(this) {
            if (pcEnabledValue == false) return IngestResult(emptyList(), 0, incoming.size)
            val now = clock.now()
            val device = deviceValue
            val origins = allowedOrigins()
            for (event in incoming) {
                cursorValue = maxOf(cursorValue, event.seq)
                if (event.origin !in origins || (device.isNotEmpty() && event.device.isNotEmpty() && event.device != device) || event.expiresMs?.let { it <= now } == true) {
                    rejected++; continue
                }
                val same = events[event.id]
                    ?: event.dedupeKey.takeIf { it.isNotEmpty() }?.let { key -> events.values.firstOrNull { it.event.dedupeKey == key } }
                if (same != null) {
                    duplicates++
                    if (same.id != event.id || same.event.title != event.title || same.event.body != event.body) {
                        events[same.id] = same.copy(event = event.copy(id = same.id))  // newest text, same state (never re-notified)
                    }
                    continue
                }
                val stored = StoredEvent(event, now)
                events[event.id] = stored
                added.add(stored)
            }
            trim(now)
            save()
        }
        changed()
        return IngestResult(added, duplicates, rejected)
    }

    private fun trim(now: Long) {
        events.values.removeAll { it.expired(now) || (it.dismissed && now - it.receivedMs > DISMISSED_KEEP_MS) }
        if (events.size <= maxEvents) return
        // drop in this order: dismissed, read, then the oldest of what is left
        val order = events.values.sortedWith(compareBy<StoredEvent>({ !it.dismissed }, { !it.read }, { it.event.timeMs }))
        for (victim in order) { if (events.size <= maxEvents) break; events.remove(victim.id) }
    }

    /** Remove expired events (call from the periodic sync). Returns how many went. */
    fun purgeExpired(): Int {
        val removed = synchronized(this) {
            val before = events.size
            trim(clock.now())
            save()
            before - events.size
        }
        if (removed > 0) changed()
        return removed
    }

    // ---------------------------------------------------------------- reading

    @Synchronized fun get(id: String): StoredEvent? = events[id]
    @Synchronized fun all(): List<StoredEvent> = events.values.toList()

    /** What the feed shows: newest first, urgent ones first within the same moment. */
    @Synchronized fun visible(): List<StoredEvent> {
        val now = clock.now()
        return events.values.filter { it.visible(now) }.sortedWith(compareByDescending<StoredEvent> { it.event.timeMs }.thenByDescending { it.event.priority.level })
    }

    @Synchronized fun unreadCount(): Int { val now = clock.now(); return events.values.count { it.visible(now) && !it.read } }

    /** Visible events grouped by their group key (the category when it has none); groups with unread first. */
    fun grouped(): List<EventGroup> = visible().groupBy { it.event.group.ifEmpty { it.event.category.id } }
        .map { EventGroup(it.key, it.value) }.sortedWith(compareByDescending<EventGroup> { it.unread > 0 }.thenByDescending { it.events.first().event.timeMs })

    /** Unread, never-notified events whose time has come (also snoozed ones that are due), most important first. */
    @Synchronized fun pendingToNotify(): List<StoredEvent> {
        val now = clock.now()
        return events.values.filter { it.visible(now) && !it.notified && !it.read }
            .sortedWith(compareByDescending<StoredEvent> { it.event.priority.level }.thenByDescending { it.event.timeMs })
    }

    // ---------------------------------------------------------------- changes by the user

    private fun mutate(ids: Collection<String>?, change: (StoredEvent) -> StoredEvent): Int {
        var count = 0
        synchronized(this) {
            val targets = ids ?: events.keys.toList()
            for (id in targets) {
                val old = events[id] ?: continue
                val next = change(old)
                if (next != old) { events[id] = next; count++ }
            }
            if (count > 0) save()
        }
        if (count > 0) changed()
        return count
    }

    fun markRead(ids: Collection<String>) = mutate(ids) { it.copy(read = true) }

    /** Marks every visible unread event read. */
    fun markAllRead(): Int { val now = clock.now(); return mutate(null) { if (it.visible(now)) it.copy(read = true) else it } }

    fun dismiss(ids: Collection<String>) = mutate(ids) { it.copy(dismissed = true, read = true) }

    /** Hide until [untilMs] (at most a week ahead). When it comes due it may notify once more: the user asked for it. */
    fun snooze(id: String, untilMs: Long): Boolean {
        val now = clock.now()
        val until = untilMs.coerceIn(now, now + MAX_SNOOZE_MS)
        return mutate(listOf(id)) { it.copy(snoozedUntilMs = until, notified = false, read = false) } > 0
    }

    fun markNotified(id: String) = mutate(listOf(id)) { it.copy(notified = true) }

    /** Remove everything this store holds (the PC turned the feed off, or the user deleted their data). */
    fun clear() { synchronized(this) { events.clear(); cursorValue = 0; save() }; changed() }

    fun deleteAll() { synchronized(this) { events.clear(); cursorValue = 0; owner = ""; deviceValue = ""; pcEnabledValue = null; file.delete() }; changed() }

    // ---------------------------------------------------------------- listening

    /** Called after every change (any thread). */
    fun addListener(listener: () -> Unit) { listeners.add(listener) }
    fun removeListener(listener: () -> Unit) { listeners.remove(listener) }

    /** Time passed (a snooze ran out): recount the badge and tell the listeners, though no event changed. */
    fun refresh() = changed()

    private fun changed() {
        refreshUnread()
        listeners.forEach { try { it() } catch (_: Exception) { } }
    }

    private fun refreshUnread() { unreadFlow.value = unreadCount() }

    // ---------------------------------------------------------------- file

    private fun save() {
        val json = JSONObject().put("version", 1).put("owner", owner).put("device", deviceValue).put("cursor", cursorValue)
            .put("enabled", pcEnabledValue ?: JSONObject.NULL).put("events", JSONArray(events.values.map { it.toJson() }))
        file.write(json.toString())
    }

    private fun load() {
        val json = try { file.read()?.let { JSONObject(it) } } catch (_: Exception) { null } ?: return
        owner = json.optString("owner"); deviceValue = json.optString("device"); cursorValue = json.optLong("cursor")
        pcEnabledValue = if (json.isNull("enabled")) null else json.optBoolean("enabled")
        val array = json.optJSONArray("events") ?: return
        for (i in 0 until array.length()) StoredEvent.fromJson(array.getJSONObject(i))?.let { events[it.id] = it }
    }
}
