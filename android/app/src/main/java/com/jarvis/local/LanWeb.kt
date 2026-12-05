package com.jarvis.local

import android.content.Context
import android.webkit.CookieManager

/**
 * Owns the one LanProxy the window uses for the PC screen over the home network (docs/connect/LAN_WEB_PROXY.md): starts
 * it only for a verified home endpoint, tells the window which origin is the proxy's (the window trusts exactly that and no
 * other loopback address), and removes the proxy's cookie when it stops.
 */
object LanWeb {
    @Volatile private var proxy: LanProxy? = null
    @Volatile private var disabledUntil = 0L
    private val lock = Any()

    /** Whether `url` is a page of the running proxy (exactly its origin: never another loopback port or name). */
    fun owns(url: String?): Boolean = owns(proxy?.origin, url)

    fun disabled(now: Long = System.currentTimeMillis()): Boolean = now < disabledUntil

    /** After a failure the window goes back to the VPN and does not try the home route again for a while. */
    fun disableFor(millis: Long) { disabledUntil = System.currentTimeMillis() + millis }

    /** Start a proxy for the verified home endpoint and return the URL the window should load, or null when the home route
     *  is not usable right now (not on Wi-Fi, not verified by a signed probe, no device key, or recently failed). */
    fun start(context: Context, isCurrent: () -> Boolean, onUnreachable: () -> Unit): String? {
        if (disabled()) return null
        val endpoint = LanClient.current(context) ?: return null
        val key = Jarvis.deviceKey(context) ?: return null
        synchronized(lock) {
            if (!isCurrent()) return null  // a newer open took over while this one was probing: it must not replace its proxy
            stop()
            val fresh = LanProxy(endpoint, key, { method, path -> DeviceIdentity.signRequest(method, path) })
            fresh.onUnreachable = onUnreachable
            fresh.start()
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
