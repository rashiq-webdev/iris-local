package com.jarvis.local.help

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.PowerManager
import android.provider.Settings

/**
 * Reads the few facts of THIS phone that the phone checks use, and only when the reader taps (HelpUi calls [collect]
 * from the tap handler, then shows the result as a preview before any check runs). Read-only OS state: the
 * microphone permission, the "display over other apps" permission, the battery optimisation exemption and whether the
 * phone has a network. Nothing is written, sent or logged, no content is read, and the result goes through the
 * [HelpSnapshot] allow-list (no free text) like every other input.
 */
object HelpDiagnostics {
    fun collect(context: Context): HelpSnapshot {
        val app = context.applicationContext
        val permissions = mutableMapOf<String, Any?>()
        permissions["microphone"] = guard {
            if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) "granted" else "denied"
        }
        permissions["overlay"] = guard { if (Settings.canDrawOverlays(app)) "granted" else "denied" }
        permissions["battery_optimization"] = guard {
            val power = app.getSystemService(PowerManager::class.java)
            if (power.isIgnoringBatteryOptimizations(app.packageName)) "exempt" else "optimized"
        }
        val connectivity = guard {
            val manager = app.getSystemService(ConnectivityManager::class.java)
            val caps = manager.getNetworkCapabilities(manager.activeNetwork)
            if (caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) "online" else "offline"
        }
        return HelpSnapshot.from(mapOf("permissions" to permissions, "connectivity" to connectivity))
    }

    private inline fun guard(read: () -> String): String? = try { read() } catch (e: RuntimeException) { null }
}
