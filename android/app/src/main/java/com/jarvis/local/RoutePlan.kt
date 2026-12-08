package com.jarvis.local

import org.json.JSONObject

/**
 * Which way this phone reaches the PC, and in what order it tries them (pure logic, no Android). The order is fixed:
 * the home Wi-Fi (pinned, signed; LanClient), then the address the owner saved, then the PC's other addresses it told this
 * phone about over the authenticated connection: the tunnel name, then Tailscale, then any other. A route is never trusted
 * more than its own rules say: an address with a pinned certificate only ever accepts that certificate (Jarvis.send), so
 * trying it as a fallback cannot downgrade anything, and a pin mismatch stops the walk (it is not "unreachable").
 */
object RoutePlan {
    const val HOME = "home"
    const val TUNNEL = "tunnel"
    const val TAILSCALE = "tailscale"
    const val OTHER = "other"
    const val OFFLINE = "offline"

    /** How long a fallback that worked is tried before the saved address (the saved one is then probed again after). */
    const val STICKY_MS = 5 * 60_000L

    /** Short timeouts for fallbacks: the saved address already cost its own. */
    const val ALTERNATE_CONNECT_MS = 5_000

    fun kindOf(url: String): String {
        val host = PcAddress.hostAndPort(url)?.first?.lowercase()?.removeSuffix(".") ?: return OTHER
        return when {
            PairLink.privateIpv4(host) -> HOME
            PcAddress.isVpnHost(host) -> TUNNEL
            host.endsWith(".ts.net") || isTailscaleIp(host) -> TAILSCALE
            else -> OTHER
        }
    }

    private fun isTailscaleIp(host: String): Boolean {
        val parts = host.split('.')
        if (parts.size != 4) return false
        val a = parts[0].toIntOrNull() ?: return false
        val b = parts[1].toIntOrNull() ?: return false
        return a == 100 && b in 64..127  // CGNAT range Tailscale uses
    }

    private fun rank(kind: String) = when (kind) { HOME -> 0; TUNNEL -> 1; TAILSCALE -> 2; else -> 3 }

    /** The addresses this PC told the phone about, other than `base`, best first (at most `limit`). Home-network addresses are
     *  left out: that route is LanClient's (on the home Wi-Fi only, probed, signed, with the PC's refusal header read); trying
     *  one here would skip those checks and could count a refusal as a working route. */
    fun alternates(saved: JSONObject, base: String, limit: Int = 3): List<String> {
        val all = linkedSetOf<String>()
        saved.optString("vpn_base").takeIf { it.isNotEmpty() }?.let(all::add)
        saved.optString("vpn_from").takeIf { it.isNotEmpty() }?.let(all::add)
        all.addAll(Jarvis.knownAddresses(saved))
        return all.mapNotNull { PcAddress.normalize(it) }.distinct().filter { it != base && kindOf(it) != HOME }
            .sortedBy { rank(kindOf(it)) }.take(limit)
    }

    /** What to try, in order, after the home Wi-Fi: a fallback that worked in the last [STICKY_MS] goes first (no waiting for
     *  the saved address to time out again), then the saved address, then the other alternates. */
    fun order(base: String, alternates: List<String>, lastOk: String?, lastOkAt: Long, now: Long): List<String> {
        val sticky = lastOk?.takeIf { it != base && it in alternates && now - lastOkAt in 0..STICKY_MS }
        val rest = alternates.filter { it != sticky }
        return listOfNotNull(sticky, base) + rest
    }

    /** The addresses one call tries after the home Wi-Fi, in order. Only a device-key call may leave the saved address (a
     *  cookie call belongs to the web sign-in at that address). */
    fun planFor(base: String, key: String?, cookie: String?, saved: JSONObject?, alternatesAllowed: Boolean,
                lastOk: String?, lastOkAt: Long, now: Long): List<String> =
        if (alternatesAllowed && key != null && cookie == null && saved != null)
            order(base, alternates(saved, base), lastOk, lastOkAt, now) else listOf(base)

    /** Try each address until one answers. A certificate mismatch stops the walk at once (it is not "unreachable": the
     *  phone must not look for another way around it), and so does a failure after which retrying could run a request twice. */
    internal fun <T> walk(plan: List<String>, method: String, attempt: (address: String) -> T): T {
        var failure: java.io.IOException? = null
        for ((index, address) in plan.withIndex()) {
            try {
                return attempt(address)
            } catch (error: Jarvis.PinMismatch) {
                throw error
            } catch (error: java.io.IOException) {
                failure = error
                if (index == plan.lastIndex || !mayRetryElsewhere(method, error)) break
            }
        }
        throw failure ?: java.io.IOException("The PC did not answer")
    }

    /** A failure is worth trying another route for when nothing could have run on the PC: any GET, or a connection that
     *  never opened. Never a POST that may have reached the PC (it would run twice). */
    fun mayRetryElsewhere(method: String, error: java.io.IOException): Boolean =
        method == "GET" || generateSequence<Throwable>(error) { it.cause }.take(6).any {
            it is java.net.ConnectException || it is java.net.UnknownHostException || it is java.net.NoRouteToHostException
        }

    /** What the app shows. [kind] is the route that last worked (or null), [phone] the phone's own network. */
    data class Status(val label: String, val detail: String, val ok: Boolean)

    fun describe(paired: Boolean, kind: String?, phoneNetwork: String, ageMs: Long): Status = when {
        !paired -> Status("Not paired", "Pair this phone with your PC to connect.", false)
        phoneNetwork == OFFLINE -> Status("Offline", "This phone has no network. It reconnects by itself when one is back.", false)
        kind == HOME -> Status("Home Wi-Fi", "Direct to the PC on your Wi-Fi.", true)
        kind == TUNNEL -> Status("Tunnel", "Through the PC's tunnel address.", true)
        kind == TAILSCALE -> Status("Tailscale", "Through Tailscale.", true)
        kind == OTHER -> Status("PC address", "Through the address saved in Settings.", true)
        else -> Status("Not connected", "The PC did not answer. Check it is on and online; this phone keeps trying.", false)
    }
}
