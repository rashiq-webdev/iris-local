package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File
import java.net.ServerSocket
import java.security.KeyStore
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket

/**
 * Real TLS on the loopback, with two self-signed certificates (A is "the PC", B is "something in the middle"). This is the
 * phone's side of a man-in-the-middle simulation: what the phone does when the certificate at a pinned address is not the
 * pinned one, and what it sends before the owner has compared anything. It does not test a real network attack.
 */
class PairingTlsTest {
    private val fpA = "CC220F020B7C252C3E1EF0D52728C429FE32218621F17115B693BD96144676CF"
    private val fpB = "A67F95A1AD50750DE17743C019CFA1E909A70176DA0E466A17E2B89EA20F1088"

    private class Server(file: String, val onRequest: (String) -> String = { """{"ok":true}""" }) : AutoCloseable {
        val received = java.util.concurrent.CopyOnWriteArrayList<String>()
        val handshakes = java.util.concurrent.atomic.AtomicInteger()
        private val socket: SSLServerSocket
        val port: Int

        init {
            val bytes = (File("src/test/resources/$file").takeIf { it.isFile } ?: File("app/src/test/resources/$file")).readBytes()
            val store = KeyStore.getInstance("PKCS12").apply { load(bytes.inputStream(), "test".toCharArray()) }
            val keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(store, "test".toCharArray()) }
            val context = SSLContext.getInstance("TLS").apply { init(keys.keyManagers, null, null) }
            socket = context.serverSocketFactory.createServerSocket(0, 5, java.net.InetAddress.getByName("127.0.0.1")) as SSLServerSocket
            port = socket.localPort
            Thread {
                while (!socket.isClosed) {
                    val client = try { socket.accept() as SSLSocket } catch (_: Exception) { break }
                    Thread {
                        try {
                            client.soTimeout = 3000
                            client.startHandshake()
                            handshakes.incrementAndGet()
                            val head = client.getInputStream().bufferedReader().readLine() ?: ""
                            received.add(head)
                            val body = onRequest(head)
                            client.getOutputStream().write(
                                ("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ${body.length}\r\nConnection: close\r\n\r\n$body").toByteArray())
                            client.getOutputStream().flush()
                        } catch (_: Exception) {
                        } finally { try { client.close() } catch (_: Exception) {} }
                    }.start()
                }
            }.start()
        }

        override fun close() { socket.close() }
    }

    @Test fun lookingAtACertificateSendsNothingAndReturnsItsFingerprint() {
        Server("pair-cert-a.p12").use { server ->
            assertEquals(fpA, CertCapture.fetch("127.0.0.1", server.port))
            Thread.sleep(300)
            assertEquals("the handshake is aborted: no request is ever sent", emptyList<String>(), server.received.toList())
            assertEquals(0, server.handshakes.get())
        }
        Server("pair-cert-b.p12").use { server -> assertEquals(fpB, CertCapture.fetch("127.0.0.1", server.port)) }
    }

    @Test fun theCheckCodeComesFromTheCertificateTheServerShowed() {
        Server("pair-cert-a.p12").use { a ->
            Server("pair-cert-b.p12").use { b ->
                val shownByPc = PairingProof.checkCode(fpA)
                assertEquals(shownByPc, PairingProof.checkCode(CertCapture.fetch("127.0.0.1", a.port)!!))
                assertNotEquals("a man in the middle's certificate gives another code", shownByPc,
                    PairingProof.checkCode(CertCapture.fetch("127.0.0.1", b.port)!!))
            }
        }
    }

    @Test fun aPinnedRequestReachesThePcWithThePinnedCertificate() {
        Server("pair-cert-a.p12").use { server ->
            val reply = Jarvis.send("https://127.0.0.1:${server.port}/connect/pair/begin", "POST", "{}".toByteArray(), "application/json",
                null, null, 5_000, null, "/connect/pair/begin", followRedirects = false, pin = fpA)
            assertEquals(200, reply.status)
            assertTrue(server.received.single().startsWith("POST /connect/pair/begin"))
        }
    }

    @Test fun aDifferentCertificateAtAPinnedAddressIsRefusedBeforeAnythingIsSent() {
        Server("pair-cert-b.p12").use { middle ->
            try {
                Jarvis.send("https://127.0.0.1:${middle.port}/connect/pair", "POST", """{"proof":"x"}""".toByteArray(), "application/json",
                    null, null, 5_000, null, "/connect/pair", followRedirects = false, pin = fpA)
                fail("a request was accepted by a server with another certificate")
            } catch (error: Jarvis.PinMismatch) {
                assertTrue(error.message!!.contains("127.0.0.1:${middle.port}"))
            }
            Thread.sleep(300)
            assertEquals("the middle never saw the request", emptyList<String>(), middle.received.toList())
        }
    }

    /** The live view on the home Wi-Fi (LiveRoute): same rule, through OkHttp. */
    @Test fun theLiveViewOnlyTalksToThePairedPcAtHome() {
        fun ask(port: Int) = LiveRoute.homeClient(okhttp3.OkHttpClient(), LanClient.Endpoint("127.0.0.1", port, fpA))
            .newCall(okhttp3.Request.Builder().url("https://127.0.0.1:$port/screen/video?q=low").build()).execute().use { it.code }
        Server("pair-cert-a.p12").use { pc ->
            assertEquals(200, ask(pc.port))
            assertTrue(pc.received.single().startsWith("GET /screen/video?q=low"))
        }
        Server("pair-cert-b.p12").use { middle ->
            try { ask(middle.port); fail("another certificate was accepted") } catch (_: javax.net.ssl.SSLException) { }
            Thread.sleep(300)
            assertEquals(emptyList<String>(), middle.received.toList())
        }
    }

    @Test fun theSystemStoreIsNeverAFallbackForAPinnedAddress() {
        // A self-signed certificate pinned by its fingerprint works; the same server without the pin is refused by the system store.
        Server("pair-cert-a.p12").use { server ->
            try {
                Jarvis.send("https://127.0.0.1:${server.port}/x", "GET", null, "application/json", null, null, 5_000, null, "/x")
                fail("the system store accepted a self-signed certificate")
            } catch (error: javax.net.ssl.SSLException) {
                assertNull("only pinned addresses give PinMismatch", error as? Jarvis.PinMismatch)
            }
        }
    }
}
