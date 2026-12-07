package com.jarvis.local.companion.ui

import android.content.Context
import android.net.Uri
import com.jarvis.local.Branding
import com.jarvis.local.Jarvis
import com.jarvis.local.ShareUpload
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * One-tap panel actions for the Jarvis Connect group: send a file to the PC, how this phone reaches the PC, paired
 * devices, what this phone is allowed to do, and the notification-sync switch. Each is an explicit tap; PC calls use
 * this phone's device key through [Jarvis.call], so the PC's permission broker decides (nothing here grants anything).
 * Text that comes from the PC is untrusted: shown as bounded plain lines through [UntrustedText].
 *
 * Not built here (no PC route a phone may call, or they need a screen): ringing the PC (the PC's /connect/continuity/pc
 * only takes open_link and media), remote desktop, phone mirroring, keyboard and mouse sharing, media controls.
 */
object ConnectActions {
    private const val NOT_PAIRED = "This phone isn't paired with the PC. Pair it in the ${Branding.ASSISTANT} app first."

    /** An action whose input is one file the person picks in Android's own picker (see [ConnectPickerActivity]). */
    interface PickedFileAction {
        fun runWithFile(context: Context, uri: Uri): QuickResult
    }

    // ---- the PC seam -------------------------------------------------------------------------------------------

    class Reply(val status: Int, val body: String)

    /** One request to the PC. Throws [NotPaired] without a device key, [java.io.IOException] when it can't be reached. */
    fun interface PcHttp { fun call(path: String, method: String, body: ByteArray?, timeoutMs: Int): Reply }

    class NotPaired : RuntimeException("not paired")

    private class DeviceHttp(private val context: Context) : PcHttp {
        override fun call(path: String, method: String, body: ByteArray?, timeoutMs: Int): Reply {
            Jarvis.appContext = context.applicationContext  // the orb's process may not have set it
            val key = Jarvis.deviceKey(context) ?: throw NotPaired()
            val reply = Jarvis.call(path, method, body, deviceKey = key, timeoutMs = timeoutMs)
            return Reply(reply.status, reply.body)
        }
    }

    sealed class Outcome {
        class Ok(val body: String) : Outcome()
        class Failed(val message: String) : Outcome()   // not paired, unreachable or the PC's own refusal
    }

    /** One call, mapped to a short outcome. Never throws. */
    fun request(http: PcHttp, path: String, method: String = "GET", body: JSONObject? = null, timeoutMs: Int = 15_000): Outcome =
        try {
            val reply = http.call(path, method, body?.toString()?.toByteArray(), timeoutMs)
            if (reply.status in 200..299) Outcome.Ok(reply.body) else Outcome.Failed(refusal(reply.body, reply.status))
        } catch (_: NotPaired) {
            Outcome.Failed(NOT_PAIRED)
        } catch (_: java.io.IOException) {
            Outcome.Failed("Can't reach the PC right now.")
        } catch (_: Exception) {
            Outcome.Failed("Can't reach the PC right now.")
        }

    /** The PC's own reason, sanitized and bounded; a body that isn't JSON (a server error page) gives a generic line. */
    fun refusal(body: String, status: Int): String {
        val reason = try { JSONObject(body.ifBlank { "{}" }).optString("error") } catch (_: JSONException) { "" }
        val clean = UntrustedText.sanitize(reason, 160)
        return clean.ifEmpty { "The PC couldn't do it (error $status)." }
    }

    private fun json(body: String): JSONObject? = try { JSONObject(body) } catch (_: JSONException) { null }

    // ---- 1. send a file ----------------------------------------------------------------------------------------

    /** Finds the PC folder for phone uploads, then sends. [upload] does the real chunked upload (ShareUpload) and
     *  returns the name the PC gave the file; it throws with the PC's reason. */
    fun sendFile(http: PcHttp, displayName: String, upload: (ShareUpload.Target) -> String): QuickResult {
        val shown = UntrustedText.sanitize(displayName, 60).ifEmpty { "the file" }
        val shares = when (val outcome = request(http, "/api/v1/connect/files")) {
            is Outcome.Failed -> return QuickResult(outcome.message)
            is Outcome.Ok -> try { JSONObject(outcome.body).getJSONArray("shares") } catch (_: JSONException) {
                return QuickResult("The PC's answer wasn't readable. Try again.")
            }
        }
        val target = try { ShareUpload.chooseInbox(shares) } catch (_: JSONException) { null }
            ?: return QuickResult("No writable PC folder is shared for this phone. Share one in ${Branding.DESKTOP_APP} > Files.")
        return try {
            val sent = upload(target)
            QuickResult("Sent ${UntrustedText.sanitize(sent, 60).ifEmpty { shown }} to the PC folder \"${UntrustedText.sanitize(target.name, 40)}\".")
        } catch (_: NotPaired) {
            QuickResult(NOT_PAIRED)
        } catch (_: java.io.IOException) {
            QuickResult("Couldn't send $shown: can't reach the PC.")
        } catch (e: Exception) {
            QuickResult("Couldn't send $shown: ${UntrustedText.sanitize(e.message, 140).ifEmpty { "the PC refused it" }}")
        }
    }

    private object SendFile : QuickActionSpec, PickedFileAction {
        override val id = "qa_send_file"; override val label = "Send file to PC"; override val glyph = "⇪"
        override val description = "Pick a file or photo on this phone and send it to the PC's phone inbox folder"
        override val feature = "file_transfer"; override val foreground = true
        override fun run(context: Context) = QuickResult("Choose a file to send.")
        override fun runWithFile(context: Context, uri: Uri): QuickResult {
            Jarvis.appContext = context.applicationContext
            val (name, size) = ShareUpload.describe(context, uri)
            if (size == 0L) return QuickResult("That file is empty.")
            return sendFile(DeviceHttp(context), name) { target -> ShareUpload.upload(context, uri, target) { _, _ -> } }
        }
    }

    // ---- 2. network status -------------------------------------------------------------------------------------

    enum class Route { LAN, TAILSCALE, WIREGUARD, DIRECT }

    data class NetFacts(
        val paired: Boolean,
        val route: Route,
        val lanKnown: Boolean,
        val lanWorking: Boolean,
        val phoneNetwork: String,   // "wifi", "mobile", "ethernet", "other" or "offline"
        val vpnOn: Boolean,
        val pcAnswered: Boolean,
        val pcError: String? = null,
    )

    /** Classify the PC address (never shown): the home link, the private VPN (WireGuard), a Tailscale name or address. */
    fun classify(base: String, lanWorking: Boolean): Route {
        if (lanWorking) return Route.LAN
        val host = try { java.net.URI(base).host?.lowercase() } catch (_: Exception) { null } ?: ""
        return when {
            com.jarvis.local.PcAddress.isVpnUrl(base) -> Route.WIREGUARD
            host.endsWith(".ts.net") || isCgnat(host) -> Route.TAILSCALE
            else -> Route.DIRECT
        }
    }

    private fun isCgnat(host: String): Boolean {  // Tailscale's 100.64.0.0/10
        val p = host.split('.').mapNotNull { it.toIntOrNull() }
        return p.size == 4 && host.split('.').size == 4 && p[0] == 100 && p[1] in 64..127
    }

    fun describeNetwork(f: NetFacts): QuickResult {
        val way = when (f.route) {
            Route.LAN -> "the home network (LAN, direct)"
            Route.TAILSCALE -> "Tailscale"
            Route.WIREGUARD -> "the private VPN (WireGuard)"
            Route.DIRECT -> "its saved address"
        }
        val phone = when (f.phoneNetwork) {
            "wifi" -> "Wi-Fi"; "mobile" -> "mobile data"; "ethernet" -> "Ethernet"; "offline" -> "offline"; else -> "connected"
        } + if (f.vpnOn) " (a VPN is on)" else ""
        val lines = mutableListOf("This phone: $phone")
        lines += if (!f.paired) "Not paired, so only the saved address is checked." else
            "Home network link: " + when {
                !f.lanKnown -> "not set up"
                f.lanWorking -> "working"
                else -> "known, not answering"
            }
        val message = when {
            f.phoneNetwork == "offline" -> "Not reachable: this phone is offline."
            f.pcAnswered -> "The PC is reachable over $way."
            else -> "The PC is not reachable (tried $way)." + (f.pcError?.let { " $it" } ?: "")
        }
        return QuickResult(message, lines)
    }

    private object Network : QuickActionSpec {
        override val id = "qa_network_status"; override val label = "How I reach the PC"; override val glyph = "≋"
        override val description = "Show whether this phone reaches the PC over the home network, Tailscale or WireGuard right now"
        override val feature = "network_status"
        override fun run(context: Context): QuickResult {
            val http = DeviceHttp(context)
            val health = request(http, "/api/v1/health", timeoutMs = 6_000)
            val paired = try { Jarvis.deviceKey(context) != null } catch (_: Exception) { false }
            val lanKnown = com.jarvis.local.LanClient.known() != null
            // After the call: a home-network attempt that failed has marked the endpoint down, so this is the route used.
            val lanWorking = com.jarvis.local.LanClient.current(context) != null
            val net = phoneNetwork(context)
            return describeNetwork(NetFacts(paired, classify(Jarvis.base, lanWorking), lanKnown, lanWorking, net.first, net.second,
                health is Outcome.Ok, (health as? Outcome.Failed)?.message))
        }

        private fun phoneNetwork(context: Context): Pair<String, Boolean> = try {
            val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as android.net.ConnectivityManager
            val caps = manager.getNetworkCapabilities(manager.activeNetwork)
            if (caps == null) "offline" to false else {
                val t = android.net.NetworkCapabilities.TRANSPORT_WIFI
                (when {
                    caps.hasTransport(t) -> "wifi"
                    caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile"
                    caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
                    else -> "other"
                }) to caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_VPN)
            }
        } catch (_: Exception) { "other" to false }
    }

    // ---- 3. paired devices -------------------------------------------------------------------------------------

    /** Names, kinds and online state only (the PC's list also holds grants and key fingerprints: not read here). */
    fun describeDevices(body: String): QuickResult {
        val array = json(body)?.optJSONArray("devices") ?: return QuickResult("The PC's device list wasn't readable. Try again.")
        val rows = (0 until array.length()).mapNotNull { array.optJSONObject(it) }.map { d ->
            val name = UntrustedText.sanitize(d.optString("name"), 40).ifEmpty { "Unnamed device" }
            val kind = UntrustedText.sanitize(d.optString("type"), 12)
            val online = if (d.optBoolean("online")) "online" else "offline"
            "$name (${if (kind.isEmpty()) "" else "$kind, "}$online)"
        }
        if (rows.isEmpty()) return QuickResult("No devices are paired with the PC.")
        val shown = rows.take(8)
        val lines = shown + if (rows.size > shown.size) listOf("…and ${rows.size - shown.size} more") else emptyList()
        return QuickResult("${rows.size} paired device${if (rows.size == 1) "" else "s"}.", lines)
    }

    private object Devices : QuickActionSpec {
        override val id = "qa_paired_devices"; override val label = "Paired devices"; override val glyph = "▤"
        override val description = "List the devices paired with the PC (names only)"
        override val feature = "paired_devices"
        override fun run(context: Context): QuickResult =
            when (val outcome = request(DeviceHttp(context), "/api/v1/connect/devices")) {
                is Outcome.Failed -> QuickResult(outcome.message)
                is Outcome.Ok -> describeDevices(outcome.body)
            }
    }

    // ---- 4. what this phone is allowed to do -------------------------------------------------------------------

    data class PhoneStates(val overlay: Boolean, val mic: Boolean, val notifications: Boolean, val notificationAccess: Boolean)

    /** The two PC grants a harmless read can reveal (the PC has no "my grants" route): Talk to Jarvis (assistant) and
     *  shared files (files.read). null = could not check. */
    fun describeAllowed(phone: PhoneStates, talk: Outcome, files: Outcome): QuickResult {
        fun grant(label: String, o: Outcome) = "$label: " + when (o) {
            is Outcome.Ok -> "allowed by the PC"
            is Outcome.Failed -> o.message
        }
        fun yes(label: String, on: Boolean) = "$label: ${if (on) "on" else "off"}"
        val lines = listOf(
            grant("Talk to ${Branding.ASSISTANT}", talk), grant("See shared files", files),
            yes("Display over other apps", phone.overlay), yes("Microphone", phone.mic),
            yes("Notifications", phone.notifications), yes("Notification access", phone.notificationAccess),
        )
        val pcDown = talk is Outcome.Failed && files is Outcome.Failed
        return QuickResult(if (pcDown) "Phone permissions below; the PC's side couldn't be checked." else "What this phone is allowed to do:",
            lines + "Change the PC's side in ${Branding.DESKTOP_APP} > Devices.")
    }

    private object Allowed : QuickActionSpec {
        override val id = "qa_allowed"; override val label = "What this phone may do"; override val glyph = "☑"
        override val description = "Read-only: this phone's PC permissions and Android permissions. Nothing is changed"
        override val feature = "privacy_settings"
        override fun run(context: Context): QuickResult {
            val http = DeviceHttp(context)
            val phone = PhoneStates(
                overlay = try { android.provider.Settings.canDrawOverlays(context) } catch (_: Exception) { false },
                mic = context.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED,
                notifications = androidx.core.app.NotificationManagerCompat.from(context).areNotificationsEnabled(),
                notificationAccess = com.jarvis.local.JarvisNotifications.accessGranted(context),
            )
            return describeAllowed(phone, request(http, "/api/v1/status", timeoutMs = 8_000),
                request(http, "/api/v1/connect/files", timeoutMs = 8_000))
        }
    }

    // ---- 5. notification sync switch ---------------------------------------------------------------------------

    sealed class Toggle {
        object TurnOn : Toggle()
        object TurnOff : Toggle()
        class Blocked(val message: String) : Toggle()
    }

    fun decideNotificationToggle(paired: Boolean, enabled: Boolean, accessGranted: Boolean): Toggle = when {
        enabled -> Toggle.TurnOff
        !paired -> Toggle.Blocked(NOT_PAIRED)
        !accessGranted -> Toggle.Blocked("Android notification access is off. Open Android Settings > Notifications > " +
            "Device & app notifications (or Notification access), allow ${Branding.ASSISTANT}, then tap this again.")
        else -> Toggle.TurnOn
    }

    private object NotificationSync : QuickActionSpec {
        override val id = "qa_notification_sync"; override val label = "Notification sync"; override val glyph = "✉"
        override val description = "Switch showing this phone's notifications on the PC on or off"
        // Not gated by the feature: that gate requires the switch to be ON already, which would make turning it on impossible.
        override val feature: String? = null
        override val confirm: String? = "This changes whether this phone's notifications are shown on the PC."
        override fun run(context: Context): QuickResult {
            val on = com.jarvis.local.JarvisNotifications.enabled(context)
            val paired = try { Jarvis.deviceKey(context) != null } catch (_: Exception) { false }
            return when (val d = decideNotificationToggle(paired, on, com.jarvis.local.JarvisNotifications.accessGranted(context))) {
                is Toggle.Blocked -> QuickResult(d.message)
                Toggle.TurnOff -> { com.jarvis.local.JarvisNotifications.setEnabled(context, false); QuickResult("Notification sync is off. Nothing more leaves this phone.") }
                Toggle.TurnOn -> { com.jarvis.local.JarvisNotifications.setEnabled(context, true)
                    QuickResult("Notification sync is on. The PC still decides whether this phone may show them.") }
            }
        }
    }

    val all: List<QuickActionSpec> = listOf(SendFile, Network, Devices, Allowed, NotificationSync)
}
