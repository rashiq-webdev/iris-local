package com.jarvis.local

import org.json.JSONObject
import java.io.File
import java.io.RandomAccessFile
import java.util.UUID

/**
 * Several PCs on one phone, one in use at a time. The PC in use keeps its files where they always were (so nothing else in the
 * app had to change); the others are parked, each in its own folder `pcs/<id>/`, and [activate] swaps them. There is no online
 * account: every pairing is between this phone and one PC, and stays on the phone.
 *
 * The window and the listener run in separate processes and both read these files, so:
 *  - a swap is written down first (`pc-switch.json`) and can be finished after a crash ([recover]);
 *  - [turn] changes with every swap and is -1 while one runs. A caller that reads an address and a key together checks it before
 *    and after ([Iris.steady]): one PC's key is never sent to another PC's address;
 *  - every write to the current PC's files happens inside [locked], and a late answer from the previous PC is dropped.
 *
 * Only files, no Android: tested in PcBookTest.
 */
internal class PcBook(private val root: File) {
    data class Pc(val id: String, val name: String, val address: String, val current: Boolean)

    companion object {
        const val CONNECT = "connect.json"
        const val KEY = "key-device.bin"        // Secrets' encrypted file: moved as it is, never opened here
        const val ADDRESS = "pc-address.txt"
        const val HELPER = "pc-helper.txt"      // the PC's lock-screen typing key (HelperKeyPin)
        const val LOCAL_ONLY = "local-only.txt"
        val FILES = listOf(CONNECT, KEY, ADDRESS, HELPER, LOCAL_ONLY, "route.json", "companion/grants.json")
        /** In connect.json, but the phone's own: they stay when the PC changes. */
        private val PHONE_OWN = listOf("route_pref", "web_port")
        private const val ID = "pc_id"
        private const val NAME = "pc_name"
        private val LOCK = Any()
        private var depth = 0

        fun cleanName(text: String) = text.filter { it.isLetterOrDigit() || it in " -_.'" }.trim().take(40)

        /** The name in the QR code, unless this PC already has one (the owner may have changed it). */
        fun nameIfNew(saved: JSONObject, name: String?) {
            val clean = cleanName(name.orEmpty())
            if (clean.isNotEmpty() && clean != "your PC" && saved.optString(NAME).isEmpty()) saved.put(NAME, clean)
        }

        /** What to call a PC nobody named: the first part of its host name, or its number. */
        fun nameFrom(address: String): String {
            val host = PcAddress.hostAndPort(address)?.first?.removeSuffix(".") ?: return "PC"
            return if (host.substringAfterLast('.').toIntOrNull() != null) "PC at $host" else host.substringBefore('.')
        }

        private fun prints(saved: JSONObject): Set<String> =
            (LanClient.pinsFrom(saved).values + saved.optString("lan_fp")).filter { it.length == 64 }.map { it.uppercase() }.toSet()

        /** Addresses that belong to one PC everywhere. A number (192.168.1.20) can be another PC on another network, so only names. */
        private fun names(saved: JSONObject, address: String): Set<String> =
            (Iris.knownAddresses(saved) + saved.optString("vpn_base") + address).mapNotNull { PcAddress.normalize(it) }
                .filter { PcAddress.hostAndPort(it)?.first?.substringAfterLast('.')?.toIntOrNull() == null }.toSet()

        fun samePc(a: JSONObject, aAddress: String, b: JSONObject, bAddress: String): Boolean =
            prints(a).any { it in prints(b) } || names(a, aAddress).any { it in names(b, bAddress) }
    }

    private val parkedDir = File(root, "pcs")
    private val journal = File(root, "pc-switch.json")
    private val turnFile = File(root, "pc-turn.txt")
    private val addingFile = File(root, "pc-adding.txt")

    private fun file(name: String) = File(root, name)
    private fun parked(id: String) = File(parkedDir, id)
    private fun text(file: File): String? = try { file.readText() } catch (_: Exception) { null }
    private fun json(file: File): JSONObject = try { JSONObject(file.readText()) } catch (_: Exception) { JSONObject() }

    private fun put(target: File, bytes: ByteArray) {
        target.parentFile?.mkdirs()
        val temp = File(target.parentFile, target.name + ".new")
        temp.writeBytes(bytes)
        if (!temp.renameTo(target)) { target.delete(); check(temp.renameTo(target)) { "could not save ${target.name}" } }
    }

    /** One writer at a time, over both processes. */
    fun <T> locked(work: () -> T): T = synchronized(LOCK) {
        if (depth > 0) return@synchronized run { depth++; try { work() } finally { depth-- } }
        root.mkdirs()
        RandomAccessFile(File(root, "pc.lock"), "rw").use { raf ->
            val lock = raf.channel.lock()
            depth = 1
            try { work() } finally { depth = 0; lock.release() }
        }
    }

    /** Which PC the files belong to now: a number that grows with every swap, or -1 while one is under way. */
    fun turn(): Long {
        if (journal.exists()) return -1
        val now = text(turnFile)?.trim()?.toLongOrNull() ?: 0L
        return if (journal.exists()) -1 else now
    }

    /** The saved address, or null when it was never written here (an older version kept it in the preferences). */
    fun address(): String? = text(file(ADDRESS))?.trim()

    fun setAddress(address: String) = locked { put(file(ADDRESS), address.toByteArray()) }

    fun paired() = file(KEY).length() > 0

    /** The PC in use (null when this phone isn't paired): older pairings get their id and name here. */
    fun current(address: String): Pc? = locked {
        if (!paired()) return@locked null
        val saved = json(file(CONNECT))
        if (saved.optString(ID).isEmpty() || saved.optString(NAME).isEmpty()) {
            if (saved.optString(ID).isEmpty()) saved.put(ID, UUID.randomUUID().toString())
            if (saved.optString(NAME).isEmpty()) saved.put(NAME, nameFrom(address))
            put(file(CONNECT), saved.toString().toByteArray())
        }
        Pc(saved.getString(ID), saved.getString(NAME), address, true)
    }

    /** The other PCs this phone is paired with, by name. */
    fun others(): List<Pc> {
        val now = json(file(CONNECT)).optString(ID)
        return (parkedDir.listFiles() ?: emptyArray()).filter { it.isDirectory && !it.name.startsWith(".") && it.name != now }.map {
            val address = text(File(it, ADDRESS))?.trim().orEmpty()
            Pc(it.name, json(File(it, CONNECT)).optString(NAME).ifEmpty { nameFrom(address) }, address, false)
        }.sortedBy { it.name.lowercase() }
    }

    fun rename(id: String, name: String): Boolean = locked {
        val clean = cleanName(name)
        val target = if (json(file(CONNECT)).optString(ID) == id) file(CONNECT) else others().firstOrNull { it.id == id }?.let { File(parked(it.id), CONNECT) }
        if (clean.isEmpty() || target == null) return@locked false
        put(target, json(target).put(NAME, clean).toString().toByteArray())
        true
    }

    /** Removes a parked PC. The one in use is removed with [forgetCurrent]. */
    fun remove(id: String): Boolean = locked { others().any { it.id == id } && parked(id).deleteRecursively() }

    /** Swap to a parked PC, or to a clean page for a new one (`id` null). The PC in use is parked when it is paired; `address` is
     *  its address. False when there is no such PC. */
    fun activate(id: String?, address: String): Boolean = locked {
        recover()
        if (id != null && others().none { it.id == id }) return@locked false
        val from = current(address)?.id.orEmpty()
        if (from.isNotEmpty()) {
            put(file(ADDRESS), address.toByteArray())
            parked(from).deleteRecursively()  // an old copy a crash left behind: the files in use are the true ones
        }
        put(journal, JSONObject().put("from", from).put("to", id.orEmpty()).toString().toByteArray())
        finish(from, id.orEmpty())
        true
    }

    /** The PC in use is forgotten: its files go, nothing is parked. */
    fun forgetCurrent() = locked {
        recover()
        put(journal, JSONObject().put("from", "").put("to", "").toString().toByteArray())
        finish("", "")
    }

    /** Finish a swap a crash or a power cut interrupted. Safe to call at any time. */
    fun recover() = locked {
        if (!journal.exists()) return@locked
        val plan = json(journal)
        val to = plan.optString("to")
        if (!plan.has("to") || (to.isNotEmpty() && !parked(to).isDirectory)) journal.delete() else finish(plan.optString("from"), to)
    }

    private fun finish(from: String, to: String) {
        if (from.isNotEmpty() && !parked(from).isDirectory) {
            val temp = File(parkedDir, ".$from")
            temp.deleteRecursively(); temp.mkdirs()
            for (name in FILES) file(name).takeIf { it.isFile }?.let { put(File(temp, name), it.readBytes()) }
            check(temp.renameTo(parked(from))) { "could not keep the current PC" }
        }
        val mine = json(file(CONNECT))
        for (name in FILES) {
            val stored = if (to.isEmpty()) null else File(parked(to), name).takeIf { it.isFile }
            when {
                name == CONNECT -> {
                    val next = stored?.let { json(it) } ?: JSONObject()
                    for (key in PHONE_OWN) if (mine.has(key)) next.put(key, mine.get(key)) else next.remove(key)
                    put(file(CONNECT), next.toString().toByteArray())
                }
                stored != null -> put(file(name), stored.readBytes())
                name == ADDRESS -> put(file(ADDRESS), ByteArray(0))
                // A new PC hasn't said yet whether it is local-only: until it does, the stricter of what was heard stays.
                name == LOCAL_ONLY && to.isEmpty() -> {}
                else -> file(name).delete()
            }
        }
        put(turnFile, ((text(turnFile)?.trim()?.toLongOrNull() ?: 0L) + 1).toString().toByteArray())
        journal.delete()
        if (to.isNotEmpty()) parked(to).deleteRecursively()
    }

    /** A pairing just succeeded: a parked entry for the same PC is an older pairing, so it goes and its name stays. */
    fun dropDuplicates(address: String) = locked {
        if (!paired()) return@locked
        val saved = json(file(CONNECT))
        for (other in others()) {
            val theirs = json(File(parked(other.id), CONNECT))
            if (!samePc(saved, address, theirs, other.address)) continue
            if (theirs.optString(NAME).isNotEmpty()) put(file(CONNECT), json(file(CONNECT)).put(NAME, theirs.optString(NAME)).toString().toByteArray())
            parked(other.id).deleteRecursively()
        }
    }

    /** Whether a scanned QR code's certificate belongs to a PC this phone is already paired with. */
    fun knowsPrint(fingerprint: String): Boolean = fingerprint.length == 64 &&
        ((if (paired()) listOf(json(file(CONNECT))) else emptyList()) + others().map { json(File(parked(it.id), CONNECT)) })
            .any { fingerprint.uppercase() in prints(it) }

    /** The parked PC an address the owner typed belongs to. */
    fun ownerOf(address: String): Pc? = others().firstOrNull {
        val saved = json(File(parked(it.id), CONNECT))
        it.address == address || address in Iris.knownAddresses(saved) || address == saved.optString("vpn_base")
    }

    // --- "Add another PC" under way: which PC to go back to if it is not finished ---
    fun adding(): String? = text(addingFile)?.trim()?.takeIf { it.isNotEmpty() }
    fun setAdding(id: String?) = locked { if (id == null) { addingFile.delete(); Unit } else put(addingFile, id.toByteArray()) }
}
