package com.jarvis.local

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import org.json.JSONObject

/**
 * What this phone tells the PC about itself for My Devices (Jarvis Connect C1): battery, charging, model, Android
 * version, app version and network type. Nothing personal: no location, no contacts, no app list.
 */
object DeviceStatus {
    /** The report, built from plain values (unit tested). */
    fun report(battery: Int?, charging: Boolean, manufacturer: String, model: String, release: String,
               appVersion: String, network: String): JSONObject {
        val out = JSONObject()
        if (battery != null && battery in 0..100) out.put("battery", battery)
        out.put("charging", charging)
        val name = if (model.startsWith(manufacturer, ignoreCase = true)) model else "$manufacturer $model".trim()
        out.put("model", name.take(60))
        out.put("os", "Android $release".take(60))
        out.put("app_version", appVersion.take(60))
        out.put("network", network.take(60))
        return out
    }

    fun collect(context: Context): JSONObject {
        val sticky = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = sticky?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = sticky?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val battery = if (level >= 0 && scale > 0) level * 100 / scale else null
        val plugged = (sticky?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0
        val version = try {
            context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: ""
        } catch (_: Exception) { "" }
        return report(battery, plugged, Build.MANUFACTURER ?: "", Build.MODEL ?: "", Build.VERSION.RELEASE ?: "",
            version, network(context))
    }

    private fun network(context: Context): String = try {
        networkType(context)
    } catch (_: SecurityException) { "" }  // never let this stop the report

    private fun networkType(context: Context): String {
        val manager = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return ""
        val caps = manager.getNetworkCapabilities(manager.activeNetwork) ?: return "offline"
        return when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "other"
        }
    }

    /** Send it to the PC (best effort; the next report retries). */
    fun send(context: Context) {
        val key = Jarvis.deviceKey(context) ?: return
        try {
            val reply = Jarvis.call("/app/status", method = "POST", body = collect(context).toString().toByteArray(),
                deviceKey = key, timeoutMs = 15_000)
            if (reply.status != 200) android.util.Log.w("Jarvis", "status report: ${reply.status} ${reply.body.take(120)}")
        } catch (error: Exception) {
            android.util.Log.w("Jarvis", "status report failed", error)
        }
    }
}
