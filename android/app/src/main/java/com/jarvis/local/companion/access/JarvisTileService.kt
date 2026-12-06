package com.jarvis.local.companion.access

import android.app.PendingIntent
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import com.jarvis.local.R

/**
 * Quick Settings tile: shows or hides the floating orb through [CompanionAccess.controller]. State comes from
 * persisted flags (the tile lives in the main process), never from an in-memory object. Declared disabled in the
 * manifest until the user enables the companion; an active tile, so it is only bound when the system asks.
 */
class JarvisTileService : TileService() {
    override fun onStartListening() = render()

    override fun onClick() {
        val controller = CompanionAccess.controller
        val view = current()
        when (view.click) {
            TileModel.Click.OPEN_ENABLE_SCREEN -> openThroughDoor(AccessTarget.ENABLE)
            TileModel.Click.TOGGLE_ORB -> {
                if (!CompanionAccess.enabled(this)) return openThroughDoor(AccessTarget.ENABLE)
                controller.setOrbVisible(this, !controller.isOrbVisible(this))
                render()
            }
        }
    }

    private fun current(): TileModel.View {
        val controller = CompanionAccess.controller
        return TileModel.view(CompanionAccess.enabled(this), controller.overlayPermissionGranted(this),
            controller.isOrbVisible(this))
    }

    private fun render() {
        val tile = qsTile ?: return
        val view = current()
        tile.state = if (view.state == TileModel.State.ACTIVE) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        tile.label = view.label
        if (Build.VERSION.SDK_INT >= 29) tile.subtitle = view.subtitle
        tile.icon = Icon.createWithResource(this, R.drawable.ic_stat_jarvis)
        tile.updateTile()
    }

    private fun openThroughDoor(target: AccessTarget) {
        val intent = CompanionAccess.launchIntent(this, target).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 34) {  // the Intent overload is removed from use on API 34+ (targetSdk 34 throws)
            startActivityAndCollapse(PendingIntent.getActivity(this, 200 + target.ordinal, intent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
        } else {
            @Suppress("DEPRECATION") startActivityAndCollapse(intent)
        }
    }
}
