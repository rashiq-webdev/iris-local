package com.jarvis.local.companion.ui

import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import com.jarvis.local.companion.access.CompanionController

/**
 * The Quick Settings tile, shortcuts and widgets live in the app process; the orb lives in ":listener" (the service).
 * They share the orb's settings FILE and a package-scoped broadcast, never memory. Showing the orb here is "enabled and
 * not paused" in that file; the service re-reads it and draws (or removes) the windows itself, and still checks the
 * overlay permission. Nothing here turns the companion on: with it off, every call is a no-op.
 */
object OrbProcessController : CompanionController {
    override fun overlayPermissionGranted(context: Context) =
        Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(context)

    override fun isOrbVisible(context: Context): Boolean {
        val config = OrbConfig.read(CompanionOverlayController.configFile(context))
        return config.enabled && !config.paused && overlayPermissionGranted(context)
    }

    override fun setOrbVisible(context: Context, visible: Boolean) {
        val file = CompanionOverlayController.configFile(context)
        val config = OrbConfig.read(file)
        if (!config.enabled || !overlayPermissionGranted(context)) return  // never enables the companion by itself
        OrbConfig.write(file, config.copy(paused = !visible).sane())
        CompanionOverlayController.notifyChanged(context)
        com.jarvis.local.companion.access.CompanionAccess.refreshTile(context)
    }

    /** The panel is drawn by the service; from here the safest honest answer is to show the orb and let the user tap it. */
    override fun openPanel(context: Context): Boolean {
        if (!isOrbVisible(context)) { setOrbVisible(context, true) }
        return isOrbVisible(context)
    }

    override fun openEnableScreen(context: Context): Boolean = try {
        context.startActivity(Intent(context, CompanionSetupActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (_: Exception) { false }
}
