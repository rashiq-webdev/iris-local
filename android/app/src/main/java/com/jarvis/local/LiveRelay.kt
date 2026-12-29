package com.jarvis.local

import android.content.Context
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.IOException
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.util.Base64
import java.util.concurrent.TimeUnit

/**
 * A tiny WebSocket server on this phone's loopback (127.0.0.1) that carries the Iris Live call's signalling to the PC.
 *
 * Why: the LiveKit SDK makes its own connection and cannot sign it with this phone's device key, and the address the PC
 * hands out for LiveKit is a plain ws:// one that Android refuses. The SDK talks to this relay (loopback cleartext is
 * allowed), and the relay opens the same socket to the PC's own `/livekit` relay (jarvis_server/live_relay.py) over HTTPS,
 * signed like every other call. Messages are copied as they are, both ways. Audio does not pass through here: LiveKit
 * sends it straight to the PC's address, as before. One call at a time; [stop] ends everything.
 */
internal class LiveRelay(private val context: Context) {
    @Volatile private var server: ServerSocket? = null
    private val sockets = java.util.Collections.synchronizedSet(mutableSetOf<Socket>())
    private val upstreams = java.util.Collections.synchronizedSet(mutableSetOf<WebSocket>())
    private val trail = java.util.concurrent.ConcurrentLinkedQueue<String>()
    val lastError: String? get() = trail.toList().takeLast(6).joinToString(" > ").ifEmpty { null }
    private fun note(text: String) { trail.add(text); while (trail.size > 12) trail.poll() }

    /** Starts listening; returns the loopback port the SDK should connect to ("ws://127.0.0.1:port"). */
    fun start(): Int {
        Iris.requireSystemTrust(Iris.base)
        val listener = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        server = listener
        Thread({
            while (!listener.isClosed) {
                val client = try { listener.accept() } catch (_: IOException) { break }
                sockets.add(client)
                Thread({ try { serve(client) } catch (e: Exception) { note("relay " + e.javaClass.simpleName + " " + e.message) } finally { close(client) } }, "iris-live-relay").apply { isDaemon = true }.start()
            }
        }, "iris-live-relay-accept").apply { isDaemon = true }.start()
        return listener.localPort
    }

    fun stop() {
        try { server?.close() } catch (_: IOException) { }
        server = null
        synchronized(upstreams) { upstreams.toList() }.forEach { it.cancel() }
        upstreams.clear()
        synchronized(sockets) { sockets.toList() }.forEach { close(it) }
    }

    private fun close(socket: Socket) {
        sockets.remove(socket)
        try { socket.close() } catch (_: IOException) { }
    }

    private fun serve(socket: Socket) {
        val input = DataInputStream(socket.getInputStream().buffered())
        val output = socket.getOutputStream()
        val head = readHead(input) ?: return
                val lines = head.split("\r\n")
        val parts = lines.firstOrNull()?.split(" ") ?: return
        val target = parts.getOrNull(1) ?: return
        val headers = lines.drop(1).mapNotNull { line -> line.indexOf(':').takeIf { it > 0 }?.let { line.substring(0, it).trim().lowercase() to line.substring(it + 1).trim() } }.toMap()
        val key = headers["sec-websocket-key"]
        val path = target.substringBefore('?')
        note(parts[0] + " " + path + (if (key == null) " (no key)" else ""))
        // Only LiveKit's own signalling paths; everything else (its HTTP "validate" probe included) is refused.
        if (parts[0] != "GET" || key == null || !headers["upgrade"].equals("websocket", true) || path !in ALLOWED) {
            output.write("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray()); output.flush(); return
        }
        note("ws " + path)
        val accept = Base64.getEncoder().encodeToString(MessageDigest.getInstance("SHA-1").digest((key + GUID).toByteArray()))
        // The SDK may send its join token as "Authorization: Bearer ..."; the PC's relay wants it as access_token in the URL, and
        // a bearer header would be read there as the desktop app's sign-in, so it is moved into the query and never forwarded.
        val bearer = headers["authorization"]?.removePrefix("Bearer ")?.removePrefix("bearer ")?.trim()
        var query = target.substringAfter('?', "")
        if (!bearer.isNullOrEmpty() && !query.split('&').any { it.startsWith("access_token=") })
            query += (if (query.isEmpty()) "" else "&") + "access_token=" + java.net.URLEncoder.encode(bearer, "UTF-8")
        note("keys " + query.split('&').map { it.substringBefore('=') }.filter { it.isNotEmpty() }.joinToString(",") + (if (bearer.isNullOrEmpty()) "" else " (bearer moved)"))
        val upstreamPath = "/livekit" + path + (if (query.isEmpty()) "" else "?$query")

        class Dial { val done = java.util.concurrent.CountDownLatch(1); @Volatile var status = 0; @Volatile var failed = false }
        val write = Any()
        fun send(opcode: Int, payload: ByteArray) = synchronized(write) { writeFrame(output, opcode, payload) }
        fun dial(routes: SocketRoutes, dial: Dial) = routes.open(upstreamPath, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) { dial.done.countDown() }
            override fun onMessage(webSocket: WebSocket, text: String) { try { send(1, text.toByteArray()) } catch (_: IOException) { webSocket.cancel(); close(socket) } }
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) { try { send(2, bytes.toByteArray()) } catch (_: IOException) { webSocket.cancel(); close(socket) } }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                try { send(8, byteArrayOf((code shr 8).toByte(), code.toByte()) + reason.toByteArray()) } catch (_: IOException) { }
                webSocket.close(code, null); close(socket)
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                note(response?.let { "PC answered ${it.code}" } ?: ("PC " + t.javaClass.simpleName + " " + t.message))
                val connected = dial.done.count == 0L
                dial.status = response?.code ?: -1; dial.failed = true
                dial.done.countDown()
                if (connected) close(socket)   // before that, serve() answers the SDK or tries the next address
            }
        })
        // The SDK hears nothing until one address let the phone in, so trying the next one repeats nothing.
        val routes = SocketRoutes(context, "Iris Live", client, useHome = false)
        var upstream: WebSocket
        while (true) {
            val dial = Dial()
            upstream = try { dial(routes, dial) } catch (e: SocketRoutes.Problem) { note(e.message ?: "no PC"); refuse(output, 502); return }
            upstreams.add(upstream)
            if (dial.done.await(15, TimeUnit.SECONDS) && !dial.failed) break
            upstream.cancel(); upstreams.remove(upstream)
            if (server == null || !dial.failed || !routes.moveOn(dial.status, leaveHome = false)) {
                routes.problem?.let(::note)
                refuse(output, dial.status.takeIf { it > 0 } ?: 502)
                return
            }
        }
        note("PC accepted")
        output.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: $accept\r\n\r\n").toByteArray())
        output.flush()

        // Phone (SDK) -> PC.
        var text = false
        val pieces = ByteArrayOutputStream()
        while (true) {
            val b0 = input.read(); if (b0 < 0) break
            val fin = b0 and 0x80 != 0
            val opcode = b0 and 0x0F
            val b1 = input.readUnsignedByte()
            val masked = b1 and 0x80 != 0
            var length = (b1 and 0x7F).toLong()
            if (length == 126L) length = input.readUnsignedShort().toLong() else if (length == 127L) length = input.readLong()
            if (length < 0 || length > MAX_MESSAGE) break
            val mask = if (masked) ByteArray(4).also { input.readFully(it) } else null
            val data = ByteArray(length.toInt()); input.readFully(data)
            if (mask != null) for (i in data.indices) data[i] = (data[i].toInt() xor mask[i % 4].toInt()).toByte()
            when (opcode) {
                0x8 -> { upstream.close(1000, null); try { send(8, data) } catch (_: IOException) { }; break }
                0x9 -> send(0xA, data)
                0xA -> Unit
                else -> {
                    if (opcode != 0) { pieces.reset(); text = opcode == 1 }
                    pieces.write(data)
                    if (pieces.size() > MAX_MESSAGE) break
                    if (fin) {
                        val whole = pieces.toByteArray(); pieces.reset()
                        if (text) upstream.send(String(whole)) else upstream.send(whole.toByteString())
                    }
                }
            }
        }
        upstream.cancel()
        upstreams.remove(upstream)
    }

    private fun refuse(output: OutputStream, status: Int) {
        output.write("HTTP/1.1 $status Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray()); output.flush()
    }

    private fun readHead(input: DataInputStream): String? {
        val bytes = ByteArrayOutputStream()
        while (bytes.size() < 8192) {
            val c = input.read(); if (c < 0) return null
            bytes.write(c)
            val b = bytes.toByteArray()
            if (b.size >= 4 && b[b.size - 4] == '\r'.code.toByte() && b[b.size - 3] == '\n'.code.toByte() && b[b.size - 2] == '\r'.code.toByte() && b[b.size - 1] == '\n'.code.toByte())
                return String(b, Charsets.ISO_8859_1).trimEnd()
        }
        return null
    }

    private fun writeFrame(out: OutputStream, opcode: Int, payload: ByteArray) {
        val frame = ByteArrayOutputStream(payload.size + 10)
        frame.write(0x80 or opcode)
        when {
            payload.size < 126 -> frame.write(payload.size)
            payload.size < 65536 -> { frame.write(126); frame.write(payload.size shr 8); frame.write(payload.size and 0xFF) }
            else -> { frame.write(127); for (shift in 56 downTo 0 step 8) frame.write(((payload.size.toLong() shr shift) and 0xFF).toInt()) }
        }
        frame.write(payload)
        out.write(frame.toByteArray()); out.flush()
    }

    private companion object {
        const val GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        const val MAX_MESSAGE = 4L * 1024 * 1024
        val ALLOWED = setOf("/rtc", "/rtc/v1")
        val client: OkHttpClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false).readTimeout(0, TimeUnit.MILLISECONDS).pingInterval(20, TimeUnit.SECONDS).build()
    }
}
