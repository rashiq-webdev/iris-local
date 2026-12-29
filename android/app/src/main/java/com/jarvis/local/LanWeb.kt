package com.jarvis.local

import android.content.Context
import android.webkit.CookieManager

/**
 * Owns the one LanProxy the window uses for the PC screen over the home network (docs/connect/LAN_WEB_PROXY.md): starts
 * it only for a verified home endpoint, tells the window which origin is the proxy's (the window trusts exactly that and no
 * other loopback address), and removes the proxy's cookie when it stops.
 */
object LanWeb {
    /** Where the proxy's last port is kept (connect.json next to the home-network endpoint). */
    private const val PORT_KEY = "web_port"

    @Volatile private var proxy: LanProxy? = null
    @Volatile private var disabledUntil = 0L
    private val lock = Any()

    /** Whether `url` is a page of the running proxy (exactly its origin: never another loopback port or name). */
    fun owns(url: String?): Boolean = owns(proxy?.origin, url)

    @Volatile private var softUntil = 0L  // the PC did not answer: ends as soon as SelfHeal proves the route again

    fun disabled(now: Long = System.currentTimeMillis()): Boolean = now < disabledUntil || now < softUntil

    /** After a failure the window goes back to the VPN and does not try the home route again for a while. */
    fun disableFor(millis: Long) { disabledUntil = System.currentTimeMillis() + millis }

    /** The home route proved itself again (SelfHeal): the window may use it on its next open. */
    fun clearDisable() { softUntil = 0L }  // not the long one: a good probe says nothing about "the page did not start"

    /** The home route did not answer (a network failure): a short pause that SelfHeal ends when the route works again. */
    fun disableSoftFor(millis: Long) { softUntil = System.currentTimeMillis() + millis }

    /** Start a proxy for the verified home endpoint and return the URL the window should load, or null when the home route
     *  is not usable right now (not on Wi-Fi, not verified by a signed probe, no device key, or recently failed). */
    fun start(context: Context, isCurrent: () -> Boolean, onUnreachable: () -> Unit): String? {
        if (disabled()) return null
        val (endpoint, key) = Iris.steady(context) {
            LanClient.current(context)?.let { home -> Iris.deviceKey(context)?.let { home to it } }
        } ?: return null
        synchronized(lock) {
            if (!isCurrent()) return null  // a newer open took over while this one was probing: it must not replace its proxy
            stop()
            val fresh = LanProxy(endpoint, key, { method, path, body -> DeviceIdentity.signRequest(method, path, body) })
            fresh.onUnreachable = onUnreachable
            val preferred = try { LanClient.state(context).optInt(PORT_KEY, 0) } catch (_: Exception) { 0 }
            fresh.start(preferred)
            if (fresh.port != preferred) {  // first launch, or the old port is taken: keep this one for next time
                try { LanClient.update(context) { it.put(PORT_KEY, fresh.port) } } catch (_: Exception) { }
            }
            proxy = fresh
            return fresh.startUrl("/")
        }
    }

    fun stop() {
        synchronized(lock) {
            val running = proxy ?: return
            proxy = null
            running.stop()
            try {  // the secret goes with the proxy
                val cookies = CookieManager.getInstance()
                cookies.setCookie(running.origin, "${LanProxy.COOKIE}=; Max-Age=0; Path=/")
                cookies.flush()
            } catch (_: Exception) { }
        }
    }

    /** `url` is `origin` or a path/query under it, and nothing else (not "http://127.0.0.1:5000.evil.com"). */
    fun owns(origin: String?, url: String?): Boolean =
        origin != null && url != null && origin.startsWith("http://127.0.0.1:") &&
            (url == origin || url.startsWith("$origin/") || url.startsWith("$origin?"))
}
