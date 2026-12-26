package com.jarvis.local

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.Semaphore
import javax.net.ssl.SSLSocket

/**
 * The PC-screen window over the home network. The page is a web page the window loads from the PC; the home-network
 * listener refuses cookies and the page's sign-in, and wants every request signed by this phone's Keystore key, which a
 * web page cannot do. So the window loads the page from this loopback proxy instead: it signs each request and forwards
 * it over the pinned home connection (LanClient), exactly as native calls do. Docs: docs/connect/LAN_WEB_PROXY.md.
 *
 * Any app on the phone can reach 127.0.0.1, so unless gated this would be a way to use this phone's key. Hence:
 *  - the upstream is fixed to the pinned endpoint (the request never names a destination);
 *  - every request needs this launch's random secret, held in an HttpOnly cookie the proxy sets on one `/__start/<secret>`
 *    request (the page builds its socket URLs from location, so a path prefix could not carry it), and the exact `Host`
 *    and (when sent) `Origin` of the proxy;
 *  - only an allow-list of request headers is forwarded (no Cookie, Authorization, forwarded or Jarvis headers from the
 *    caller: the proxy adds its own device key and fresh signature), one request per connection, `Content-Length` bodies
 *    only, a capped head and body, a capped number of connections.
 */
class LanProxy(
    private val endpoint: LanClient.Endpoint,
    private val deviceKey: String,
    private val sign: (method: String, path: String, body: ByteArray) -> Map<String, String>,
    private val connect: (LanClient.Endpoint) -> Socket = { pinnedSocket(it) },
) {
    val token: String = randomToken()
    @Volatile var onUnreachable: (() -> Unit)? = null
    @Volatile private var server: ServerSocket? = null
    private val slots = Semaphore(MAX_CONNECTIONS)
    private val unchecked = Semaphore(MAX_UNCHECKED)  // connections that have not passed the gate yet
    private val open = java.util.Collections.newSetFromMap(java.util.concurrent.ConcurrentHashMap<Socket, Boolean>())

    val port: Int get() = server?.localPort ?: 0
    val origin: String get() = "http://127.0.0.1:$port"

    /** The URL the window loads first: it sets the cookie and goes on to [to] (a path on the PC, "/" by default). */
    fun startUrl(to: String = "/"): String = "$origin/__start/$token" + if (to == "/") "" else "?to=" + java.net.URLEncoder.encode(to, "UTF-8")

    /** [preferredPort]: the port this proxy used last time, so the page's origin (and what it saves for itself: the
     *  Touch/Trackpad choice, the last tab) is the same on every launch. If something else holds it, a free port is used. */
    fun start(preferredPort: Int = 0): LanProxy {
        val socket = bind(preferredPort)
        server = socket
        Thread({
            while (!socket.isClosed) {
                val client = try { socket.accept() } catch (_: Exception) { if (socket.isClosed) break else continue }
                if (!slots.tryAcquire()) { reply(client, 503, "busy"); continue }
                if (!unchecked.tryAcquire()) { slots.release(); reply(client, 503, "busy"); continue }
                open.add(client)
                val gated = java.util.concurrent.atomic.AtomicBoolean(false)
                try {
                    Thread({
                        try { handle(client) { if (gated.compareAndSet(false, true)) unchecked.release() } } catch (_: Exception) { } finally {
                            if (gated.compareAndSet(false, true)) unchecked.release()
                            open.remove(client)
                            try { client.close() } catch (_: Exception) { }
                            slots.release()
                        }
                    }, "lan-proxy").apply { isDaemon = true }.start()
                } catch (_: Throwable) {  // no thread to be had: give the slots back and keep serving
                    if (gated.compareAndSet(false, true)) unchecked.release()
                    open.remove(client)
                    slots.release()
                    reply(client, 503, "busy")
                }
            }
        }, "lan-proxy-accept").apply { isDaemon = true }.start()
        return this
    }

    private fun bind(preferredPort: Int): ServerSocket {
        val loopback = InetAddress.getByName("127.0.0.1")  // loopback only, always
        if (preferredPort in 1024..65535) {
            try { return ServerSocket(preferredPort, 50, loopback) } catch (_: java.io.IOException) { }  // taken: any free port
        }
        return ServerSocket(0, 50, loopback)
    }

    fun stop() {
        try { server?.close() } catch (_: Exception) { }
        server = null
        for (socket in open.toList()) { try { socket.close() } catch (_: Exception) { } }  // pipes end with the proxy
        open.clear()
    }

    // ------------------------------------------------------------------------------------------ one connection
    private fun handle(client: Socket, passedGate: () -> Unit) {
        client.soTimeout = HEAD_READ_MS
        val input = client.getInputStream()
        val deadline = System.nanoTime() + HEAD_TOTAL_MS * 1_000_000L  // slowloris: the whole head within this, not per byte
        val (headBytes, extra) = readHead(input, deadline) ?: return reply(client, 400, "bad request")
        val head = parseHead(String(headBytes, Charsets.ISO_8859_1)) ?: return reply(client, 400, "bad request")
        when (val verdict = gate(head, port, token)) {
            is Gate.Start -> return startResponse(client, verdict.to)
            Gate.Forbidden -> return reply(client, 403, "forbidden")
            Gate.Bad -> return reply(client, 400, "bad request")
            Gate.Ok -> passedGate()
        }
        client.soTimeout = BODY_READ_MS
        val length = head.contentLength() ?: return reply(client, 400, "bad request")
        if (length > MAX_BODY) return reply(client, 413, "too large")
        val body = readBody(input, extra, length) ?: return reply(client, 400, "bad request")
        val upgrade = head.isWebSocketUpgrade()
        val upstream = try { connect(endpoint) } catch (error: Exception) {
            onUnreachable?.invoke()
            return reply(client, 502, "the PC did not answer on the home network")
        }
        try {
            val signature = sign(head.method, signedTarget(head.target), body)
            val out = upstream.getOutputStream()
            out.write(forwardHead(head, endpoint, deviceKey, signature))
            out.write(body)
            out.flush()
            client.soTimeout = if (upgrade) 0 else RESPONSE_TIMEOUT_MS
            upstream.soTimeout = if (upgrade) 0 else RESPONSE_TIMEOUT_MS
            if (upgrade) {
                // Only a real 101 turns this into a pipe; anything else is relayed and ends (no follow-up requests).
                upstream.soTimeout = UPGRADE_ANSWER_MS
                val answer = readHead(upstream.getInputStream(), System.nanoTime() + UPGRADE_ANSWER_MS * 1_000_000L)
                    ?: return reply(client, 502, "the PC did not answer")
                client.getOutputStream().apply { write(answer.first); flush() }
                if (!String(answer.first, 0, minOf(answer.first.size, 16), Charsets.ISO_8859_1).startsWith("HTTP/1.1 101")) {
                    upstream.soTimeout = REFUSED_UPGRADE_MS  // relay what follows (a short error body), then end
                    return pipe(upstream.getInputStream(), client.getOutputStream())
                }
                upstream.soTimeout = 0
                client.keepAlive = true
                upstream.keepAlive = true  // a vanished peer must not hold a slot forever
                val back = Thread({
                    // The window or stop() may have closed either socket already: asking a closed socket for its stream
                    // throws, and on this thread nothing else would catch it (it ended the whole app on 2026-12-05).
                    try { pipe(upstream.getInputStream(), client.getOutputStream()) } catch (_: Exception) { } finally { closeBoth(client, upstream) }
                }, "lan-proxy-up").apply { isDaemon = true }
                back.start()
                pipe(input, out)  // the page's frames to the PC, until either side closes
                closeBoth(client, upstream)
            } else {
                pipe(upstream.getInputStream(), client.getOutputStream())
            }
        } finally {
            try { upstream.close() } catch (_: Exception) { }
        }
    }

    private fun startResponse(client: Socket, to: String) {
        val text = "HTTP/1.1 302 Found\r\nLocation: $to\r\nSet-Cookie: $COOKIE=$token; Path=/; HttpOnly; SameSite=Strict\r\n" +
            "Cache-Control: no-store\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        client.getOutputStream().apply { write(text.toByteArray(Charsets.ISO_8859_1)); flush() }
    }

    private fun reply(client: Socket, status: Int, message: String) {
        try {
            val body = message.toByteArray()
            val text = "HTTP/1.1 $status $message\r\nContent-Type: text/plain\r\nContent-Length: ${body.size}\r\nCache-Control: no-store\r\n" +
                "Connection: close\r\n\r\n"
            client.getOutputStream().apply { write(text.toByteArray(Charsets.ISO_8859_1)); write(body); flush() }
        } catch (_: Exception) { }
        try { client.close() } catch (_: Exception) { }
    }

    private fun closeBoth(a: Socket, b: Socket) {
        try { a.close() } catch (_: Exception) { }
        try { b.close() } catch (_: Exception) { }
    }

    // ------------------------------------------------------------------------------------------ pure parts (tested)
    class Head(val method: String, val target: String, val headers: List<Pair<String, String>>) {
        fun all(name: String) = headers.filter { it.first.equals(name, ignoreCase = true) }.map { it.second }
        fun one(name: String): String? = all(name).singleOrNull()

        /** The body length: 0 without Content-Length; null when it is invalid, repeated or the body is chunked. */
        fun contentLength(): Long? {
            if (all("transfer-encoding").isNotEmpty()) return null
            val values = all("content-length")
            if (values.isEmpty()) return 0
            val value = values.singleOrNull()?.trim() ?: return null
            return if (value.isNotEmpty() && value.all { it in '0'..'9' } && value.length <= 10) value.toLong() else null
        }

        fun isWebSocketUpgrade(): Boolean =
            one("upgrade")?.trim().equals("websocket", ignoreCase = true) &&
                all("connection").any { it.split(',').any { part -> part.trim().equals("upgrade", ignoreCase = true) } }
    }

    sealed class Gate {
        data class Start(val to: String) : Gate()
        object Ok : Gate()
        object Forbidden : Gate()
        object Bad : Gate()
    }

    companion object {
        const val COOKIE = "jlp"
        const val MAX_HEAD = 16 * 1024
        const val MAX_BODY = 8L * 1024 * 1024
        const val MAX_CONNECTIONS = 48
        const val MAX_UNCHECKED = 12  // connections still reading their head: a flood of them cannot fill every slot
        const val HEAD_READ_MS = 2_000
        const val HEAD_TOTAL_MS = 5_000
        const val BODY_READ_MS = 15_000
        const val UPGRADE_ANSWER_MS = 10_000
        const val REFUSED_UPGRADE_MS = 2_000
        const val RESPONSE_TIMEOUT_MS = 60_000
        /** What the PC's home listener refuses anyway (connect_lan.CLOSED): never even signed here. */
        private val CLOSED = listOf("/login", "/local-login", "/app/login", "/app/register", "/api/v1/session",
            "/api/v1/events", "/helper/")
        private val METHODS = setOf("GET", "HEAD", "POST", "PUT", "DELETE")

        /** The only request headers that pass to the PC. */
        private val FORWARDED = setOf(
            "accept", "accept-encoding", "accept-language", "cache-control", "content-type", "if-none-match",
            "if-modified-since", "pragma", "range", "user-agent",
        )
        private val WEBSOCKET = setOf("sec-websocket-key", "sec-websocket-version", "sec-websocket-protocol",
            "sec-websocket-extensions")

        private val random = SecureRandom()

        fun randomToken(): String = ByteArray(32).also(random::nextBytes).joinToString("") { "%02x".format(it) }

        fun pinnedSocket(endpoint: LanClient.Endpoint): Socket {
            val socket = LanClient.pinnedFactory(endpoint.fingerprint).createSocket() as SSLSocket
            try {
                socket.connect(InetSocketAddress(endpoint.host, endpoint.port), 2_000)
                socket.soTimeout = 5_000
                socket.startHandshake()  // the pin is checked here: a different certificate throws
            } catch (error: Exception) {
                try { socket.close() } catch (_: Exception) { }
                throw error
            }
            return socket
        }

        /** The request head and whatever of the body arrived with it; null if it is too long or the stream ended. */
        fun readHead(input: InputStream, deadlineNanos: Long = Long.MAX_VALUE): Pair<ByteArray, ByteArray>? {
            val buffer = ByteArrayOutputStream()
            val end = byteArrayOf(13, 10, 13, 10)
            var matched = 0
            while (buffer.size() < MAX_HEAD) {
                if (System.nanoTime() > deadlineNanos) return null
                val next = try { input.read() } catch (_: java.io.IOException) { return null }
                if (next < 0) return null
                buffer.write(next)
                matched = if (next == end[matched].toInt() and 0xFF) matched + 1 else if (next == 13) 1 else 0
                if (matched == 4) return buffer.toByteArray() to ByteArray(0)
            }
            return null
        }

        fun readBody(input: InputStream, extra: ByteArray, length: Long): ByteArray? {
            if (length == 0L) return ByteArray(0)
            val out = ByteArrayOutputStream(length.toInt())
            out.write(extra)
            val chunk = ByteArray(8192)
            while (out.size() < length) {
                val n = input.read(chunk, 0, minOf(chunk.size.toLong(), length - out.size()).toInt())
                if (n < 0) return null
                out.write(chunk, 0, n)
            }
            return out.toByteArray()
        }

        fun parseHead(text: String): Head? {
            if (!text.endsWith("\r\n\r\n")) return null
            // A bare CR/LF/NUL inside a line would be read as a line end by a lenient parser at the PC (injection).
            if (text.any { (it.code < 0x20 && it != '\r' && it != '\n' && it != '\t') || it.code == 0x7F }) return null
            if (text.removeSuffix("\r\n\r\n").let { Regex("\r(?!\n)|(?<!\r)\n").containsMatchIn(it) }) return null
            val lines = text.removeSuffix("\r\n\r\n").split("\r\n")
            val first = lines.first().split(' ')
            if (first.size != 3 || first[2] != "HTTP/1.1") return null
            val method = first[0]
            val target = first[1]
            if (method !in METHODS || target.length > 4096 || !target.startsWith("/") || target.startsWith("//") ||
                target.any { it.code < 0x21 || it.code > 0x7E }) return null
            val headers = lines.drop(1).map { line ->
                val colon = line.indexOf(':')
                if (colon <= 0 || line[0] == ' ' || line[0] == '\t') return null  // no folded or empty header names
                val name = line.substring(0, colon)
                if (name.any { it.code <= 0x20 || it.code > 0x7E }) return null
                name to line.substring(colon + 1).trim()
            }
            return Head(method, target, headers)
        }

        private fun sameSecret(a: String, b: String) =
            MessageDigest.isEqual(a.toByteArray(Charsets.UTF_8), b.toByteArray(Charsets.UTF_8))

        private fun cookieOf(head: Head): String? =
            head.all("cookie").flatMap { it.split(';') }.map { it.trim() }
                .firstOrNull { it.startsWith("$COOKIE=") }?.removePrefix("$COOKIE=")

        /** May this request be forwarded? Start: the one request that sets the cookie. */
        fun gate(head: Head, port: Int, token: String): Gate {
            if (head.one("host") != "127.0.0.1:$port") return Gate.Forbidden
            val origin = head.all("origin")
            if (origin.size > 1 || (origin.size == 1 && origin[0] != "http://127.0.0.1:$port")) return Gate.Forbidden
            val site = head.all("sec-fetch-site")  // a browser says where a request came from: only this page itself
            if (site.size > 1 || (site.size == 1 && site[0] != "same-origin" && site[0] != "none")) return Gate.Forbidden
            if (head.method != "GET" && head.method != "HEAD" && origin.isEmpty()) return Gate.Forbidden
            val prefix = "/__start/"
            if (head.method == "GET" && head.target.startsWith(prefix)) {
                val candidate = head.target.removePrefix(prefix).substringBefore('?')
                if (!sameSecret(candidate, token)) return Gate.Forbidden
                val to = head.target.substringAfter('?', "").split('&').firstOrNull { it.startsWith("to=") }
                    ?.removePrefix("to=")?.let { java.net.URLDecoder.decode(it, "UTF-8") } ?: "/"
                return if (to.startsWith("/") && !to.startsWith("//") && !to.startsWith("/__") && '\\' !in to &&
                    to.none { it.code < 0x21 || it.code > 0x7E } && !closedPath(to)) Gate.Start(to) else Gate.Bad
            }
            if (head.target.startsWith("/__") || closedPath(head.target)) return Gate.Forbidden
            val cookie = cookieOf(head) ?: return Gate.Forbidden
            return if (sameSecret(cookie, token)) Gate.Ok else Gate.Forbidden
        }

        fun closedPath(target: String): Boolean {
            val path = percentDecode(target.substringBefore('?'))
            return CLOSED.any { path == it || path.startsWith("$it/") || (it.endsWith("/") && path.startsWith(it)) }
        }

        /** Percent-decoding as the PC's server does it for the path ('+' stays '+', bad escapes stay as they are). */
        fun percentDecode(text: String): String {
            val bytes = ByteArrayOutputStream()
            var i = 0
            while (i < text.length) {
                val c = text[i]
                val hex = if (c == '%' && i + 2 < text.length) text.substring(i + 1, i + 3) else null
                val value = if (hex != null && hex.all { it in '0'..'9' || it in 'a'..'f' || it in 'A'..'F' }) hex.toInt(16) else null
                if (value != null) { bytes.write(value); i += 3 }
                else { bytes.write(c.toString().toByteArray(Charsets.UTF_8)); i += 1 }
            }
            return String(bytes.toByteArray(), Charsets.UTF_8)
        }

        /** What the PC verifies: the DECODED path plus the raw query (connect_identity.path_of). */
        fun signedTarget(target: String): String {
            val query = target.substringAfter('?', "")
            val path = percentDecode(target.substringBefore('?'))
            return if (target.contains('?') && query.isNotEmpty()) "$path?$query" else path
        }

        /** The head sent to the PC: its own Host, this phone's device key and a fresh signature, an allow-list of the
         *  caller's headers, and `Connection: close` (an upgrade stays an upgrade). */
        fun forwardHead(head: Head, endpoint: LanClient.Endpoint, deviceKey: String, signature: Map<String, String>): ByteArray {
            val upgrade = head.isWebSocketUpgrade()
            val text = StringBuilder("${head.method} ${head.target} HTTP/1.1\r\n")
            text.append("Host: ${endpoint.host}:${endpoint.port}\r\n")
            text.append("X-Jarvis-Device: ").append(deviceKey).append("\r\n")
            for ((name, value) in signature) text.append(name).append(": ").append(value).append("\r\n")
            for ((name, value) in head.headers) {
                val lower = name.lowercase()
                if (lower in FORWARDED || (upgrade && lower in WEBSOCKET) || lower == "content-length") {
                    text.append(name).append(": ").append(value).append("\r\n")
                }
            }
            if (upgrade) text.append("Upgrade: websocket\r\nConnection: Upgrade\r\n") else text.append("Connection: close\r\n")
            text.append("\r\n")
            return text.toString().toByteArray(Charsets.ISO_8859_1)
        }

        private fun pipe(from: InputStream, to: OutputStream) {
            val buffer = ByteArray(16 * 1024)
            try {
                while (true) {
                    val n = from.read(buffer)
                    if (n < 0) break
                    to.write(buffer, 0, n)
                    to.flush()
                }
            } catch (_: Exception) { }
        }
    }
}
