package com.jarvis.local

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Keeps this phone's Iris Connect state current (C2), from the listener service:
 * - asks the PC, over the authenticated connection, how to reach it on the home Wi-Fi (certificate fingerprint to
 *   pin, port, addresses) and whether this phone's security key is pinned;
 * - a phone paired before C2 offers its Keystore key once; the owner accepts it on the PC after comparing the
 *   fingerprint this notification shows;
 * - when the known home address stops answering, looks for the PC with network service discovery. A discovered
 *   address is only a hint: it is used only if its fingerprint prefix matches, and the pinned certificate decides.
 */
object ConnectSync {
    private const val SERVICE = "_jarvis-connect._tcp."

    /** The home address to use from the PC's list: keep the current one while it is still listed. */
    fun chooseHost(addresses: List<String>, current: String): String? =
        if (current in addresses) current else addresses.firstOrNull { PairLink.privateIpv4(it) }

    /** Sync connect-info now, over whichever route works (Iris.call walks them). Runs the network: never on the main thread.
     *  True when the PC answered. */
    fun refresh(context: Context): Boolean {
        val turn = Iris.book(context).turn()  // an answer that arrives after a switch to another PC is not about that PC
        val key = Iris.deviceKey(context) ?: return false
        val reply = Iris.call("/app/connect-info", deviceKey = key, timeoutMs = 15_000)
        if (reply.status != 200) return false
        val info = JSONObject(reply.body)
        // strict local-only mode: only an explicit true/false changes it
        if (!Iris.ifStill(context, turn) { LocalOnly.learnFrom(context, reply.body) }) return false
        // This phone's own PC permissions, for greying out what the PC would refuse (the PC still decides; see DeviceGrants).
        com.jarvis.local.companion.DeviceGrants.parse(reply.body)?.let {
            Iris.ifStill(context, turn) {
                try { com.jarvis.local.companion.DeviceGrants.save(com.jarvis.local.companion.DeviceGrants.file(context), it) } catch (_: Exception) { }
            }
        }
        val lan = info.optJSONObject("lan")
        val vpn = info.optJSONObject("vpn")?.let { PcAddress.vpnBase(it.optString("domain"), it.optInt("port")) }
        val base = Iris.base
        var identity = info.optString("identity")
        val before = LanClient.state(context).optString("identity")
        if (identity == "none") identity = offerKey(context, key, notify = before != "offered") ?: identity
        LanClient.update(context, turn) { data ->
            // The PC's VPN name, told over this authenticated connection: switching the PC address between it and
            // the address learned on (and back) keeps the pairing (Iris.setAddress). Learned over the VPN itself,
            // the address it was first learned on stays.
            if (vpn == null || identity != "pinned") {  // the VPN needs a pinned key, like the home network
                data.remove("vpn_base"); data.remove("vpn_from")
            } else if (vpn != base) {
                data.put("vpn_base", vpn).put("vpn_from", base)
            } else if (data.optString("vpn_base") != vpn) {
                data.remove("vpn_base"); data.remove("vpn_from")  // nothing to go back to
            }
            data.put("identity", identity)
            info.optString("net_gen").takeIf { it.isNotEmpty() }?.let { data.put("net_gen", it) }  // the baseline SelfHeal compares
            learnAddresses(data, info.optJSONArray("addresses"), identity == "pinned")
            if (lan == null || identity != "pinned") {  // the PC accepts home-network calls only with a pinned key
                data.remove("lan_host"); data.remove("lan_port"); data.remove("lan_fp")
            } else {
                val addresses = (lan.optJSONArray("addresses") ?: JSONArray()).let { array ->
                    (0 until array.length()).map { array.optString(it) }
                }
                data.put("lan_candidates", JSONArray(addresses.filter { PairLink.privateIpv4(it) }.take(4)))  // SelfHeal tries each
                val host = chooseHost(addresses, data.optString("lan_host"))
                val fp = lan.optString("fingerprint")
                if (host != null && fp.length == 64) {
                    data.put("lan_host", host).put("lan_port", lan.optInt("port")).put("lan_fp", fp)
                }
            }
        }
        Iris.ifStill(context, turn) { Iris.book(context).dropDuplicates(base) }  // its other names are known now
        return true
    }

    /**
     * The addresses this PC says it can be reached at, told over this authenticated connection: kept as "known" (the app's
     * address may be switched among them without losing the pairing) and, for the home-network listener's, the certificate
     * fingerprint to pin. Never from a link or a QR code. An address is kept only if it is one the app itself accepts.
     */
    internal fun learnAddresses(data: JSONObject, told: JSONArray?, pinned: Boolean) {
        if (told == null || !pinned) return
        val known = linkedSetOf<String>()
        data.optString("paired_at").takeIf { it.isNotEmpty() }?.let(known::add)
        val pins = data.optJSONObject("pins") ?: JSONObject()
        for (i in 0 until minOf(told.length(), 12)) {
            val item = told.optJSONObject(i) ?: continue
            val address = PcAddress.normalize(item.optString("address")) ?: continue
            known.add(address)
            val fingerprint = item.optString("fingerprint")
            val authority = LanClient.authorityOf(address)
            if (item.optString("mode") == "pinned" && authority != null && fingerprint.length == 64 &&
                fingerprint.all { it in "0123456789ABCDEFabcdef" }
            ) pins.put(authority, fingerprint.uppercase())
        }
        data.put("known", JSONArray(known.toList()))
        if (pins.length() > 0) data.put("pins", pins)
    }

    private fun offerKey(context: Context, key: String, notify: Boolean): String? {
        val body = JSONObject().put("public_key", DeviceIdentity.publicKey()).toString().toByteArray()
        val reply = Iris.call("/app/identity", "POST", body, deviceKey = key, timeoutMs = 15_000)
        if (reply.status != 200) return null
        val state = JSONObject(reply.body).optString("identity")
        if (state == "offered" && notify) {  // once, not every 30 minutes; a declined key isn't offered again
            Notifier(context).alert("Confirm this phone's security key",
                "On the PC, open ${Branding.ASSISTANT} > My devices and accept the key ${DeviceIdentity.myFingerprint()} " +
                    "only if it shows the same code.", 7301)
        }
        return state
    }

    /** On Wi-Fi with a known endpoint: one signed request to it decides whether calls may use it (a few seconds at
     *  most, here in the background, never in a call). Off Wi-Fi it is simply not used. */
    fun probe(context: Context, endpoint: LanClient.Endpoint? = LanClient.known()): Boolean {
        // The key only goes to the endpoint of the same PC: the other process may switch PCs at any moment.
        val key = Iris.steady(context) {
            if (endpoint?.fingerprint == LanClient.known()?.fingerprint) Iris.deviceKey(context) else null
        }
        if (endpoint == null || key == null || !onWifi(context)) {
            LanClient.setVerified(false, if (endpoint == null) "no home address known" else if (key == null) "not paired" else "not on Wi-Fi")
            return false
        }
        var refused = false
        var why = ""
        val ok = try {
            val reply = Iris.send(endpoint.base + "/app/connect-info", "GET", null, "application/json", key, null,
                5_000, endpoint, "/app/connect-info")
            refused = reply.lanRefused
            why = "the check answered ${reply.status}"
            reply.status == 200 && !refused
        } catch (error: Exception) { why = "the check failed: ${problem(error)}"; false }
        when {
            ok -> if (endpoint.fingerprint == LanClient.known()?.fingerprint) LanClient.setVerified(true)  // else: another PC by now
            refused -> SelfHeal.noteRefused(context)     // the PC is there and said no: ask again soon
            else -> LanClient.markDown(5 * 60_000L, why)  // discovery may find it again
        }
        return ok
    }

    /** The kinds of the errors (never their text, which can hold an address). */
    internal fun problem(error: Throwable): String =
        generateSequence(error) { it.cause }.take(4).joinToString(" < ") { it.javaClass.simpleName }

    private fun onWifi(context: Context): Boolean {
        val manager = context.getSystemService(android.net.ConnectivityManager::class.java) ?: return false
        val caps = manager.getNetworkCapabilities(manager.activeNetwork) ?: return false
        return caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI)
    }

    /** Find the PC on the home Wi-Fi when its known address stopped answering (best effort, a few seconds). */
    fun discover(context: Context) {
        val turn = Iris.book(context).turn()
        val saved = LanClient.state(context)
        val pin = saved.optString("lan_fp")
        if (pin.length != 64) return
        val manager = context.getSystemService(NsdManager::class.java) ?: return
        val found = CountDownLatch(1)
        var host: String? = null
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) { found.countDown() }
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onServiceLost(service: NsdServiceInfo) {}
            override fun onServiceFound(service: NsdServiceInfo) {
                @Suppress("DEPRECATION")
                manager.resolveService(service, object : NsdManager.ResolveListener {
                    override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {}
                    override fun onServiceResolved(info: NsdServiceInfo) {
                        val prefix = info.attributes["fp"]?.toString(Charsets.UTF_8) ?: return
                        @Suppress("DEPRECATION")
                        val address = info.host?.hostAddress ?: return
                        if (pin.startsWith(prefix) && prefix.length >= 16 && PairLink.privateIpv4(address)) {
                            host = address
                            found.countDown()
                        }
                    }
                })
            }
        }
        try {
            manager.discoverServices(SERVICE, NsdManager.PROTOCOL_DNS_SD, listener)
            found.await(8, TimeUnit.SECONDS)
        } catch (_: Exception) {
        } finally {
            try { manager.stopServiceDiscovery(listener) } catch (_: Exception) {}
        }
        host?.let { address -> LanClient.update(context, turn) { it.put("lan_host", address) } }
    }
}
