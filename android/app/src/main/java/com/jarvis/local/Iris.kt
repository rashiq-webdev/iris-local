package com.jarvis.local

import android.content.Context
import android.content.SharedPreferences
import android.webkit.CookieManager
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL

/** Shared settings and HTTP calls to the Iris server on the PC (over Tailscale, HTTPS). */
object Iris {
    private const val PC_ADDRESS = "pc_address"
    private const val DEVICE_KEY = "device"

    val base: String
        // The file first: both processes read it (the preferences of one process never see a change made in the other).
        get() = appContext?.let { book(it).address() ?: prefs(it).getString(PC_ADDRESS, null) } ?: BuildConfig.JARVIS_URL

    internal fun book(context: Context) = PcBook(context.filesDir)

    private fun saveBase(context: Context, address: String) {
        book(context).setAddress(address)
        prefs(context).edit().putString(PC_ADDRESS, address).apply()
    }

    /** Read an address, a key and a route that belong together: null when the PC changed while they were read. */
    internal fun <T : Any> steady(context: Context, read: () -> T?): T? {
        val book = book(context)
        val turn = book.turn()
        if (turn < 0) return null
        val out = read()
        return if (book.turn() == turn) out else null
    }

    /** The address and the key of the PC in use, for code that opens its own connection. Throws when there is none. */
    internal fun pcNow(context: Context): Pair<String, String> =
        steady(context) { deviceKey(context)?.let { base to it } } ?: throw java.io.IOException("The PC changed. Try again.")

    /** Write something the PC said, only if it is still the PC in use (`turn`: PcBook.turn when it was asked). */
    internal fun ifStill(context: Context, turn: Long, write: () -> Unit): Boolean {
        val book = book(context)
        return book.locked { if (turn >= 0 && book.turn() == turn) { write(); true } else false }
    }

    val hasAddress: Boolean
        get() = base.isNotEmpty()

    fun prefs(context: Context): SharedPreferences = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    /** The addresses this PC told the phone about over its authenticated connection, plus the one the phone paired at. */
    internal fun knownAddresses(saved: org.json.JSONObject): Set<String> {
        val out = linkedSetOf<String>()
        saved.optString("paired_at").takeIf { it.isNotEmpty() }?.let(out::add)
        saved.optJSONArray("known")?.let { array -> for (i in 0 until array.length()) array.optString(i).takeIf { it.isNotEmpty() }?.let(out::add) }
        return out
    }

    /** Whether the phone keeps its pairing in changing the PC address from `old` to `new`: the same PC under another of
     *  its own addresses (told over the authenticated connection: the VPN name, the Tailscale name, the home address). */
    internal fun keepsPairing(context: Context, old: String, new: String): Boolean {
        val saved = LanClient.state(context)
        return old.isNotEmpty() && (PcAddress.keepsPairing(old, new, saved.optString("vpn_base"), saved.optString("vpn_from")) ||
            PcAddress.keepsPairingKnown(old, new, knownAddresses(saved)))
    }

    /** True when saving this address would drop the pairing (the owner is warned first, after a quick connect-info sync). */
    fun wouldDropPairing(context: Context, url: String): Boolean {
        val address = PcAddress.normalize(url) ?: return false
        appContext = context.applicationContext
        return deviceKey(context) != null && address != base && !keepsPairing(context, base, address) &&
            book(context).ownerOf(address) == null  // another PC this phone is paired with: a switch, nothing to pair again
    }

    /** Drop everything that belonged to the old PC (the key, its home endpoint, pinned certificates, learned addresses). */
    private fun forgetPc(context: Context) {
        saveDeviceKey(context, null)
        book(context).forgetCurrent()
        pcChanged(context)
    }

    /** The files belong to another PC now (or to none): nothing remembered in memory about the old one may be used. */
    private fun pcChanged(context: Context) {
        RouteMemory.reset()
        LanClient.load(context)
        LanClient.setVerified(false)
        prefs(context).edit().putString(PC_ADDRESS, base).apply()
        clearWebCookies()
        PcSwitch.tellApp(context)
    }

    /** The owner chose "Forget this PC": drops the key and everything learned about the PC. With another PC saved the phone goes on
     *  with that one (returned); otherwise the typed address stays and the phone is unpaired. */
    @Synchronized
    internal fun forgetPairedPc(context: Context): PcBook.Pc? {
        appContext = context.applicationContext
        val address = base
        forgetPc(context)
        val next = book(context).others().firstOrNull()
        if (next != null) switchPc(context, next.id) else saveBase(context, address)
        return next
    }

    /** The PCs this phone is paired with, the one in use first. */
    @Synchronized
    internal fun pcs(context: Context): List<PcBook.Pc> {
        appContext = context.applicationContext
        deviceKey(context)  // moves a key saved by an old version first
        HelperKeyPin.pinned(context)  // the same for the PC's typing key, while it is still this PC that is in use
        return listOfNotNull(book(context).current(base)) + book(context).others()
    }

    /** Use another PC this phone is already paired with. The one in use is kept, with its own key, for switching back. */
    @Synchronized
    internal fun switchPc(context: Context, id: String): Boolean {
        pcs(context)  // what an old version saved is filed under the PC it belongs to before anything moves
        if (!book(context).activate(id, base)) return false
        book(context).setAdding(null)
        pcChanged(context)
        return true
    }

    /** Park the PC in use (if paired) and start a clean page at `address`. */
    private fun parkFor(context: Context, address: String) {
        val book = book(context)
        val before = pcs(context).firstOrNull { it.current }
        if (before != null) { book.activate(null, base); book.setAdding(before.id) } else book.forgetCurrent()
        saveBase(context, address)
        pcChanged(context)
    }

    /** "Add another PC" was left before it was finished: back to the PC that was in use. True when it switched back. */
    @Synchronized
    internal fun resumePrevious(context: Context): Boolean {
        appContext = context.applicationContext
        val book = book(context)
        book.recover()
        val back = book.adding() ?: return false
        if (deviceKey(context) != null) { book.setAdding(null); return false }
        if (switchPc(context, back)) return true
        book.setAdding(null)
        return false
    }

    private fun clearWebCookies() {
        // WebView has no origin-scoped deletion API that covers every cookie path and domain.
        val cookies = CookieManager.getInstance()
        @Suppress("DEPRECATION")
        cookies.removeAllCookie()
        cookies.flush()
    }

    @Synchronized
    fun setAddress(context: Context, url: String): Boolean {
        val address = requireNotNull(PcAddress.normalize(url))
        appContext = context.applicationContext
        val oldBase = base
        val pairingDropped = if (address != oldBase) {
            val wasPaired = deviceKey(context) != null
            // The same PC under another of its own addresses (told to this phone by the PC itself) keeps the pairing and
            // the home-network endpoint; any other address is another PC.
            val samePc = keepsPairing(context, oldBase, address)
            if (!samePc) {
                val known = book(context).ownerOf(address)
                if (known != null && switchPc(context, known.id)) return false  // already paired with that PC
                parkFor(context, address)
            } else if (oldBase.isNotEmpty()) clearWebCookies()
            wasPaired && !samePc
        } else {
            false
        }
        saveBase(context, address)
        return pairingDropped
    }

    /**
     * A pairing just succeeded at `address` (and `startBase` was the app's address when it began): save its key, make it the
     * app's address and remember how this phone trusts it (a certificate pin) in one step, so an address change cannot slip
     * in between. False (nothing saved) when the address changed meanwhile.
     */
    @Synchronized
    internal fun adoptPairing(context: Context, startBase: String, address: String, key: String, pin: String?, name: String? = null): Boolean {
        appContext = context.applicationContext
        if (base != startBase) return false
        if (address != startBase) {  // pairing at an address other than the current one (a scanned QR code): a new PC for this phone
            parkFor(context, address)
        }
        saveDeviceKey(context, key)
        LanClient.update(context) { data ->
            data.put("identity", "pinned").put("paired_at", address)
            PcBook.nameIfNew(data, name)
            data.put("known", org.json.JSONArray().put(address))
            data.remove("lan_host"); data.remove("lan_port"); data.remove("lan_fp")  // a new PC: ask it (connect-info)
            if (pin != null) {
                val authority = LanClient.authorityOf(address)
                if (authority != null) {
                    val pins = data.optJSONObject("pins") ?: org.json.JSONObject().also { data.put("pins", it) }
                    pins.put(authority, pin.uppercase())
                    // A home-network address IS the home endpoint: calls use it directly (PairLink.privateIpv4 literals only).
                    val (host, port) = PcAddress.hostAndPort(address) ?: ("" to 0)
                    if (PairLink.privateIpv4(host) && port in 1024..65535) {
                        data.put("lan_host", host).put("lan_port", port).put("lan_fp", pin.uppercase())
                    }
                }
            }
        }
        book(context).dropDuplicates(address)
        PcSwitch.tellApp(context)
        return true
    }

    /**
     * The key this phone signs in to the PC with: encrypted with the Android Keystore (Secrets), like the API keys
     * (v2 2.8; it used to be plain text in SharedPreferences). A key saved the old way is moved over once.
     */
    fun deviceKey(context: Context): String? {
        Secrets.get(context, DEVICE_KEY)?.let { return it }
        val old = prefs(context).getString("device_key", null) ?: return null
        Secrets.save(context, DEVICE_KEY, old)
        prefs(context).edit().remove("device_key").apply()
        return old
    }

    fun saveDeviceKey(context: Context, key: String?) {
        if (key == null) Secrets.forget(context, DEVICE_KEY) else {
            Secrets.save(context, DEVICE_KEY, key)
            book(context).setAdding(null)  // paired: nothing to go back to
        }
        prefs(context).edit().remove("device_key").apply()
    }

    /** Pages the app's window may show (and give its JarvisApp / JarvisPhone bridges to): the PC, or its own page. */
    fun trustedPage(url: String?): Boolean {
        if (url == null) return false
        val pc = base
        return url.startsWith("file:///android_asset/") || LanWeb.owns(url) ||
            (pc.isNotEmpty() && (url == pc || url.startsWith("$pc/") || url.startsWith("$pc?")))
    }

    class Reply(val status: Int, val body: String, val lanRefused: Boolean = false, val bytes: ByteArray? = null, val handledMs: Int? = null)

    /** One PC's address, key, home route and what it said about its other addresses ([saved], connect.json), read together. */
    internal class CallTarget(val pc: String, val key: String?, val lan: LanClient.Endpoint?, val saved: org.json.JSONObject? = null) {
        /** Only this PC's addresses, whatever PC the phone uses by the time the home Wi-Fi has failed. */
        fun plan(cookie: String?, alternates: Boolean, lastOk: String?, lastOkAt: Long, now: Long): List<String> =
            RoutePlan.planFor(pc, key, cookie, saved, alternates, lastOk, lastOkAt, now)
    }

    @Synchronized
    internal fun captureCallTarget(
        requestedKey: String?, cookie: String?,
        readPc: () -> String = { base },
        // No context (a process started only for a notification action that didn't set it): nothing to compare.
        readKey: () -> String? = { appContext?.let { deviceKey(it) } ?: requestedKey },
        readSaved: () -> org.json.JSONObject? = { appContext?.let { LanClient.state(it) } },
        currentLan: () -> LanClient.Endpoint? = { LanClient.current(appContext) },
    ): CallTarget {
        val pc = readPc()
        val key = if (requestedKey == null) null else readKey()
        if (key != requestedKey) throw java.io.IOException("The PC address changed. Sign in again.")
        if (pc.isEmpty()) throw java.io.IOException("Set the PC address first")
        val lan = if (key != null && cookie == null) currentLan() else null
        return CallTarget(pc, key, lan, if (key != null && cookie == null) readSaved() else null)
    }

    /** [capture] for one PC: the other process may switch PCs between its reads, and one PC's key never goes to another's address. */
    internal fun onePc(turn: () -> Long = { appContext?.let { book(it).turn() } ?: 0L }, capture: () -> CallTarget): CallTarget {
        val started = turn()
        val target = capture()
        if (started < 0 || turn() != started) throw java.io.IOException("The PC address changed. Sign in again.")
        return target
    }

    /** Set by the window and the service: lets calls find the home-network endpoint (LanClient). */
    @Volatile var appContext: Context? = null

    /**
     * One HTTP request. Authenticates with the device key (X-Jarvis-Device) or, before the app has one, with the
     * web sign-in cookie from the app's window. Device-key calls go straight to the PC on the home Wi-Fi when that
     * connection is known (pinned certificate, signed request: Iris Connect C2) and fall back to Tailscale.
     */
    fun call(
        path: String,
        method: String = "GET",
        body: ByteArray? = null,
        contentType: String = "application/json",
        deviceKey: String? = null,
        cookie: String? = null,
        timeoutMs: Int = 30_000,
        binary: Boolean = false,  // the body is bytes (a picture): Reply.bytes, not Reply.body
        alternates: Boolean = true,  // may fall back to the PC's other known addresses (RoutePlan) when the saved one fails
    ): Reply {
        val target = onePc { captureCallTarget(deviceKey, cookie) }
        val lan = target.lan
        if (lan != null) {
            try {
                val reply = HomeCall.run(method, stillThere = { homeAnswers(lan, target.key) }) {
                    send(lan.base + path, method, body, contentType, target.key, null, timeoutMs, lan, path, binary = binary)
                }
                if (!reply.lanRefused) { RouteMemory.worked(appContext, RoutePlan.HOME, lan.base); return reply }
                SelfHeal.noteRefused(appContext)  // the PC's guard said no (nothing ran): another route now, this one again soon
            } catch (slow: HomeCall.SlowPc) {
                LanClient.note("a $method was slow, the home Wi-Fi still works")
                throw slow.timeout  // the PC is busy, not away: another route leads to the same busy PC
            } catch (error: java.io.IOException) {
                LanClient.markDown(why = "a $method failed: ${ConnectSync.problem(error)}")  // not on the home Wi-Fi, or the PC's connection is off
                SelfHeal.noteFailure(appContext)   // re-check the route soon (debounced), not in this call
                // Retry over Tailscale only when nothing reached the PC (or it only read): never run a POST twice.
                if (error !is LanUnreachable && method != "GET") throw error
            }
        }
        // Then the saved address, then the PC's other addresses (told over the authenticated connection): a call is only
        // given up on when every route failed. A pinned address stays pinned on every try (send), so this never trusts
        // more; a certificate mismatch stops the walk (PinMismatch is not "unreachable").
        val context = appContext
        val plan = target.plan(cookie, alternates, RouteMemory.url, RouteMemory.at, System.currentTimeMillis())
        try {
            return RoutePlan.walk(plan, method) { address ->
                val reply = send(address + path, method, body, contentType, target.key, cookie, timeoutMs, null, path, binary = binary,
                    connectMs = if (address == target.pc) null else RoutePlan.ALTERNATE_CONNECT_MS)
                RouteMemory.worked(context, RoutePlan.kindOf(address), address)
                reply
            }
        } catch (error: PinMismatch) {
            throw error
        } catch (error: java.io.IOException) {
            SelfHeal.noteFailure(context)  // every route failed: re-check soon (debounced), not in this call
            throw error
        }
    }

    /**
     * The signature headers for a request to a VPN address, or none for any other address. The PC's VPN listener
     * accepts a device request only with a fresh signature by this phone's Keystore key (like the home network);
     * the app's web view has no such key, so it uses the cookie a signed /app/login gives it.
     */
    fun vpnSignature(url: String, method: String, pathAndQuery: String, body: ByteArray = ByteArray(0)): Map<String, String> =
        if (PcAddress.isVpnUrl(url)) DeviceIdentity.signRequest(method, pathAndQuery, body) else emptyMap()

    /** After a late answer: does the PC still answer on the home Wi-Fi? A tiny request the PC never has to work for. The first
     *  try may get a connection that died while the phone slept, so a silent one is tried once more. */
    private fun homeAnswers(lan: LanClient.Endpoint, key: String?): Boolean {
        repeat(2) {
            try {
                val reply = send(lan.base + HEALTH, "GET", null, "application/json", key, null, 2_000, lan, HEALTH)
                return reply.status == 200 && !reply.lanRefused
            } catch (_: java.net.SocketTimeoutException) {
            } catch (_: java.io.IOException) { return false }
        }
        return false
    }

    private const val HEALTH = "/api/v1/health"

    /** The home-network connection didn't open (nothing was sent). */
    class LanUnreachable(cause: Exception) : java.io.IOException(cause)

    /** For code that uses the system certificate store (OkHttp, DownloadManager, the web window): never at an address this phone
     *  pinned to its own certificate, where a certificate authority's certificate must not be accepted. Throws a clear message. */
    fun requireSystemTrust(url: String) {
        if (LanClient.pinFor(url) != null) throw java.io.IOException(
            "This feature can't use the PC's home-network address, which is trusted by its own certificate. Switch the PC address to the Tailscale one in Settings.")
    }

    /** An address this phone pinned answered with a DIFFERENT certificate. Never trusted, never falls back to the system
     *  store: either the PC's certificate was replaced, or something is between the phone and the PC. */
    class PinMismatch(val authority: String) : java.io.IOException(
        "The certificate at $authority isn't the one this phone paired with. It was not trusted. If you did not reinstall " +
            "or reset the PC's connection, someone on this network may be pretending to be your PC: leave this network.")

    internal fun causedByPin(error: Throwable): Boolean =
        generateSequence(error) { it.cause }.take(8).any { it is java.security.cert.CertificateException && it.message == "not the paired PC" }

    internal fun send(url: String, method: String, body: ByteArray?, contentType: String, deviceKey: String?,
                     cookie: String?, timeoutMs: Int, lan: LanClient.Endpoint?, path: String,
                     followRedirects: Boolean = deviceKey == null, binary: Boolean = false,
                     pin: String? = null, connectMs: Int? = null): Reply {
        val connection = URL(url).openConnection() as HttpURLConnection
        var reuse = false
        // An address with a pinned certificate (pairing at any address) is trusted by that certificate ONLY: the system
        // store is never consulted for it, so there is nothing to fall back to. `pin` is the one a pairing in progress
        // is bound to; otherwise it is the pin saved for this address.
        val pinned = if (connection is javax.net.ssl.HttpsURLConnection) lan?.fingerprint ?: pin ?: LanClient.pinFor(url) else null
        try {
            if (!followRedirects) connection.instanceFollowRedirects = false
            if (pinned != null && connection is javax.net.ssl.HttpsURLConnection) {
                connection.sslSocketFactory = LanClient.pinnedFactory(pinned)
                connection.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }  // the pin decides
            }
            val signed = body ?: ByteArray(0)
            if (lan != null) {
                val signature = try { DeviceIdentity.signRequest(method, path, signed) } catch (error: Exception) {
                    throw LanUnreachable(error)  // no Keystore key: nothing was sent, use Tailscale
                }
                signature.forEach { (name, value) -> connection.setRequestProperty(name, value) }
            }
            if (lan == null && deviceKey != null) {  // the VPN, and a pinned home address: every device request is signed
                val signature = try {
                    if (pinned != null) DeviceIdentity.signRequest(method, path, signed) else vpnSignature(url, method, path, signed)
                } catch (error: Exception) {
                    throw java.io.IOException("This phone's security key isn't available", error)
                }
                signature.forEach { (name, value) -> connection.setRequestProperty(name, value) }
            }
            connection.requestMethod = method
            connection.connectTimeout = connectMs ?: if (lan != null) 2_000 else 15_000
            connection.readTimeout = timeoutMs
            if (deviceKey != null) connection.setRequestProperty("X-Jarvis-Device", deviceKey)
            if (cookie != null) connection.setRequestProperty("Cookie", cookie)
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", contentType)
                connection.setFixedLengthStreamingMode(body.size)
            }
            if (lan != null) {
                try { connection.connect() } catch (error: java.io.IOException) { throw LanUnreachable(error) }
            }
            if (body != null) {
                connection.outputStream.use { it.write(body) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val raw = stream?.use { input ->
                val out = ByteArrayOutputStream()
                input.copyTo(out)
                out.toByteArray()
            } ?: ByteArray(0)
            val refused = lan != null && connection.getHeaderField("X-Jarvis-Lan-Refused") == "1"
            val handled = connection.getHeaderField("X-Handled-Ms")?.toIntOrNull()  // how long the PC itself took (screen input)
            reuse = true  // the answer was read to the end: leave the connection open for the next call (a tap needs no new handshake)
            // A picture is only kept as bytes when it worked; an error answer is JSON text either way.
            return if (binary && status in 200..299) Reply(status, "", refused, raw, handled)
            else Reply(status, String(raw, Charsets.UTF_8), refused, null, handled)
        } catch (error: javax.net.ssl.SSLException) {
            if (pinned != null && lan == null && causedByPin(error)) throw PinMismatch(LanClient.authorityOf(url) ?: "this address")
            throw error
        } finally {
            // disconnect() closes the socket, so every call paid for a new connection; only do it when the call did not finish cleanly.
            if (!reuse) connection.disconnect()
        }
    }
}
