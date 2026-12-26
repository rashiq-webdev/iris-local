package com.jarvis.local.help

/**
 * The read-only facts the troubleshooting flows look at, as an allow-list (mirrors `help_diagnostics.normalize_snapshot`):
 * every field is a boolean, a bounded number or a value from a fixed set; anything else is dropped (= unknown). There
 * is NO free-text field: the caller passes the category of the last error ([ERROR_CATEGORIES]), never the message, so
 * no path, address, name or token can ride along. Built from facts the caller already holds; nothing here reads the
 * device, the network or storage.
 */
class HelpSnapshot private constructor(
    val enums: Map<String, String>, val flags: Map<String, Boolean>, val numbers: Map<String, Double>,
    val permissions: Map<String, String>, val services: Map<String, String>, val errorCategory: String?,
) {
    fun text(key: String): String? = enums[key]
    fun flag(key: String): Boolean? = flags[key]
    fun num(key: String): Double? = numbers[key]
    fun perm(name: String): String? = permissions[name]
    fun service(name: String): String? = services[name]

    /** Field, value pairs for the preview the person sees before anything runs (nothing else is ever used). */
    fun entries(): List<Pair<String, String>> = buildList {
        enums.forEach { (k, v) -> add(k to v) }
        flags.forEach { (k, v) -> add(k to v.toString()) }
        numbers.forEach { (k, v) -> add(k to v.toString()) }
        permissions.forEach { (k, v) -> add("permission: $k" to v) }
        services.forEach { (k, v) -> add("service: $k" to v) }
        errorCategory?.let { add("last error category" to it) }
    }

    companion object {
        val ENUMS = mapOf(
            "engine_health" to listOf("ok", "down", "starting", "unknown"),
            "model_status" to listOf("ready", "not_selected", "not_installed", "incompatible", "downloading", "download_interrupted", "failed", "unknown"),
            "connectivity" to listOf("online", "offline", "timeout", "pc_unreachable", "pc_reachable", "unknown"),
            "pairing" to listOf("paired", "unpaired", "failed", "expired", "unknown"),
        )
        val BOOLS = listOf("setup_ready", "model_fits", "on_battery")
        val NUMBERS = mapOf(
            "free_storage_gb" to (0.0 to 1_000_000.0), "needed_storage_gb" to (0.0 to 1_000_000.0),
            "free_memory_gb" to (0.0 to 100_000.0), "needed_memory_gb" to (0.0 to 100_000.0), "installed_model_count" to (0.0 to 100_000.0),
        )
        val PERMISSIONS = mapOf(
            "microphone" to listOf("granted", "denied", "unknown"), "overlay" to listOf("granted", "denied", "unknown"),
            "notification_access" to listOf("granted", "denied", "unknown"), "camera" to listOf("granted", "denied", "unknown"),
            "battery_optimization" to listOf("exempt", "optimized", "granted", "denied", "unknown"),
        )
        val SERVICES = mapOf(
            "background_service" to listOf("running", "stopped", "unknown"), "companion" to listOf("installed", "on", "off", "missing", "unknown"),
            "updater" to listOf("ok", "failed", "unknown"), "startup" to listOf("ok", "failed", "unknown"),
            "privacy_mode" to listOf("on", "off", "unknown"), "video_engine" to listOf("python", "native", "unknown"),
            "video_stream" to listOf("ok", "failed", "fell_back", "unknown"), "remote_display" to listOf("ok", "blank", "unknown"),
            "remote_latency" to listOf("good", "high", "unknown"), "speech" to listOf("ok", "failed", "unknown"),
            "bluetooth_audio" to listOf("connected", "disconnected", "unknown"), "audio_input" to listOf("ok", "silent", "unknown"),
        )
        /** The categories help_errors.py puts an error in, plus "none" (no error) and "unknown". */
        val ERROR_CATEGORIES = listOf("auth", "engine", "model", "network", "pairing", "permission", "policy", "request", "resources",
            "security", "service", "none", "unknown")

        /** Coerces any map to the allow-listed shape. Wrong types, unknown keys and out-of-set values are dropped. */
        fun from(raw: Map<String, Any?>?): HelpSnapshot {
            val r = raw ?: emptyMap()
            val enums = ENUMS.mapNotNull { (k, allowed) -> (r[k] as? String)?.takeIf { it in allowed }?.let { k to it } }.toMap()
            val flags = BOOLS.mapNotNull { k -> (r[k] as? Boolean)?.let { k to it } }.toMap()
            val numbers = NUMBERS.mapNotNull { (k, range) ->
                val v = r[k]
                val d = (v as? Number)?.toDouble()
                if (v is Boolean || d == null || !d.isFinite() || d < range.first || d > range.second) null
                else k to (if (k == "installed_model_count") d.toLong().toDouble() else Math.round(d * 100.0) / 100.0)
            }.toMap()
            fun group(name: String, table: Map<String, List<String>>): Map<String, String> {
                val m = r[name] as? Map<*, *> ?: return emptyMap()
                return table.mapNotNull { (k, allowed) -> (m[k] as? String)?.takeIf { it in allowed }?.let { k to it } }.toMap()
            }
            val category = (r["last_error_category"] as? String)?.takeIf { it in ERROR_CATEGORIES }
            return HelpSnapshot(enums, flags, numbers, group("permissions", PERMISSIONS), group("services", SERVICES), category)
        }
    }
}

enum class HelpStatus { OK, PROBLEM, UNKNOWN, EXPECTED;
    val wire: String get() = name.lowercase()
}

sealed interface HelpAction {
    /** A short instruction (plain text; never a command, URL or path). */
    data class Say(val text: String) : HelpAction
    /** A registered navigation entry ([HelpRegistry]) the app's own UI opens. */
    data class Nav(val entry: HelpNavEntry) : HelpAction
}

data class HelpFlowStep(val id: String, val question: String, val status: HelpStatus, val explanation: String, val nextActions: List<HelpAction>)

data class HelpFlowResult(
    val flowId: String, val title: String, val outcome: String, val primary: String?, val steps: List<HelpFlowStep>,
    val nextActions: List<HelpAction>, val articleId: String, val notes: List<String>,
)

/**
 * The deterministic troubleshooting flows that make sense on the phone: a port of `jarvis_core/help_troubleshoot.py`
 * for every flow whose article is not Windows-only (HelpFlowsTest asserts that rule against the KB; the other nine are
 * about the PC app: engine, models, downloads, storage, updates, startup, video engine). Texts are the Python texts;
 * next actions that open a screen of the Windows app are left out, the instructions and the Android navigation stay.
 * HelpParityTest checks outcomes, step statuses and next actions against a fixture generated from the Python flows.
 */
object HelpFlows {
    private val ANDROID_DEVICES = HelpAction.Nav(HelpRegistry.nav("android.open_tab", "tab" to "devices"))
    private val ANDROID_PHONE = HelpAction.Nav(HelpRegistry.nav("android.open_screen", "screen" to "this_phone"))
    private fun say(text: String) = HelpAction.Say(text)

    private class Check(
        val id: String, val question: String, val ok: String, val problem: String,
        val evaluate: (HelpSnapshot) -> HelpStatus, val actions: List<HelpAction> = emptyList(),
        val unknown: String = "Help could not tell: this was not part of the information available.", val expected: String = "",
    )

    private class Flow(val id: String, val title: String, val articleId: String, val checks: List<Check>, val notes: List<String> = emptyList())

    private fun isIn(value: String?, bad: List<String>, good: List<String>? = null): HelpStatus {
        if (value == null || value == "unknown") return HelpStatus.UNKNOWN
        if (value in bad) return HelpStatus.PROBLEM
        return if (good == null || value in good) HelpStatus.OK else HelpStatus.UNKNOWN
    }

    private fun less(have: Double?, need: Double?): HelpStatus =
        if (have == null || need == null) HelpStatus.UNKNOWN else if (have < need) HelpStatus.PROBLEM else HelpStatus.OK

    private fun errorIs(v: HelpSnapshot, vararg bad: String): HelpStatus {
        val c = v.errorCategory ?: return HelpStatus.UNKNOWN
        return if (c in bad) HelpStatus.PROBLEM else HelpStatus.OK
    }

    private val ENGINE = Check("engine_running", "Is the local AI engine running?", "The AI engine answered.",
        "The AI engine is not answering. The program that runs the AI on this PC is stopped or still starting.",
        { isIn(it.text("engine_health"), listOf("down", "starting"), listOf("ok")) },
        listOf(say("If the PC just started, wait about a minute."), say("If it stays down, restart the PC, then use Repair in Settings, About.")))
    private val ONLINE = Check("device_online", "Is this device online?", "This device is online.",
        "This device has no internet or network connection.", { isIn(it.text("connectivity"), listOf("offline")) },
        listOf(say("Connect to Wi-Fi or mobile data, then try again.")))
    private val PAIRED = Check("paired", "Is this device paired with the PC?", "The device is paired.",
        "The device is not paired, or its pairing is no longer valid.",
        { isIn(it.text("pairing"), listOf("unpaired", "failed", "expired"), listOf("paired")) },
        listOf(say("Pair again with a new code.")))
    private val SIGNIN = Check("signin_accepted", "Did the PC accept this device's sign-in?", "No sign-in problem was reported.",
        "The PC refused this device's sign-in. This is a permission problem, not a network problem.",
        { errorIs(it, "auth", "permission") },
        listOf(say("Check My devices, then pair again if the device is missing.")))
    private val REACH = Check("pc_reachable", "Can the PC be reached?", "The PC answered.",
        "The PC cannot be reached: it may be asleep or off, {product} may be closed, or the private network is down.",
        { isIn(it.text("connectivity"), listOf("pc_unreachable", "timeout"), listOf("online", "pc_reachable")) },
        listOf(say("Check that the PC is on, awake and that {product} is running."), say("Check Tailscale on both devices if you use it."), ANDROID_DEVICES))

    private fun perm(id: String, name: String, question: String, ok: String, problem: String, actions: List<HelpAction>,
                     bad: List<String> = listOf("denied"), good: List<String> = listOf("granted")) =
        Check(id, question, ok, problem, { isIn(it.perm(name), bad, good) }, actions)

    private val FLOWS: List<Flow> = listOf(
        Flow("pc_disconnected", "PC disconnected", "con.phone-cannot-connect", listOf(ONLINE, PAIRED, REACH, SIGNIN)),
        Flow("pairing_failed", "Pairing failed", "con.pairing-failed", listOf(ONLINE,
            Check("pairing_state", "Is there a valid pairing?", "The pairing is valid.",
                "The pairing did not complete or has expired. A code works once and lasts 5 minutes.",
                { isIn(it.text("pairing"), listOf("unpaired", "failed", "expired"), listOf("paired")) },
                listOf(say("Start a new pairing on the PC and enter the new code at once."))), SIGNIN)),
        Flow("network_timeout", "Network timeout", "con.network-timeout", listOf(ONLINE,
            Check("answers_in_time", "Does the other side answer in time?", "Answers arrived in time.",
                "The other side is too slow to answer or does not answer.",
                { isIn(it.text("connectivity"), listOf("timeout", "pc_unreachable"), listOf("online", "pc_reachable")) },
                listOf(say("Check that both devices are online and the PC is awake."), say("Try again in a moment."))))),
        Flow("mic_permission_denied", "Microphone permission denied", "voice.cannot-hear-me", listOf(
            perm("mic_allowed", "microphone", "Is the microphone allowed for the app?", "The microphone is allowed.",
                "The microphone is blocked for the app, so it cannot hear you.",
                listOf(ANDROID_PHONE, say("Allow the microphone for the app in the device settings."))))),
        Flow("voice_recognition_failure", "Voice recognition failure", "voice.recognition-failure", listOf(
            perm("mic_allowed", "microphone", "Is the microphone allowed?", "The microphone is allowed.", "The microphone is blocked.",
                listOf(say("Allow the microphone in the device settings."))),
            Check("hears_sound", "Is the microphone picking up sound?", "Sound is coming in.", "The microphone is silent.",
                { isIn(it.service("audio_input"), listOf("silent"), listOf("ok")) },
                listOf(say("Check that the right microphone is selected and not muted."))),
            Check("speech_engine", "Is speech recognition working?", "Speech recognition is working.",
                "Speech recognition failed. Tamil needs its own speech model and can be slow while the graphics card is busy.",
                { isIn(it.service("speech"), listOf("failed"), listOf("ok")) },
                listOf(say("Try a short, clear sentence in a quiet place."))), ENGINE)),
        Flow("bluetooth_audio", "Bluetooth audio", "voice.bluetooth", listOf(
            Check("bt_connected", "Is the Bluetooth device connected?", "The Bluetooth device is connected.", "The Bluetooth device is not connected.",
                { isIn(it.service("bluetooth_audio"), listOf("disconnected"), listOf("connected")) },
                listOf(say("Reconnect the headset in the device's Bluetooth settings."))),
            Check("bt_hears", "Is sound coming through?", "Sound is coming through.", "No sound is coming through.",
                { isIn(it.service("audio_input"), listOf("silent"), listOf("ok")) },
                listOf(say("Switch back to the device's own microphone and speaker to compare.")))),
            listOf("Bluetooth headsets have not been tested with the product; these checks are general.")),
        Flow("remote_lag", "Remote desktop lag", "rd.lag", listOf(ONLINE,
            Check("link_speed", "Is the link between the devices slow?", "No slow link was reported.", "The link is slow or delayed.",
                { isIn(it.service("remote_latency"), listOf("high"), listOf("good")) },
                listOf(say("Move closer to the router or use the same Wi-Fi as the PC."), say("Choose a lower quality in the remote desktop view."))),
            Check("pc_busy", "Is the PC busy with a big AI task?", "No conflict was reported.", "The PC is out of memory, which slows everything.",
                { less(it.num("free_memory_gb"), it.num("needed_memory_gb")) },
                listOf(say("Close big programs on the PC."))))),
        Flow("blank_remote_display", "Blank remote display", "rd.blank-display", listOf(
            Check("privacy_mode", "Is Privacy Mode on?", "Privacy Mode is off.", "Privacy Mode is on.",
                { if (it.service("privacy_mode") == "on") HelpStatus.EXPECTED else isIn(it.service("privacy_mode"), emptyList(), listOf("off")) },
                expected = "Privacy Mode is on. The PC's own screens are dark on purpose while you work remotely; the remote view should still show the PC."),
            Check("video_ok", "Is the video stream working?", "The video stream is working.", "The video stream failed.",
                { isIn(it.service("video_stream"), listOf("failed", "fell_back"), listOf("ok")) },
                listOf(say("Switch the screen video engine to Python and reconnect."))),
            Check("display_state", "Does the remote view show a blank picture?", "The picture is not blank.", "The remote picture is blank.",
                { isIn(it.service("remote_display"), listOf("blank"), listOf("ok")) },
                listOf(say("Reconnect to the PC."), say("If the PC is locked or asleep, wake it at the PC."))))),
        Flow("companion_missing", "Companion missing", "comp.missing", listOf(
            Check("companion_present", "Is the floating Companion installed and switched on?", "The Companion is present.",
                "The Companion is not installed or not switched on. It is off until you turn it on.",
                { isIn(it.service("companion"), listOf("missing", "off"), listOf("installed", "on")) },
                listOf(ANDROID_PHONE, say("Turn the Companion on in the app."))),
            perm("overlay_allowed", "overlay", "Is 'Display over other apps' allowed?", "The overlay permission is granted.",
                "The overlay permission is denied.", listOf(say("Allow 'Display over other apps' for the app in Android settings."))))),
        Flow("overlay_permission_denied", "Overlay permission denied", "comp.overlay-permission", listOf(
            perm("overlay_allowed", "overlay", "Is 'Display over other apps' allowed?", "The overlay permission is granted.",
                "The overlay permission is denied, so the floating button cannot appear.",
                listOf(ANDROID_PHONE, say("Allow 'Display over other apps' for the app in Android settings."))))),
        Flow("background_service_stopped", "Background service stopped", "comp.battery-optimization", listOf(
            Check("service_running", "Is the app's background service running?", "The service is running.", "The background service has stopped.",
                { isIn(it.service("background_service"), listOf("stopped"), listOf("running")) },
                listOf(say("Open the app once to start it again."))),
            perm("battery_unrestricted", "battery_optimization", "Is the app exempt from battery optimisation?",
                "The app is exempt from battery optimisation.", "Battery optimisation may stop the app in the background.",
                listOf(say("In Android settings, set the app's battery use to unrestricted.")),
                bad = listOf("optimized", "denied"), good = listOf("exempt", "granted")))),
        Flow("battery_optimization", "Battery optimisation", "comp.battery-optimization", listOf(
            Check("battery_unrestricted", "Is the app exempt from battery optimisation?", "The app is exempt.",
                "Battery optimisation is on for the app and may stop it.",
                { isIn(it.perm("battery_optimization"), listOf("optimized", "denied"), listOf("exempt", "granted")) },
                listOf(say("In Android settings, set the app's battery use to unrestricted."),
                    say("Some phone makers have extra background limits; check the maker's own battery page."))))),
    )

    val FLOW_IDS: List<String> = FLOWS.map { it.id }
    fun articleOf(flowId: String): String? = FLOWS.firstOrNull { it.id == flowId }?.articleId
    fun titleOf(flowId: String): String? = FLOWS.firstOrNull { it.id == flowId }?.title
    /** The phone flow an article offers ("Check this phone"), if any. */
    fun flowForArticle(articleFlowId: String?): String? = articleFlowId?.takeIf { it in FLOW_IDS }

    private fun fill(a: HelpAction): HelpAction = if (a is HelpAction.Say) HelpAction.Say(HelpBrand.fill(a.text)) else a

    private fun step(check: Check, status: HelpStatus): HelpFlowStep {
        val text = when (status) {
            HelpStatus.OK -> check.ok
            HelpStatus.PROBLEM -> check.problem
            HelpStatus.EXPECTED -> check.expected.ifEmpty { check.problem }
            HelpStatus.UNKNOWN -> check.unknown
        }
        return HelpFlowStep(check.id, HelpBrand.fill(check.question), status, HelpBrand.fill(text),
            if (status == HelpStatus.PROBLEM || status == HelpStatus.EXPECTED) check.actions.map(::fill) else emptyList())
    }

    /** Runs one flow against a snapshot. Pure and deterministic; throws only for an unknown flow id. */
    fun run(flowId: String, snapshot: HelpSnapshot): HelpFlowResult {
        val flow = FLOWS.first { it.id == flowId }
        val steps = flow.checks.map { check ->
            val status = try { check.evaluate(snapshot) } catch (e: RuntimeException) { HelpStatus.UNKNOWN }
            step(check, status)
        }
        var primary = steps.firstOrNull { it.status == HelpStatus.PROBLEM }
        val expected = steps.firstOrNull { it.status == HelpStatus.EXPECTED }
        val outcome = when {
            primary != null && expected == null -> "problem_found"
            expected != null -> { primary = expected; "expected_behavior" }
            steps.any { it.status == HelpStatus.UNKNOWN } -> "inconclusive"
            else -> "all_checks_passed"
        }
        return HelpFlowResult(flow.id, flow.title, outcome, primary?.id, steps, primary?.nextActions.orEmpty(), flow.articleId,
            flow.notes.map(HelpBrand::fill))
    }
}
