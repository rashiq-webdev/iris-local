package com.jarvis.local

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.atomic.AtomicBoolean

/** Which route last worked, kept in memory and (when it changes) in connect.json so every process, and the status line,
 *  can read it. Never holds an address that wasn't one of the PC's own. */
object RouteMemory {
    @Volatile var url: String? = null
    @Volatile var at = 0L
    @Volatile var kind: String? = null
    @Volatile private var savedAt = 0L

    fun worked(context: Context?, kind: String, url: String) {
        val now = System.currentTimeMillis()
        // Written when the route changes, and at most once a minute otherwise (another process may have written "none").
        val due = this.kind != kind || now - savedAt > 60_000L
        this.url = url; this.kind = kind; at = now
        if (due && context != null) { savedAt = now; save(context, kind) }
    }

    fun failedEverywhere(context: Context?) {
        url = null; kind = null; savedAt = 0L
        if (context != null) save(context, "none")
    }

    private fun file(context: Context) = java.io.File(context.filesDir, "route.json")

    /** Its own small file, written whole (never read-modify-write like connect.json), so two processes cannot lose each
     *  other's updates and the route line cannot corrupt the pairing state. */
    private fun save(context: Context, kind: String) {
        try {
            val target = file(context)
            val temp = java.io.File(target.parentFile, "route.json.${android.os.Process.myPid()}.tmp")
            temp.writeText(JSONObject().put("kind", kind).put("at", System.currentTimeMillis()).toString())
            if (!temp.renameTo(target)) temp.delete()
        } catch (_: Exception) { }
    }

    /** Another PC is in use: what worked for the last one says nothing (its file was swapped by PcBook). */
    fun reset() { kind = null; url = null; savedAt = 0L }

    /** The saved route kind ("home", "tunnel", "tailscale", "other", "none") and when it was seen, from any process. */
    fun saved(context: Context): Pair<String?, Long> = try {
        val route = JSONObject(file(context).readText())
        route.optString("kind").takeIf { it.isNotEmpty() && it != "none" } to route.optLong("at")
    } catch (_: Exception) { null to 0L }
}

/**
 * Recovery without the owner: when the saved way to the PC goes stale (the home address changed, the Wi-Fi was joined a
 * moment ago, the PC restarted, a tunnel came up) the phone re-learns it by itself. Triggers: the service starting, the
 * network changing, the app opening, a request that failed on every route, the PC saying its network changed, and the
 * owner's "Retry now". All go through [request]: one run at a time, spaced and backed off by [RecoveryPolicy], on a short
 * background thread that ends; nothing here loops or holds a wake lock. Each run: refresh connect-info over whatever route
 * works (Iris.call walks them), probe the home Wi-Fi with a signed request, look for the PC with network discovery if
 * the probe failed, and probe again. The owner's pairing and saved address are never changed here.
 */
object SelfHeal {
    private val pool: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor { task ->
        Thread(task, "iris-selfheal").apply { isDaemon = true }
    }
    private val running = AtomicBoolean(false)
    @Volatile private var lastStart = 0L
    @Volatile private var failures = 0
    @Volatile private var scheduled = false
    private val registered = AtomicBoolean(false)

    @Volatile var lastReason = ""
        private set

    /** Set by the open window: told (on a background thread) when the home route works again after it did not. */
    @Volatile var onHomeRestored: (() -> Unit)? = null

    /** Ask for a re-check. Cheap and safe from any thread, any number of times. */
    fun request(context: Context?, reason: String, force: Boolean = false) {
        val app = context?.applicationContext ?: return
        if (running.get()) return                  // a pass is under way: it sees the latest state
        if (Iris.deviceKey(app) == null) return  // not paired: nothing to heal
        val decision = RecoveryPolicy.decide(System.currentTimeMillis(), lastStart, failures, force)
        when (decision) {
            RecoveryPolicy.Decision.RunNow -> start(app, reason)
            is RecoveryPolicy.Decision.WaitMs -> synchronized(this) {
                if (scheduled) return  // one deferred run is enough: it looks at the latest state
                scheduled = true
                pool.schedule({ scheduled = false; start(app, "$reason (deferred)") }, decision.ms, java.util.concurrent.TimeUnit.MILLISECONDS)
            }
        }
    }

    /** A call failed on every route (Iris.call). */
    fun noteFailure(context: Context?) = request(context, "request failed")

    private val recheck = AtomicBoolean(false)

    /** The PC's guard refused the home route (LanClient.markRefused): ask again when the short rest is over. Every process
     *  does this for itself (the window has no other loop that would). A probe that is refused again comes back here with a
     *  longer rest; it ends when the route works, or when the phone leaves the Wi-Fi (probe then asks nothing). */
    fun noteRefused(context: Context?) {
        val wait = LanClient.markRefused()
        val app = context?.applicationContext ?: return
        if (!recheck.compareAndSet(false, true)) return
        pool.schedule({
            recheck.set(false)
            try {
                if (!LanClient.isVerified() && ConnectSync.probe(app)) homeWorks(app, wasVerified = false)
            } catch (_: Exception) { }
        }, wait + 500, java.util.concurrent.TimeUnit.MILLISECONDS)
    }

    private fun homeWorks(app: Context, wasVerified: Boolean) {
        LanWeb.clearDisable()
        RouteMemory.worked(app, RoutePlan.HOME, LanClient.known()?.base ?: "")
        if (!wasVerified) try { onHomeRestored?.invoke() } catch (_: Exception) { }
    }

    /** The PC's own network generation (from the events feed): a change means its address or listener changed. */
    fun noteGeneration(context: Context?, told: String) {
        val app = context?.applicationContext ?: return
        if (RecoveryPolicy.generationChanged(LanClient.state(app).optString("net_gen"), told)) request(app, "the PC's network changed")
    }

    private fun start(app: Context, reason: String) {
        if (!running.compareAndSet(false, true)) return
        lastStart = System.currentTimeMillis()
        lastReason = reason
        pool.execute {
            try {
                val worked = heal(app)
                failures = if (worked) 0 else minOf(failures + 1, 8)
            } catch (_: Exception) {
                failures = minOf(failures + 1, 8)
            } finally {
                running.set(false)
            }
        }
    }

    /** One recovery pass. True when the PC answered on some route. */
    private fun heal(app: Context): Boolean {
        Iris.appContext = app
        LanClient.load(app)
        val synced = try { ConnectSync.refresh(app) } catch (_: Exception) { false }
        LanClient.load(app)  // the sync may have learned a new home address
        var home = false
        val wasVerified = LanClient.isVerified() && !LanClient.isDown()
        if (LanClient.known() != null) {
            home = ConnectSync.probe(app)
            if (!home && onWifi(app)) {
                try { ConnectSync.discover(app) } catch (_: Exception) { }
                LanClient.load(app)
                home = ConnectSync.probe(app)
            }
        }
        if (!home && onWifi(app)) home = tryCandidates(app)
        if (home) homeWorks(app, wasVerified)
        val reached = home || synced
        if (!reached) RouteMemory.failedEverywhere(app)
        return reached
    }

    /** The PC lists every private address it has (Wi-Fi, virtual adapters); the one the phone kept may not be the one on this
     *  Wi-Fi. Try the others with the same pinned certificate: a wrong one just fails to connect or to match the pin. */
    private fun tryCandidates(app: Context): Boolean {
        val turn = Iris.book(app).turn()
        val known = LanClient.known() ?: return false
        val saved = LanClient.state(app).optJSONArray("lan_candidates") ?: return false
        for (i in 0 until minOf(saved.length(), 4)) {
            val host = saved.optString(i)
            if (host == known.host || !PairLink.privateIpv4(host)) continue
            if (ConnectSync.probe(app, LanClient.Endpoint(host, known.port, known.fingerprint))) {
                LanClient.update(app, turn) { it.put("lan_host", host) }
                return true
            }
        }
        return false
    }

    private fun onWifi(app: Context): Boolean {
        val manager = app.getSystemService(ConnectivityManager::class.java) ?: return false
        val caps = manager.getNetworkCapabilities(manager.activeNetwork) ?: return false
        return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
    }

    /**
     * Re-check when the phone's network changes (Wi-Fi joined or left, a VPN or tunnel up or down). A callback costs
     * nothing while the network is steady; it is registered once per process. Android may call it several times for one
     * change: [request] folds them together.
     */
    fun watchNetwork(context: Context) {
        if (!registered.compareAndSet(false, true)) return
        val app = context.applicationContext
        val manager = app.getSystemService(ConnectivityManager::class.java)
        if (manager == null) { registered.set(false); return }
        val callback = object : ConnectivityManager.NetworkCallback() {
            private var lastKey = ""
            private fun changed(key: String, reason: String) {
                if (key == lastKey) return
                lastKey = key
                request(app, reason)
            }
            override fun onAvailable(network: Network) = changed("up:$network", "the network changed")
            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) =
                changed("caps:$network:${caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)}:" +
                    "${caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)}:" +
                    caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED), "the network changed")
            override fun onLost(network: Network) { lastKey = "" }
        }
        try { manager.registerDefaultNetworkCallback(callback) } catch (_: Exception) { registered.set(false) }
    }
}
