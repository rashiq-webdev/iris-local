package com.jarvis.local

import java.util.Locale
import org.json.JSONObject

internal data class DevicesPhoneStatus(
    val batteryPercent: Int? = null,
    val charging: Boolean? = null,
    val network: String? = null,
    val androidVersion: String? = null,
    val appVersion: String? = null,
)

internal data class DevicesState(
    val pc: List<Reading>,
    val phone: List<Reading>,
) {
    data class Reading(val label: String, val value: String)
}

internal object DevicesModel {
    /** Parse the response to GET /api/v1/status (no request body) with caller-supplied phone data. */
    fun parse(status: JSONObject?, phone: DevicesPhoneStatus): DevicesState {
        val pc = status?.optJSONObject("pc")
        val system = pc?.optJSONObject("system")
        val pcReadings = buildList {
            fun addReading(label: String, value: String?) {
                if (value != null) add(DevicesState.Reading(label, value))
            }

            addReading("CPU", system.number("cpu_percent")?.let { "%.0f%%".format(Locale.ROOT, it) })
            val used = system.number("ram_used_gib")
            val total = system.number("ram_total_gib")
            if (used != null && total != null) {
                addReading("RAM", "%.1f / %.1f GiB".format(Locale.ROOT, used, total))
            }
            val battery = system?.optJSONObject("battery")
            addReading("Battery", battery.number("percent")?.let { "%.0f%%".format(Locale.ROOT, it) })
            val gpus = system?.optJSONArray("gpu")
            for (index in 0 until (gpus?.length() ?: 0)) {
                val gpu = gpus?.optJSONObject(index)
                val name = activityPreview(gpu?.opt("name"), 80)
                val temperature = gpu.number("temperature_c") ?: gpu.number("temp_c")
                addReading("GPU", listOfNotNull(name, temperature?.let { "%.0f °C".format(Locale.ROOT, it) })
                    .joinToString(" · ").takeIf { it.isNotEmpty() })
            }
            addReading("Uptime", system.number("uptime_hours")?.let { "%.1f h".format(Locale.ROOT, it) })
            addReading("Active app", activityPreview(pc?.optJSONObject("active_window")?.opt("app"), 80))
        }
        val phoneReadings = listOfNotNull(
            phone.batteryPercent?.takeIf { it in 0..100 }?.let { DevicesState.Reading("Battery", "$it%") },
            phone.charging?.let { DevicesState.Reading("Charging", if (it) "Yes" else "No") },
            phone.network?.takeIf(String::isNotBlank)?.let { DevicesState.Reading("Network", it) },
            phone.androidVersion?.takeIf(String::isNotBlank)?.let { DevicesState.Reading("Android", it) },
            phone.appVersion?.takeIf(String::isNotBlank)?.let { DevicesState.Reading("App version", it) },
        )
        return DevicesState(pcReadings, phoneReadings)
    }

    private fun JSONObject?.number(key: String): Double? = this?.optDouble(key)?.takeIf(Double::isFinite)
}
