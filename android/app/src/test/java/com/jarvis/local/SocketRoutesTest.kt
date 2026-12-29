package com.jarvis.local

import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.security.KeyStore
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket

/** The way a live socket finds the PC, with real TLS WebSockets on the loopback (no Android, no real network). */
class SocketRoutesTest {
    private val fpA = "CC220F020B7C252C3E1EF0D52728C429FE32218621F17115B693BD96144676CF"

    /** A PC that opens the WebSocket, or answers with a plain HTTP status, or opens and closes with a code. */
    private class Pc(val status: Int = 101, val close: Int? = null, cert: String = "pair-cert-a.p12") : AutoCloseable {
        val asked = CopyOnWriteArrayList<String>()
        private val open = CopyOnWriteArrayList<SSLSocket>()
        private val socket: SSLServerSocket
        val address get() = "https://127.0.0.1:${socket.localPort}"

        init {
            val bytes = (File("src/test/resources/$cert").takeIf { it.isFile } ?: File("app/src/test/resources/$cert")).readBytes()
            val store = KeyStore.getInstance("PKCS12").apply { load(bytes.inputStream(), "test".toCharArray()) }
            val keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(store, "test".toCharArray()) }
            val context = SSLContext.getInstance("TLS").apply { init(keys.keyManagers, null, null) }
            socket = context.serverSocketFactory.createServerSocket(0, 5, InetAddress.getByName("127.0.0.1")) as SSLServerSocket
            Thread { while (!socket.isClosed) { val c = try { socket.accept() as SSLSocket } catch (_: Exception) { break }; open.add(c); Thread { serve(c) }.start() } }.start()
        }

        private fun serve(client: SSLSocket) {
            try {
                client.startHandshake()
                val reader = client.inputStream.bufferedReader()
                val head = generateSequence { reader.readLine()?.takeIf { it.isNotEmpty() } }.toList()
                asked.add(head.first().substringBefore(" HTTP") + head.filter { it.startsWith("X-Try") || it.startsWith("X-Jarvis-Device") }.sorted().joinToString("") { " | $it" })
                val out = client.outputStream
                if (status != 101) { out.write("HTTP/1.1 $status No\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray()); out.flush(); client.close(); return }
                val key = head.first { it.startsWith("Sec-WebSocket-Key", true) }.substringAfter(':').trim()
                val accept = Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray()))
                out.write("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: $accept\r\n\r\n".toByteArray())
                if (close != null) out.write(byteArrayOf(0x88.toByte(), 2, (close shr 8).toByte(), close.toByte()))
                out.flush()
                while (client.inputStream.read() >= 0) { }
            } catch (_: Exception) { }
        }

        fun drop() = open.forEach { try { it.close() } catch (_: Exception) { } }
        override fun close() { socket.close(); drop() }
    }

    private class FakePhone(var saved: String, val known: List<String>, val pins: Map<String, String>) : SocketRoutes.Phone {
        var key = "phone-key"; var home: LanClient.Endpoint? = null; var privateOnly = false; var noNetwork = false
        var last: Pair<String?, Long> = null to 0L
        val worked = CopyOnWriteArrayList<String>(); val left = mutableListOf<Boolean>(); var gaveUp = 0; private var tries = 0
        override fun target() = SocketRoutes.Target(saved, key, home, JSONObject().put("known", JSONArray(known)), !privateOnly)
        override fun pinFor(address: String) = pins[address]
        override fun sign(url: String, path: String, always: Boolean) = mapOf("X-Try" to "${++tries} $always")
        override fun offline() = noNetwork
        override fun lastWorked() = last
        override fun worked(kind: String, address: String) { worked.add(address); last = address to System.currentTimeMillis() }
        override fun leftHome(refused: Boolean) { left.add(refused); home = null }
        override fun failedEverywhere() { gaveUp++ }
    }

    /** What the streams do: open, wait for the end, ask [SocketRoutes.moveOn], open again. Returns "open" or the final code. */
    private fun run(routes: SocketRoutes, dropAfterOpen: (() -> Unit)? = null): String {
        repeat(8) {
            val end = CountDownLatch(1); var code = 0; var opened = false
            val ws = routes.open("/screen/ws?q=low", object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) { opened = true; if (dropAfterOpen != null) dropAfterOpen() else Thread { Thread.sleep(300); end.countDown() }.start() }
                override fun onClosing(webSocket: WebSocket, c: Int, reason: String) { code = c; webSocket.close(1000, null); end.countDown() }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { code = response?.code ?: -1; end.countDown() }
            })
            assertTrue("the socket ended or opened", end.await(20, TimeUnit.SECONDS))
            if (code == 0) { ws.cancel(); assertTrue(opened); return "open" }
            if (!routes.moveOn(code, LiveRoute.leaveHome(code, 0))) return "$code"
        }
        fail("it never stopped trying"); return ""
    }

    private fun dead() = ServerSocket(0).use { "https://127.0.0.1:${it.localPort}" }
    private fun routes(phone: FakePhone) = SocketRoutes("test", OkHttpClient.Builder().retryOnConnectionFailure(false).build(), phone)

    @Test fun aDeadSavedAddressIsFollowedByTheAddressThatAnswers() = Pc().use { pc ->
        val phone = FakePhone(dead(), listOf(pc.address), mapOf(pc.address to fpA))
        assertEquals("open", run(routes(phone)))
        assertEquals("signed again for this try, and always at a pinned address", listOf("GET /screen/ws?q=low | X-Jarvis-Device: phone-key | X-Try: 2 true"), pc.asked)
        assertEquals("taps follow the route that opened", listOf(pc.address), phone.worked)
        assertEquals(0, phone.gaveUp)
    }

    @Test fun itStartsAtTheAddressThatLastWorked() = Pc().use { saved -> Pc().use { other ->
        val phone = FakePhone(saved.address, listOf(other.address), mapOf(saved.address to fpA, other.address to fpA))
        phone.last = other.address to System.currentTimeMillis()
        assertEquals("open", run(routes(phone)))
        assertEquals(0, saved.asked.size); assertEquals(1, other.asked.size)
    } }

    @Test fun anAnswerFromThePcIsNotAReasonToTryAnotherAddress() {
        for (pc in listOf(Pc(status = 403), Pc(status = 401), Pc(status = 404), Pc(close = 4401), Pc(close = 4403), Pc(close = 4000), Pc(close = 1013))) pc.use { Pc().use { other ->
            val phone = FakePhone(pc.address, listOf(other.address), mapOf(pc.address to fpA, other.address to fpA))
            val routes = routes(phone)
            assertEquals("${pc.close ?: pc.status}", run(routes))
            assertEquals(0, other.asked.size); assertNull(routes.problem)
        } }
    }

    @Test fun aConnectionThatOpenedAndDroppedIsNotRepeatedElsewhere() = Pc().use { pc -> Pc().use { other ->
        val phone = FakePhone(pc.address, listOf(other.address), mapOf(pc.address to fpA, other.address to fpA))
        assertEquals("-1", run(routes(phone)) { pc.drop() })
        assertEquals(1, pc.asked.size); assertEquals(0, other.asked.size)
    } }

    @Test fun anotherCertificateAtAPinnedAddressStopsTheSearch() = Pc(cert = "pair-cert-b.p12").use { middle -> Pc().use { other ->
        val phone = FakePhone(middle.address, listOf(other.address), mapOf(middle.address to fpA, other.address to fpA))
        val routes = routes(phone)
        assertEquals("-1", run(routes))
        assertEquals(0, middle.asked.size); assertEquals(0, other.asked.size)
        assertTrue(routes.problem!!, routes.problem!!.contains("isn't the one this phone paired with"))
    } }

    @Test fun anAddressWithoutAPinNeedsTheSystemStore() = Pc().use { selfSigned ->
        val routes = routes(FakePhone(selfSigned.address, emptyList(), emptyMap()))
        assertEquals("-1", run(routes))
        assertEquals(0, selfSigned.asked.size)
        assertTrue(routes.problem!!, routes.problem!!.contains("without a valid certificate"))
    }

    @Test fun whenNothingAnswersItSaysWhatWasTriedAndStartsOverNextTime() {
        val phone = FakePhone(dead(), listOf(dead()), emptyMap())
        val routes = routes(phone)
        assertEquals("-1", run(routes)); assertEquals(1, phone.gaveUp)
        assertTrue(routes.problem!!, routes.problem!!.startsWith("Your PC didn't answer through "))
        Pc().use { pc ->      // the PC is back at its other address: the next try finds it
            phone.saved = pc.address
            val again = SocketRoutes("test", OkHttpClient(), object : SocketRoutes.Phone by phone { override fun pinFor(address: String) = fpA })
            assertEquals("open", run(again)); assertNull(again.problem)
        }
        phone.noNetwork = true
        assertEquals("-1", run(routes)); assertEquals(SocketRoutes.OFFLINE, routes.problem)
    }

    @Test fun theSentenceNamesTheWays() {
        assertEquals("Your PC didn't answer through the tunnel or Tailscale. Check that the PC is on and online, and that Tailscale or the tunnel is connected on this phone.",
            SocketRoutes.unreachable(listOf("https://my-pc.duckdns.org", "https://my-pc.tail1.ts.net")))
    }

    @Test fun theHomeWifiIsTriedFirstAndLeftForTheOthers() = Pc().use { pc ->
        val phone = FakePhone(dead(), listOf(pc.address), mapOf(pc.address to fpA))
        phone.home = LanClient.Endpoint("127.0.0.1", dead().substringAfterLast(':').toInt(), fpA)
        val routes = routes(phone)
        assertEquals("open", run(routes))
        assertEquals(listOf(false), phone.left); assertEquals(1, routes.homeFailures); assertFalse(routes.onHome)
    }

    @Test fun privateLinkOnlySkipsAHomeNetworkAddress() = Pc().use { pc ->
        val phone = FakePhone("https://192.168.255.254:9", listOf(pc.address), mapOf(pc.address to fpA)).apply { privateOnly = true }
        val began = System.nanoTime()
        assertEquals("open", run(routes(phone)))
        assertTrue("it never waited for the home address", System.nanoTime() - began < 4_000_000_000L)
        assertEquals(1, pc.asked.single().substringAfter("X-Try: ").substringBefore(' ').toInt())
    }

    @Test fun anotherPcStartsFromTheBeginning() = Pc().use { pc ->
        val phone = FakePhone(pc.address, emptyList(), mapOf(pc.address to fpA))
        val routes = routes(phone)
        try { routes.open("/x", object : WebSocketListener() {}, expected = "another key"); fail() } catch (e: SocketRoutes.Problem) { assertEquals("The PC changed. Try again.", e.message) }
        assertEquals(0, pc.asked.size)
    }
}
