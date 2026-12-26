package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.atomic.AtomicReference

class LanProxyTest {
    private val endpoint = LanClient.Endpoint("192.168.1.6", 8766, "A".repeat(64))
    private val token = "t".repeat(64)

    private fun head(vararg lines: String) = "${lines.joinToString("\r\n")}\r\n\r\n"

    private fun parse(vararg lines: String) = LanProxy.parseHead(head(*lines))!!

    // ---------------------------------------------------------------- parsing
    @Test fun parsesAnOrdinaryRequest() {
        val parsed = parse("GET /screen?q=1 HTTP/1.1", "Host: 127.0.0.1:5000", "Accept: */*")
        assertEquals(Triple("GET", "/screen?q=1", 2), Triple(parsed.method, parsed.target, parsed.headers.size))
    }

    @Test fun refusesAnythingThatIsNotPlainOriginForm() {
        val bad = listOf(
            "GET http://evil/ HTTP/1.1", "GET //evil/x HTTP/1.1", "GET x HTTP/1.1", "GET / HTTP/1.0",
            "CONNECT / HTTP/1.1", "TRACE / HTTP/1.1", "GET /a b HTTP/1.1", "GET /é HTTP/1.1", "GET /",
            "get / HTTP/1.1",
        )
        for (line in bad) assertNull(line, LanProxy.parseHead(head(line, "Host: 127.0.0.1:1")))
    }

    @Test fun refusesFoldedAndMalformedHeaderLines() {
        assertNull(LanProxy.parseHead(head("GET / HTTP/1.1", "Host: x", " folded: yes")))
        assertNull(LanProxy.parseHead(head("GET / HTTP/1.1", "Host: x", ": novalue")))
        assertNull(LanProxy.parseHead(head("GET / HTTP/1.1", "Bad Name: x")))
        assertNull(LanProxy.parseHead(head("GET / HTTP/1.1", "NoColon")))
    }

    @Test fun contentLengthIsStrict() {
        assertEquals(0L, parse("GET / HTTP/1.1", "Host: x").contentLength())
        assertEquals(12L, parse("POST / HTTP/1.1", "Host: x", "Content-Length: 12").contentLength())
        for (bad in listOf("-1", "1 2", "0x10", "", "99999999999")) {
            assertNull(bad, parse("POST / HTTP/1.1", "Content-Length: $bad").contentLength())
        }
        assertNull(parse("POST / HTTP/1.1", "Content-Length: 1", "Content-Length: 2").contentLength())  // smuggling
        assertNull(parse("POST / HTTP/1.1", "Transfer-Encoding: chunked").contentLength())
        assertNull(parse("POST / HTTP/1.1", "Content-Length: 5", "Transfer-Encoding: chunked").contentLength())
    }

    @Test fun readsAHeadUpToTheBlankLineOnly() {
        val data = "GET / HTTP/1.1\r\nHost: x\r\n\r\nBODY".toByteArray()
        val input = ByteArrayInputStream(data)
        val (headBytes, _) = LanProxy.readHead(input)!!
        assertEquals("GET / HTTP/1.1\r\nHost: x\r\n\r\n", String(headBytes))
        assertEquals("BODY", String(input.readBytes()))
        assertNull(LanProxy.readHead(ByteArrayInputStream("GET / HTTP/1.1\r\nHost: x\r\n".toByteArray())))  // never ends
        assertNull(LanProxy.readHead(ByteArrayInputStream(ByteArray(LanProxy.MAX_HEAD + 10) { 'a'.code.toByte() })))
    }

    // ---------------------------------------------------------------- the gate
    private val port = 5000
    private fun gate(vararg lines: String) = LanProxy.gate(parse(*lines), port, token)

    @Test fun aRequestWithTheSecretCookieAndTheRightHostPasses() {
        assertEquals(LanProxy.Gate.Ok, gate("GET /screen HTTP/1.1", "Host: 127.0.0.1:$port", "Cookie: other=1; jlp=$token"))
        assertEquals(LanProxy.Gate.Ok, gate("POST /x HTTP/1.1", "Host: 127.0.0.1:$port", "Origin: http://127.0.0.1:$port",
            "Cookie: jlp=$token"))
    }

    @Test fun withoutTheSecretNothingPassesAndNothingIsSignedForTheCaller() {
        for (cookie in listOf(null, "jlp=", "jlp=wrong", "jlp=${token}x", "jlp=${token.dropLast(1)}", "x=$token", "JLP=$token")) {
            val lines = mutableListOf("GET /screen HTTP/1.1", "Host: 127.0.0.1:$port")
            if (cookie != null) lines += "Cookie: $cookie"
            assertEquals(cookie, LanProxy.Gate.Forbidden, LanProxy.gate(parse(*lines.toTypedArray()), port, token))
        }
    }

    @Test fun hostAndOriginMustBeExactlyTheProxys() {
        val cookie = "Cookie: jlp=$token"
        for (host in listOf(null, "localhost:$port", "127.0.0.1", "127.0.0.1:${port + 1}", "evil.com", "127.0.0.1:$port.evil.com")) {
            val lines = mutableListOf("GET / HTTP/1.1", cookie)
            if (host != null) lines += "Host: $host"
            assertEquals(host, LanProxy.Gate.Forbidden, LanProxy.gate(parse(*lines.toTypedArray()), port, token))
        }
        for (origin in listOf("http://evil.com", "https://127.0.0.1:$port", "null", "http://127.0.0.1:${port + 1}")) {
            assertEquals(origin, LanProxy.Gate.Forbidden,
                gate("GET / HTTP/1.1", "Host: 127.0.0.1:$port", cookie, "Origin: $origin"))
        }
        assertEquals(LanProxy.Gate.Forbidden, gate("GET / HTTP/1.1", "Host: 127.0.0.1:$port", cookie,
            "Origin: http://127.0.0.1:$port", "Origin: http://evil.com"))
        assertEquals(LanProxy.Gate.Forbidden, gate("GET / HTTP/1.1", "Host: 127.0.0.1:$port", "Host: evil.com", cookie))
    }

    @Test fun theStartRequestSetsTheCookieAndOnlyGoesToAPathOnThePc() {
        val start = "/__start/$token"
        assertEquals(LanProxy.Gate.Start("/"), gate("GET $start HTTP/1.1", "Host: 127.0.0.1:$port"))
        assertEquals(LanProxy.Gate.Start("/app/live"), gate("GET $start?to=%2Fapp%2Flive HTTP/1.1", "Host: 127.0.0.1:$port"))
        for (to in listOf("http://evil.com", "%2F%2Fevil.com", "evil", "%2F__start", "%2Fa%20b")) {
            assertEquals(to, LanProxy.Gate.Bad, gate("GET $start?to=$to HTTP/1.1", "Host: 127.0.0.1:$port"))
        }
        assertEquals(LanProxy.Gate.Forbidden, gate("GET /__start/wrong HTTP/1.1", "Host: 127.0.0.1:$port"))
        assertEquals(LanProxy.Gate.Forbidden, gate("POST $start HTTP/1.1", "Host: 127.0.0.1:$port"))  // GET only
        assertEquals(LanProxy.Gate.Forbidden, gate("GET /__start/$token HTTP/1.1", "Host: evil.com"))
        assertEquals(LanProxy.Gate.Forbidden, gate("GET /__other HTTP/1.1", "Host: 127.0.0.1:$port", "Cookie: jlp=$token"))
    }

    // ---------------------------------------------------------------- what is forwarded
    @Test fun theCallersOwnCredentialsAndRoutingHeadersNeverReachThePc() {
        val parsed = parse(
            "GET /screen HTTP/1.1", "Host: 127.0.0.1:$port", "Cookie: jlp=$token; session=abc", "Authorization: Bearer x",
            "X-Jarvis-Device: attacker", "X-Jarvis-Sig: forged", "X-Forwarded-For: 1.2.3.4", "Forwarded: for=1.2.3.4",
            "Tailscale-User-Login: boss@x", "X-Real-IP: 1.2.3.4", "Proxy-Authorization: y", "Referer: http://x/",
            "Origin: http://127.0.0.1:$port", "Accept: text/html", "User-Agent: wv", "Range: bytes=0-9",
        )
        val sent = String(LanProxy.forwardHead(parsed, endpoint, "DEVICEKEY", mapOf("X-Jarvis-Sig" to "SIG.NONCE.VALUE", "X-Jarvis-Sig2" to "S2")), Charsets.ISO_8859_1)
        assertTrue(sent.startsWith("GET /screen HTTP/1.1\r\nHost: 192.168.1.6:8766\r\n"))
        assertTrue("X-Jarvis-Device: DEVICEKEY\r\n" in sent && "X-Jarvis-Sig: SIG.NONCE.VALUE\r\n" in sent)
        for (leaked in listOf("jlp", "session=abc", "Bearer", "attacker", "forged", "1.2.3.4", "boss@", "Proxy-", "Referer", "Origin")) {
            assertFalse("$leaked leaked", leaked in sent)
        }
        assertTrue("Accept: text/html" in sent && "User-Agent: wv" in sent && "Range: bytes=0-9" in sent)
        assertTrue(sent.endsWith("Connection: close\r\n\r\n"))
        assertEquals(1, Regex("X-Jarvis-Device").findAll(sent).count())
    }

    @Test fun aWebSocketUpgradeStaysAnUpgradeAndKeepsOnlyItsHandshakeHeaders() {
        val parsed = parse(
            "GET /screen/video HTTP/1.1", "Host: 127.0.0.1:$port", "Connection: keep-alive, Upgrade", "Upgrade: websocket",
            "Sec-WebSocket-Key: abc==", "Sec-WebSocket-Version: 13", "Sec-WebSocket-Extensions: permessage-deflate",
            "Cookie: jlp=$token", "Origin: http://127.0.0.1:$port",
        )
        assertTrue(parsed.isWebSocketUpgrade())
        val sent = String(LanProxy.forwardHead(parsed, endpoint, "K", mapOf("X-Jarvis-Sig" to "S")), Charsets.ISO_8859_1)
        assertTrue("Upgrade: websocket\r\nConnection: Upgrade\r\n" in sent)
        assertTrue("Sec-WebSocket-Key: abc==" in sent && "Sec-WebSocket-Version: 13" in sent)
        assertFalse("Cookie" in sent || "Origin" in sent || "keep-alive" in sent)
        assertFalse(parse("GET / HTTP/1.1", "Connection: Upgrade", "Upgrade: h2c").isWebSocketUpgrade())
        assertFalse(parse("GET / HTTP/1.1", "Upgrade: websocket").isWebSocketUpgrade())  // no Connection: Upgrade
    }

    @Test fun aNormalRequestCannotAskForAnUpgradeByItself() {
        val parsed = parse("GET / HTTP/1.1", "Host: x", "Upgrade: websocket", "Sec-WebSocket-Key: k")
        val sent = String(LanProxy.forwardHead(parsed, endpoint, "K", mapOf("X-Jarvis-Sig" to "S")), Charsets.ISO_8859_1)
        assertFalse("Sec-WebSocket-Key" in sent)
        assertTrue(sent.endsWith("Connection: close\r\n\r\n"))
    }

    @Test fun tokensAreLongAndDifferentEachTime() {
        val a = LanProxy.randomToken()
        val b = LanProxy.randomToken()
        assertEquals(64, a.length)
        assertTrue(a != b && a.all { it in "0123456789abcdef" })
    }

    // ---------------------------------------------------------------- the whole thing, with a fake PC on localhost
    private class FakePc(val reply: ByteArray, val echoAfterUpgrade: Boolean = false) : AutoCloseable {
        val server = ServerSocket(0, 5, InetAddress.getByName("127.0.0.1"))
        val seen = AtomicReference<String>("")
        val thread = Thread {
            try {
                while (true) {
                    val socket = server.accept()
                    Thread {
                        try {
                            val (headBytes, _) = LanProxy.readHead(socket.getInputStream()) ?: return@Thread
                            val text = String(headBytes, Charsets.ISO_8859_1)
                            seen.set(text)
                            socket.getOutputStream().apply { write(reply); flush() }
                            if (echoAfterUpgrade) {
                                val buffer = ByteArray(64)
                                val n = socket.getInputStream().read(buffer)
                                if (n > 0) socket.getOutputStream().apply { write("echo:".toByteArray() + buffer.copyOf(n)); flush() }
                            }
                            socket.close()
                        } catch (_: Exception) { }
                    }.start()
                }
            } catch (_: Exception) { }
        }.apply { isDaemon = true; start() }

        override fun close() = server.close()
    }

    private fun proxyTo(pc: FakePc, unreachable: () -> Unit = {}): LanProxy {
        val proxy = LanProxy(endpoint, "DEVICEKEY", { method, path, body -> mapOf("X-Jarvis-Sig2" to "sig-for-$method-$path-${DeviceIdentity.bodyHash(body)}") },
            { Socket().apply { connect(InetSocketAddress("127.0.0.1", pc.server.localPort), 2000) } })
        proxy.onUnreachable = unreachable
        return proxy.start()
    }

    private fun request(proxy: LanProxy, vararg lines: String, body: String = ""): String {
        Socket("127.0.0.1", proxy.port).use { socket ->
            socket.soTimeout = 5000
            val text = head(*lines) + body
            socket.getOutputStream().apply { write(text.toByteArray(Charsets.ISO_8859_1)); flush() }
            return String(socket.getInputStream().readBytes(), Charsets.ISO_8859_1)
        }
    }

    @Test fun roundTripSignsForwardsAndStripsTheCookie() {
        FakePc("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok".toByteArray()).use { pc ->
            val proxy = proxyTo(pc)
            try {
                val answer = request(proxy, "GET /api/v1/screen HTTP/1.1", "Host: 127.0.0.1:${proxy.port}",
                    "Cookie: jlp=${proxy.token}", "Accept: */*")
                assertTrue(answer.startsWith("HTTP/1.1 200 OK") && answer.endsWith("ok"))
                val seen = pc.seen.get()
                assertTrue("sig-for-GET-/api/v1/screen" in seen && "X-Jarvis-Device: DEVICEKEY" in seen)
                assertFalse("jlp" in seen)
            } finally { proxy.stop() }
        }
    }

    @Test fun aRequestWithoutTheSecretIsRefusedAndNeverReachesThePc() {
        FakePc("HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n".toByteArray()).use { pc ->
            val proxy = proxyTo(pc)
            try {
                val answer = request(proxy, "GET /secret HTTP/1.1", "Host: 127.0.0.1:${proxy.port}")
                assertTrue(answer.startsWith("HTTP/1.1 403"))
                assertEquals("", pc.seen.get())
            } finally { proxy.stop() }
        }
    }

    @Test fun theStartRequestSetsAnHttpOnlyStrictCookieAndRedirects() {
        FakePc("HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n".toByteArray()).use { pc ->
            val proxy = proxyTo(pc)
            try {
                val answer = request(proxy, "GET /__start/${proxy.token}?to=%2Fapp%2Flive HTTP/1.1", "Host: 127.0.0.1:${proxy.port}")
                assertTrue(answer.startsWith("HTTP/1.1 302"))
                assertTrue("Location: /app/live" in answer)
                assertTrue("Set-Cookie: jlp=${proxy.token}; Path=/; HttpOnly; SameSite=Strict" in answer)
                assertEquals("", pc.seen.get())
            } finally { proxy.stop() }
        }
    }

    @Test fun aBodyIsForwardedExactlyAndOversizeOrChunkedOnesAreRefused() {
        FakePc("HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n".toByteArray()).use { pc ->
            val proxy = proxyTo(pc)
            try {
                val host = "Host: 127.0.0.1:${proxy.port}"
                val cookie = "Cookie: jlp=${proxy.token}"
                val origin = "Origin: http://127.0.0.1:${proxy.port}"
                val ok = request(proxy, "POST /x HTTP/1.1", host, cookie, origin, "Content-Length: 5", body = "hello")
                assertTrue(ok.startsWith("HTTP/1.1 204"))
                assertTrue("Content-Length: 5" in pc.seen.get())
                assertTrue(request(proxy, "POST /x HTTP/1.1", host, cookie, origin, "Content-Length: 99999999").startsWith("HTTP/1.1 413"))
                assertTrue(request(proxy, "POST /x HTTP/1.1", host, cookie, origin, "Transfer-Encoding: chunked").startsWith("HTTP/1.1 400"))
            } finally { proxy.stop() }
        }
    }

    @Test fun aWebSocketIsPipedBothWaysAfterTheUpgrade() {
        FakePc("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n".toByteArray(),
            echoAfterUpgrade = true).use { pc ->
            val proxy = proxyTo(pc)
            try {
                Socket("127.0.0.1", proxy.port).use { socket ->
                    socket.soTimeout = 5000
                    val text = head("GET /screen/video HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Connection: Upgrade",
                        "Upgrade: websocket", "Sec-WebSocket-Key: abc==", "Sec-WebSocket-Version: 13", "Cookie: jlp=${proxy.token}")
                    socket.getOutputStream().apply { write(text.toByteArray()); flush() }
                    val reader = socket.getInputStream()
                    val first = ByteArray(1024)
                    val n = reader.read(first)
                    assertTrue(String(first, 0, n).startsWith("HTTP/1.1 101"))
                    socket.getOutputStream().apply { write("frame1".toByteArray()); flush() }
                    val buffer = ByteArray(64)
                    var got = ""
                    while (!got.endsWith("frame1")) {
                        val m = reader.read(buffer)
                        if (m < 0) break
                        got += String(buffer, 0, m)
                    }
                    assertTrue(got, got.contains("echo:frame1"))
                }
                assertTrue("Upgrade: websocket" in pc.seen.get() && "sig-for-GET-/screen/video" in pc.seen.get())
            } finally { proxy.stop() }
        }
    }

    @Test fun anUnreachablePcGives502AndTellsTheOwner() {
        var told = false
        val proxy = LanProxy(endpoint, "K", { _, _, _ -> mapOf("X-Jarvis-Sig" to "S") }, { throw java.io.IOException("no route") })
        proxy.onUnreachable = { told = true }
        proxy.start()
        try {
            val answer = request(proxy, "GET /x HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Cookie: jlp=${proxy.token}")
            assertTrue(answer.startsWith("HTTP/1.1 502"))
            assertTrue(told)
        } finally { proxy.stop() }
    }

    @Test fun theProxyListensOnLoopbackOnly() {
        FakePc(ByteArray(0)).use { pc ->
            val proxy = proxyTo(pc)
            try {
                assertNotNull(proxy.port.takeIf { it > 0 })
                assertTrue(proxy.origin.startsWith("http://127.0.0.1:"))
            } finally { proxy.stop() }
        }
    }

    // ---------------------------------------------------------------- a stable port (the page keeps its origin between launches)
    private fun freePort(): Int = ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { it.localPort }

    private fun plainProxy() = LanProxy(endpoint, "K", { _, _, _ -> mapOf("X-Jarvis-Sig" to "S") }, { throw java.io.IOException("not used") })

    @Test fun thePreferredPortIsReusedOnTheNextLaunchWhileTheSecretChanges() {
        val port = freePort()
        val first = plainProxy().start(port)
        val firstToken = first.token
        assertEquals(port, first.port)
        first.stop()
        val second = plainProxy().start(port)
        try {
            assertEquals(port, second.port)
            assertEquals("http://127.0.0.1:$port", second.origin)
            assertTrue(firstToken != second.token)  // a new secret every launch, on the same port
        } finally { second.stop() }
    }

    @Test fun aPortThatIsTakenFallsBackToAFreeOneAndStillWorks() {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { squatter ->
            val proxy = plainProxy().start(squatter.localPort)
            try {
                assertTrue(proxy.port > 0 && proxy.port != squatter.localPort)
                val answer = request(proxy, "GET /x HTTP/1.1", "Host: 127.0.0.1:${proxy.port}")
                assertTrue(answer, answer.startsWith("HTTP/1.1 403"))  // alive, and refusing without the secret
            } finally { proxy.stop() }
        }
    }

    @Test fun anUnusableSavedPortIsIgnored() {
        for (bad in listOf(-5, 0, 1, 80, 1023, 65536, 99999)) {
            val proxy = plainProxy().start(bad)
            try {
                assertTrue(bad.toString(), proxy.port in 1024..65535)
            } finally { proxy.stop() }
        }
    }

    @Test fun thePreferredPortStillBindsLoopbackOnly() {
        val proxy = plainProxy().start(freePort())
        try {
            Socket().use { socket ->
                socket.connect(InetSocketAddress("127.0.0.1", proxy.port), 2000)
                assertTrue(socket.isConnected)
            }
            assertTrue(proxy.origin.startsWith("http://127.0.0.1:"))
            assertTrue(proxy.startUrl().startsWith("http://127.0.0.1:${proxy.port}/__start/"))
        } finally { proxy.stop() }
    }

    // ---------------------------------------------------------------- fixes from the independent review
    @Test fun reviewHeaderInjectionIsRefusedAtTheParser() {
        for (value in listOf("x\n\nPOST /connect/pair HTTP/1.1\nHost: a", "x\rGET /", "x\u0000y", "a\u007fb", "a\u0001b")) {
            assertNull(value, LanProxy.parseHead("GET / HTTP/1.1\r\nUser-Agent: $value\r\n\r\n"))
        }
        assertNull(LanProxy.parseHead("GET /\n HTTP/1.1\r\nHost: x\r\n\r\n"))
        assertNotNull(LanProxy.parseHead("GET / HTTP/1.1\r\nUser-Agent: tab\tis fine\r\n\r\n"))
    }

    @Test fun reviewTheSignedPathIsWhatTheServerVerifies() {
        assertEquals("/a b", LanProxy.signedTarget("/a%20b"))
        assertEquals("/a b?x=%20&y=1", LanProxy.signedTarget("/a%20b?x=%20&y=1"))   // the query stays raw
        assertEquals("/a/b", LanProxy.signedTarget("/a%2Fb"))
        assertEquals("/\u20ac", LanProxy.signedTarget("/%E2%82%AC"))
        assertEquals("/a+b", LanProxy.signedTarget("/a+b"))
        assertEquals("/%zz%4", LanProxy.signedTarget("/%zz%4"))                      // bad escapes are left alone
        assertEquals("/%2", LanProxy.signedTarget("/%2"))
        assertEquals("/plain?q=1", LanProxy.signedTarget("/plain?q=1"))
        assertEquals("/plain", LanProxy.signedTarget("/plain?"))
    }

    @Test fun reviewSigningUsesTheDecodedPathEndToEnd() {
        FakePc("HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray()).use { pc ->
            val proxy = proxyTo(pc)
            try {
                request(proxy, "GET /files/a%20b.txt?x=1 HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Cookie: jlp=${proxy.token}")
                val seen = pc.seen.get()
                assertTrue(seen, "sig-for-GET-/files/a b.txt?x=1" in seen)
                assertTrue(seen.startsWith("GET /files/a%20b.txt?x=1 HTTP/1.1"))  // what is sent stays as the page wrote it
            } finally { proxy.stop() }
        }
    }

    @Test fun reviewClosedPathsAreRefusedBeforeAnythingIsSigned() {
        val cookie = "Cookie: jlp=$token"
        for (path in listOf("/app/login", "/app/login?x=1", "/%61pp/login", "/api/v1/session", "/api/v1/events", "/helper/x",
            "/login", "/local-login", "/app/register")) {
            assertEquals(path, LanProxy.Gate.Forbidden, gate("GET $path HTTP/1.1", "Host: 127.0.0.1:$port", cookie))
        }
        assertEquals(LanProxy.Gate.Ok, gate("GET /app/loginx HTTP/1.1", "Host: 127.0.0.1:$port", cookie))
        assertEquals(LanProxy.Gate.Ok, gate("GET /api/v1/eventsx HTTP/1.1", "Host: 127.0.0.1:$port", cookie))
        assertEquals(LanProxy.Gate.Bad, gate("GET /__start/$token?to=%2Fapp%2Flogin HTTP/1.1", "Host: 127.0.0.1:$port"))
    }

    @Test fun reviewBrowserFetchMetadataAndWritesNeedAnOrigin() {
        val base = arrayOf("Host: 127.0.0.1:$port", "Cookie: jlp=$token")
        for (site in listOf("cross-site", "same-site", "bogus", "")) {
            assertEquals(site, LanProxy.Gate.Forbidden, gate("GET /x HTTP/1.1", *base, "Sec-Fetch-Site: $site"))
        }
        for (site in listOf("same-origin", "none")) assertEquals(LanProxy.Gate.Ok, gate("GET /x HTTP/1.1", *base, "Sec-Fetch-Site: $site"))
        assertEquals(LanProxy.Gate.Forbidden, gate("GET /x HTTP/1.1", *base, "Sec-Fetch-Site: same-origin", "Sec-Fetch-Site: cross-site"))
        for (method in listOf("POST", "PUT", "DELETE")) {
            assertEquals(method, LanProxy.Gate.Forbidden, gate("$method /x HTTP/1.1", *base))  // no Origin: a no-cors form post
            assertEquals(method, LanProxy.Gate.Ok, gate("$method /x HTTP/1.1", *base, "Origin: http://127.0.0.1:$port"))
        }
    }

    @Test fun reviewAStartRedirectCannotUseABackslashOrAWrongToken() {
        assertEquals(LanProxy.Gate.Bad, gate("GET /__start/$token?to=%2F%5Cevil.com HTTP/1.1", "Host: 127.0.0.1:$port"))
        for (wrong in listOf("", token.dropLast(1), token + "x", "0".repeat(64))) {
            assertEquals(wrong, LanProxy.Gate.Forbidden, gate("GET /__start/$wrong HTTP/1.1", "Host: 127.0.0.1:$port"))
        }
    }

    @Test fun reviewASlowHeadIsCutOffByTheOverallDeadline() {
        val slow = object : java.io.InputStream() {
            override fun read(): Int { Thread.sleep(30); return 'a'.code }
        }
        val started = System.nanoTime()
        assertNull(LanProxy.readHead(slow, System.nanoTime() + 150L * 1_000_000))
        assertTrue((System.nanoTime() - started) / 1_000_000 < 1500)
    }

    @Test fun reviewIdleConnectionsCannotFillTheProxy() {
        FakePc("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok".toByteArray()).use { pc ->
            val proxy = proxyTo(pc)
            val idle = mutableListOf<Socket>()
            try {
                repeat(LanProxy.MAX_UNCHECKED) { idle += Socket("127.0.0.1", proxy.port) }
                Thread.sleep(300)
                val refused = request(proxy, "GET /x HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Cookie: jlp=${proxy.token}")
                assertTrue(refused, refused.startsWith("HTTP/1.1 503"))
                idle.forEach { it.close() }
                idle.clear()
                Thread.sleep(300)  // the slots come back as the idle ones end
                val answer = request(proxy, "GET /x HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Cookie: jlp=${proxy.token}")
                assertTrue(answer, answer.startsWith("HTTP/1.1 200"))
            } finally { idle.forEach { try { it.close() } catch (_: Exception) { } }; proxy.stop() }
        }
    }

    @Test fun reviewAnUpgradeThatTheStationAnswersWithAnythingButA101IsNotPiped() {
        FakePc("HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n".toByteArray(),
            echoAfterUpgrade = true).use { pc ->
            val proxy = proxyTo(pc)
            try {
                Socket("127.0.0.1", proxy.port).use { socket ->
                    socket.soTimeout = 5000
                    val text = head("GET /screen/video HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Connection: Upgrade",
                        "Upgrade: websocket", "Sec-WebSocket-Key: abc==", "Sec-WebSocket-Version: 13", "Cookie: jlp=${proxy.token}")
                    socket.getOutputStream().apply { write(text.toByteArray()); flush() }
                    val all = String(socket.getInputStream().readBytes(), Charsets.ISO_8859_1)  // ends: the proxy closed it
                    assertTrue(all, all.startsWith("HTTP/1.1 401"))
                }
            } finally { proxy.stop() }
        }
    }

    @Test fun reviewStoppingTheProxyEndsItsOpenConnections() {
        FakePc("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n".toByteArray(),
            echoAfterUpgrade = false).use { pc ->
            val proxy = proxyTo(pc)
            Socket("127.0.0.1", proxy.port).use { socket ->
                socket.soTimeout = 5000
                val text = head("GET /screen/video HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Connection: Upgrade",
                    "Upgrade: websocket", "Sec-WebSocket-Key: abc==", "Sec-WebSocket-Version: 13", "Cookie: jlp=${proxy.token}")
                socket.getOutputStream().apply { write(text.toByteArray()); flush() }
                val buffer = ByteArray(512)
                assertTrue(String(buffer, 0, socket.getInputStream().read(buffer)).startsWith("HTTP/1.1 101"))
                proxy.stop()
                var ended = false
                try { ended = socket.getInputStream().read() < 0 } catch (_: java.io.IOException) { ended = true }
                assertTrue(ended)
            }
        }
    }

    /** An upstream whose second read side (the one the proxy's return thread asks for) stops the proxy first, as a window
     *  closing or a route change does between the upgrade and the return pipe starting. */
    private class StoppingUpstream(private val onReturnPipe: () -> Unit) : Socket() {
        private val asked = java.util.concurrent.atomic.AtomicInteger(0)
        override fun getInputStream(): java.io.InputStream {
            if (asked.incrementAndGet() == 2) onReturnPipe()
            return super.getInputStream()
        }
    }

    @Test fun stoppingTheProxyJustAfterAnUpgradeNeverKillsTheApp() {
        val failures = java.util.concurrent.CopyOnWriteArrayList<Throwable>()
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { _, error -> failures.add(error) }
        try {
            FakePc("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n".toByteArray()).use { pc ->
                val holder = AtomicReference<LanProxy>()
                val proxy = LanProxy(endpoint, "DEVICEKEY", { method, path, body -> mapOf("X-Jarvis-Sig2" to "sig-for-$method-$path-${DeviceIdentity.bodyHash(body)}") }, {
                    StoppingUpstream { holder.get().stop() }.apply { connect(InetSocketAddress("127.0.0.1", pc.server.localPort), 2000) }
                })
                holder.set(proxy)
                proxy.start()
                Socket("127.0.0.1", proxy.port).use { socket ->
                    socket.soTimeout = 5000
                    val text = head("GET /screen/video HTTP/1.1", "Host: 127.0.0.1:${proxy.port}", "Connection: Upgrade",
                        "Upgrade: websocket", "Sec-WebSocket-Key: abc==", "Sec-WebSocket-Version: 13", "Cookie: jlp=${proxy.token}")
                    socket.getOutputStream().apply { write(text.toByteArray()); flush() }
                    try { socket.getInputStream().readBytes() } catch (_: java.io.IOException) { }
                }
                Thread.sleep(500)
            }
        } finally { Thread.setDefaultUncaughtExceptionHandler(previous) }
        assertTrue("an uncaught exception ended a proxy thread: $failures", failures.isEmpty())
    }
}
