package com.jarvis.local

import android.content.Context
import android.net.ConnectivityManager
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Which address a live socket (PC screen, camera, microphone, sound, talk, Iris Live) uses, and which one it tries next. The same
 * order as every other call (RoutePlan): the home Wi-Fi once proven, then the address that last worked, then the saved address,
 * then the PC's other addresses. Before, sockets only knew the home Wi-Fi and the saved address: with the tunnel saved and only
 * Tailscale up, ordinary calls worked and the live screen said "Couldn't reach your PC".
 *
 * The next address is tried only when the connection never opened, so nothing the owner sent can arrive twice. An answer (any HTTP
 * status or close code) is the PC's answer and the same everywhere; a wrong certificate at a pinned address stops the search.
 * Every try is signed again and trusts only what its own address may: the pinned certificate, or the system store.
 *
 * One object per stream, used from one thread at a time ([moveOn] after the listener's end was handed to that thread).
 */
internal class SocketRoutes(private val what: String, private val client: OkHttpClient, private val phone: Phone, private val useHome: Boolean = true) {
    constructor(context: Context, what: String, client: OkHttpClient, useHome: Boolean = true) :
        this(what, client, AndroidPhone(context.applicationContext), useHome)

    /** What the phone knows about its PC, read together, so one PC's key never goes to another PC's address. */
    class Target(val saved: String, val key: String, val home: LanClient.Endpoint?, val told: JSONObject, val homeAllowed: Boolean = true)

    /** What this needs from the phone (a seam for the tests, which run real TLS sockets without Android). */
    interface Phone {
        fun target(): Target?
        fun pinFor(address: String): String?
        /** `always`: a home-network or pinned address; otherwise only tunnel addresses are signed (Iris.vpnSignature). */
        fun sign(url: String, path: String, always: Boolean): Map<String, String>
        fun offline(): Boolean
        fun lastWorked(): Pair<String?, Long>
        fun worked(kind: String, address: String)
        fun leftHome(refused: Boolean)
        fun failedEverywhere()
    }

    /** Something to tell the owner, in plain words. */
    class Problem(message: String) : java.io.IOException(message)

    private class Try(val address: String, val home: Boolean, val others: Int) {
        @Volatile var opened = false
        @Volatile var error: Throwable? = null
    }

    private var now: Try? = null
    private var key: String? = null
    private val failed = linkedMapOf<String, Throwable?>()   // addresses that did not open in this search
    private var toldAt = 0L

    var homeFailures = 0; private set

    /** Why the last search ended without a connection, for the owner; null when the PC itself answered. */
    var problem: String? = null; private set

    /** The current or last try is over the home Wi-Fi. */
    val onHome get() = now?.home == true

    /** The last try got as far as an open connection. */
    val opened get() = now?.opened == true

    /** The owner started it again: every address gets a new chance. */
    fun reset() { homeFailures = 0; failed.clear(); problem = null; now = null }

    /** Open `path` ("/screen/ws?q=low") at the best address not tried yet. Throws [Problem] when there is nothing to connect to.
     *  `expected`: the key this belongs to, when the caller was already dealing with one PC. */
    fun open(path: String, listener: WebSocketListener, expected: String? = null): WebSocket {
        problem = null
        val target = phone.target()?.takeIf { expected == null || it.key == expected } ?: throw Problem("The PC changed. Try again.")
        if (target.saved.isEmpty()) throw Problem("Set the PC address first.")
        if (key != target.key) { failed.clear(); homeFailures = 0; key = target.key }   // another PC: nothing learned is about it
        val home = target.home?.takeIf { useHome && homeFailures < LiveRoute.MAX_HOME_FAILURES }
        val left = plan(target).filter { it !in failed }
        val address = home?.base ?: left.firstOrNull() ?: throw Problem(unreachable(failed.keys.toList())).also { failed.clear() }
        val mine = Try(address, home != null, left.size - 1)
        now = mine
        // Never the address itself in the log, only its kind.
        LanClient.note("$what over ${if (home != null) "the home Wi-Fi" else RoutePlan.kindOf(address)}")
        val url = url(address, path)
        val signed = url.encodedPath + (url.encodedQuery?.let { "?$it" } ?: "")
        val pin = if (home != null) home.fingerprint else phone.pinFor(address)
        val builder = Request.Builder().url(url).header("X-Jarvis-Device", target.key)
        phone.sign(url.toString(), signed, always = pin != null).forEach { (name, value) -> builder.header(name, value) }
        val via = if (home != null) LiveRoute.homeClient(client, home) else clientFor(client, pin, more = mine.others > 0)
        return via.newWebSocket(builder.build(), Watch(mine, listener))
    }

    private fun plan(target: Target): List<String> {
        val (lastOk, at) = phone.lastWorked()
        val all = RoutePlan.planFor(target.saved, target.key, null, target.told, true, lastOk, at, System.currentTimeMillis())
        // "Private link only": a home-network address is not used while the PC has any other.
        return if (target.homeAllowed) all else all.filter { RoutePlan.kindOf(it) != RoutePlan.HOME }.ifEmpty { all }
    }

    /**
     * The connection ended with `code` (an HTTP status, a close code, or -1 for none). True: open again at once, there is another
     * way to try. False: it is over; [problem] says why when no address let the phone in. `leaveHome`: the caller's own rule for
     * giving up the home Wi-Fi.
     */
    fun moveOn(code: Int, leaveHome: Boolean): Boolean {
        val mine = now ?: return false
        if (mine.home) {
            if (!leaveHome) { failed.clear(); return false }
            homeFailures++
            if (!mine.opened && neverAnswered(code)) failed[mine.address] = mine.error   // it may be the saved address too: once is enough
            LanClient.note("$what left the home Wi-Fi: code $code")
            phone.leftHome(refused = code == 403 || code == 4403)
            return true
        }
        if (mine.opened || !neverAnswered(code)) { failed.clear(); return false }
        val error = mine.error
        if (error != null && Iris.causedByPin(error)) {
            failed.clear()
            problem = Iris.PinMismatch(LanClient.authorityOf(mine.address) ?: "this address").message
            return false
        }
        failed[mine.address] = error
        LanClient.note("$what did not open over ${RoutePlan.kindOf(mine.address)}: ${error?.javaClass?.simpleName}; ${mine.others} left")
        if (mine.others > 0) return true
        problem = when {
            phone.offline() -> OFFLINE
            failed.values.all { it != null && badCertificate(it) } -> "Your PC's address answered without a valid certificate, so this phone did not connect. Check the date on this phone and the PC's connection setup."
            else -> unreachable(failed.keys)
        }
        failed.clear()   // the next search starts from the beginning
        phone.failedEverywhere()
        return false
    }

    /** Remembers the opening and the error of one try; everything else goes straight to the stream's own listener. */
    private inner class Watch(private val mine: Try, private val to: WebSocketListener) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            mine.opened = true
            worked()
            to.onOpen(webSocket, response)
        }
        // Ordinary calls (taps on the live screen) start at the address that last worked, for a few minutes after it did: an open
        // stream keeps that fresh, so a tap after a long look doesn't wait for a dead saved address.
        override fun onMessage(webSocket: WebSocket, text: String) { keep(); to.onMessage(webSocket, text) }
        override fun onMessage(webSocket: WebSocket, bytes: ByteString) { keep(); to.onMessage(webSocket, bytes) }
        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) = to.onClosing(webSocket, code, reason)
        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = to.onClosed(webSocket, code, reason)
        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            mine.error = t
            to.onFailure(webSocket, t, response)
        }
        private fun keep() { if (System.nanoTime() - toldAt > KEEP_NS) worked() }
        private fun worked() {
            toldAt = System.nanoTime()
            phone.worked(if (mine.home) RoutePlan.HOME else RoutePlan.kindOf(mine.address), mine.address)
        }
    }

    companion object {
        /** An upgrade that gets no answer counts as "did not open" after this long (OkHttp drops the limit once the socket is open). */
        const val ANSWER_MS = 10_000L
        private const val KEEP_NS = 60_000_000_000L
        const val OFFLINE = "This phone has no network. Turn on Wi-Fi or mobile data."

        /** No HTTP status and no close code came back: nobody answered. */
        fun neverAnswered(code: Int) = code <= 0

        fun url(address: String, path: String): HttpUrl {
            require(address.toHttpUrl().isHttps)
            return (address + path).toHttpUrl()
        }

        /** The client for one address: its pinned certificate only, or the system store. A short wait while another address is left. */
        fun clientFor(client: OkHttpClient, pin: String?, more: Boolean): OkHttpClient = client.newBuilder()
            .readTimeout(ANSWER_MS, TimeUnit.MILLISECONDS)
            .also { if (more) it.connectTimeout(RoutePlan.ALTERNATE_CONNECT_MS.toLong(), TimeUnit.MILLISECONDS) }
            .also { if (pin != null) it.sslSocketFactory(LanClient.pinnedFactory(pin), LanClient.pinnedTrust(pin)).hostnameVerifier { _, _ -> true } }
            .build()

        private fun badCertificate(error: Throwable) = generateSequence(error) { it.cause }.take(8).any {
            it is java.security.cert.CertificateException || it is javax.net.ssl.SSLPeerUnverifiedException ||
                it is java.security.cert.CertPathValidatorException
        }

        /** The sentence when no address answered: which ways were tried, and what to look at. */
        fun unreachable(tried: Collection<String>): String {
            val ways = tried.map {
                when (RoutePlan.kindOf(it)) {
                    RoutePlan.HOME -> "its home network address"
                    RoutePlan.TUNNEL -> "the tunnel"
                    RoutePlan.TAILSCALE -> "Tailscale"
                    else -> "its web address"
                }
            }.distinct()
            val through = if (ways.isEmpty()) "" else " through " + (if (ways.size == 1) ways[0] else ways.dropLast(1).joinToString(", ") + " or " + ways.last())
            return "Your PC didn't answer$through. Check that the PC is on and online, and that Tailscale or the tunnel is connected on this phone."
        }
    }
}

private class AndroidPhone(private val context: Context) : SocketRoutes.Phone {
    override fun target(): SocketRoutes.Target? = Iris.steady(context) {
        Iris.deviceKey(context)?.let {
            SocketRoutes.Target(Iris.base, it, LanClient.current(context), LanClient.state(context), LanClient.homeAllowed(context))
        }
    }
    override fun pinFor(address: String) = LanClient.pinFor(address)
    override fun sign(url: String, path: String, always: Boolean) =
        if (always) DeviceIdentity.signRequest("GET", path) else Iris.vpnSignature(url, "GET", path)
    override fun offline(): Boolean = context.getSystemService(ConnectivityManager::class.java)?.let { it.activeNetwork == null } ?: false
    override fun lastWorked() = RouteMemory.url to RouteMemory.at
    override fun worked(kind: String, address: String) = RouteMemory.worked(context, kind, address)
    override fun leftHome(refused: Boolean) {
        if (refused) SelfHeal.noteRefused(context) else { LanClient.markDown(); SelfHeal.noteFailure(context) }
    }
    override fun failedEverywhere() = SelfHeal.noteFailure(context)
}
