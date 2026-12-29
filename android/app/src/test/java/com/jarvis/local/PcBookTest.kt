package com.jarvis.local

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** Several PCs on one phone: each one's files stay together, and nothing of one reaches another. */
class PcBookTest {
    @get:Rule val folder = TemporaryFolder()
    private val root get() = folder.root
    private val book get() = PcBook(root)
    private val a = "https://a-pc.tail1.ts.net"
    private val b = "https://b-pc.tail1.ts.net"

    private fun write(name: String, text: String) = File(root, name).apply { parentFile?.mkdirs() }.writeText(text)
    private fun read(name: String) = File(root, name).takeIf { it.exists() }?.readText()
    private fun connect() = JSONObject(read("connect.json") ?: "{}")

    /** What the app writes when it pairs. */
    private fun pair(address: String, key: String, fp: String = "", extra: JSONObject.() -> Unit = {}) {
        book.setAddress(address)
        write("key-device.bin", key)
        val saved = connect().put("paired_at", address).put("known", JSONArray().put(address))
        if (fp.isNotEmpty()) saved.put("lan_fp", fp)
        write("connect.json", saved.apply(extra).toString())
    }

    private fun addSecond(): Pair<String, String> {
        pair(a, "key-a", "A".repeat(64)) { put("route_pref", "private").put("web_port", 5123) }
        write("route.json", "{\"kind\":\"home\"}"); write("local-only.txt", "1"); write("companion/grants.json", "{\"grants\":[\"a\"]}")
        write("pc-helper.txt", "aa")
        val first = book.current(a)!!.id
        assertTrue(book.activate(null, a))
        pair(b, "key-b", "B".repeat(64))
        write("local-only.txt", "0")
        return first to book.current(b)!!.id
    }

    @Test fun anOldPairingIsKeptAndGetsANameOnce() {
        write("key-device.bin", "old"); write("connect.json", "{\"identity\":\"pinned\"}")
        assertNull(book.address())  // still in the preferences
        val pc = book.current(a)!!
        assertEquals("a-pc", pc.name)
        assertEquals(pc.id, book.current(a)!!.id)
        assertEquals("pinned", connect().getString("identity"))
        assertEquals("old", read("key-device.bin"))
        assertEquals(0L, book.turn())
    }

    @Test fun aNewPcStartsCleanButThePhonesOwnChoicesStay() {
        pair(a, "key-a") { put("route_pref", "private").put("web_port", 5123).put("net_gen", "g") }
        write("local-only.txt", "1"); write("pc-helper.txt", "aa"); write("route.json", "{}")
        book.activate(null, a)
        assertFalse(book.paired())
        assertEquals("", book.address())
        assertNull(read("pc-helper.txt")); assertNull(read("route.json"))
        assertEquals("1", read("local-only.txt"))  // unknown yet: the stricter one stays
        assertEquals(setOf("route_pref", "web_port"), connect().keySet())
        assertEquals(1, book.others().size)
    }

    @Test fun switchingThereAndBackKeepsEveryFileTogether() {
        val (first, second) = addSecond()
        assertTrue(book.activate(first, b))
        assertEquals("key-a", read("key-device.bin")); assertEquals(a, book.address())
        assertEquals("1", read("local-only.txt")); assertEquals("aa", read("pc-helper.txt"))
        assertTrue(read("companion/grants.json")!!.contains("\"a\"")); assertEquals("A".repeat(64), connect().getString("lan_fp"))
        assertEquals(listOf(second), book.others().map { it.id })
        assertTrue(book.activate(second, a))
        assertEquals("key-b", read("key-device.bin")); assertEquals(b, book.address())
        assertEquals("0", read("local-only.txt")); assertNull(read("pc-helper.txt")); assertNull(read("companion/grants.json"))
        assertEquals("B".repeat(64), connect().getString("lan_fp"))
        assertEquals(5123, connect().getInt("web_port")); assertEquals("private", connect().getString("route_pref"))
        assertEquals(listOf(first), book.others().map { it.id })
    }

    @Test fun everySwapChangesTheTurnAndAnUnknownPcChangesNothing() {
        val (first, _) = addSecond()
        val before = book.turn()
        assertFalse(book.activate("nobody", b))
        assertEquals(before, book.turn()); assertEquals("key-b", read("key-device.bin"))
        book.activate(first, b)
        assertTrue(book.turn() > before)
    }

    @Test fun aSwapThatWasCutShortIsFinished() {
        val (first, second) = addSecond()
        // Written down and nothing else done yet.
        write("pc-switch.json", JSONObject().put("from", second).put("to", first).toString())
        assertEquals(-1L, book.turn())
        book.recover()
        assertTrue(book.turn() > 0)
        assertEquals("key-a", read("key-device.bin")); assertEquals(a, book.address())
        assertEquals(listOf(second), book.others().map { it.id })
        // Cut in the middle: the PC in use was parked and half of the other one's files were copied.
        write("pc-switch.json", JSONObject().put("from", first).put("to", second).toString())
        val kept = File(root, "pcs/$first").apply { mkdirs() }
        PcBook.FILES.forEach { name -> File(root, name).takeIf { it.isFile }?.copyTo(File(kept, name), true) }
        write("key-device.bin", "key-b")
        book.recover()
        assertEquals("key-b", read("key-device.bin")); assertEquals(b, book.address())
        assertEquals("key-a", File(root, "pcs/$first/key-device.bin").readText())
        assertEquals("B".repeat(64), connect().getString("lan_fp"))
    }

    @Test fun recoverWithoutAPlanOrWithABrokenOneLeavesThePcAlone() {
        pair(a, "key-a")
        book.recover()
        for (broken in listOf("", "{}", "{\"from\":\"\",\"to\":\"gone\"}")) {
            write("pc-switch.json", broken)
            book.recover()
            assertEquals("key-a", read("key-device.bin")); assertEquals(0L, book.turn())
        }
    }

    @Test fun pairingAgainWithASavedPcReplacesItAndKeepsItsName() {
        pair(a, "key-a", "A".repeat(64)); val old = book.current(a)!!.id
        book.rename(old, "Office")
        book.activate(null, a)
        pair("https://192.168.1.20:8766", "key-a2") { put("pins", JSONObject().put("192.168.1.20:8766", "A".repeat(64))) }
        book.dropDuplicates(book.address()!!)
        assertTrue(book.others().isEmpty())
        assertEquals("Office", book.current(book.address()!!)!!.name)
        assertEquals("key-a2", read("key-device.bin"))
    }

    @Test fun theSameHomeNumberOnTwoNetworksIsTwoPcs() {
        val home = "https://192.168.1.20:8766"
        pair(home, "key-a", "A".repeat(64)); book.current(home); book.activate(null, home)
        pair(home, "key-b", "B".repeat(64)); book.current(home); book.dropDuplicates(home)
        assertEquals(1, book.others().size)
    }

    @Test fun renamingAndForgetting() {
        val (first, second) = addSecond()
        assertTrue(book.rename(first, "  Work <PC> ")); assertEquals("Work PC", book.others().single().name)
        assertTrue(book.rename(second, "Home")); assertEquals("Home", book.current(b)!!.name)
        assertFalse(book.rename(second, "<>"))
        assertFalse(book.remove(second))  // the one in use is not removed this way
        book.forgetCurrent()
        assertFalse(book.paired()); assertEquals(listOf(first), book.others().map { it.id })
        assertTrue(book.remove(first)); assertTrue(book.others().isEmpty())
        assertFalse(File(root, "pcs/$first").exists())
    }

    @Test fun aTypedAddressFindsItsSavedPc() {
        val (first, _) = addSecond()
        assertEquals(first, book.ownerOf(a)?.id)
        assertNull(book.ownerOf("https://c-pc.tail1.ts.net"))
        assertTrue(book.knowsPrint("a".repeat(64))); assertFalse(book.knowsPrint("C".repeat(64))); assertFalse(book.knowsPrint(""))
    }

    @Test fun aRequestIsRefusedWhenThePcChangesWhileItIsPrepared() {
        val target = Iris.CallTarget(a, "k", null)
        for (turns in listOf(listOf(1L, 2L), listOf(-1L, -1L), listOf(3L, -1L))) {
            val left = turns.toMutableList()
            try {
                Iris.onePc({ left.removeAt(0) }) { target }
                throw AssertionError("accepted $turns")
            } catch (error: java.io.IOException) { assertTrue(error.message!!.contains("changed")) }
        }
        assertEquals(a, Iris.onePc({ 4L }) { target }.pc)
    }
}
