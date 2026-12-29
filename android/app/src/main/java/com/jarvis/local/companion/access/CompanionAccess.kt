package com.jarvis.local.companion.access

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import android.service.quicksettings.TileService
import android.widget.RemoteViews
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import com.jarvis.local.R

/**
 * What the overlay lane implements later (the floating orb). Everything outside the app talks to this tiny interface.
 *
 * Process note: the tile, widgets, shortcuts and share target run in the MAIN process; JarvisService and its
 * notification run in ":listener". Static fields do not cross, so state the outside entry points need (companion on,
 * orb visible, unread, favorites) is persisted in [CompanionAccess] preferences, never read from an in-memory object.
 */
interface CompanionController {
    fun overlayPermissionGranted(context: Context): Boolean
    fun isOrbVisible(context: Context): Boolean
    /** Show or hide the orb. Must be a no-op when the companion is off. */
    fun setOrbVisible(context: Context, visible: Boolean)
    /** Open the shortcut panel. Returns false when it cannot (the caller then opens the app). */
    fun openPanel(context: Context): Boolean
    /** Open the explanation / enable screen (what the companion does, the overlay permission). False: not available. */
    fun openEnableScreen(context: Context): Boolean
}

/** Default until the overlay lane registers its own: remembers the orb flag only, draws nothing. */
object NoOpCompanionController : CompanionController {
    override fun overlayPermissionGranted(context: Context) =
        Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(context)
    override fun isOrbVisible(context: Context) = CompanionAccess.prefs(context).getBoolean("orb_visible", false)
    override fun setOrbVisible(context: Context, visible: Boolean) {
        if (CompanionAccess.enabled(context)) CompanionAccess.prefs(context).edit().putBoolean("orb_visible", visible).apply()
    }
    override fun openPanel(context: Context) = false
    override fun openEnableScreen(context: Context) = false
}

/**
 * The integration seam for the companion's state. companion-core / overlay call [sync] when the user turns the
 * companion on or off, [setFavorites] when favorites change and [setUnread] when the event store changes: those are
 * the only moments the widgets and shortcuts are redrawn (no polling, no periodic update).
 */
object CompanionAccess {
    private const val PREFS = "companion_access"

    @Volatile var controller: CompanionController = com.jarvis.local.companion.ui.OrbProcessController

    fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    fun enabled(context: Context) = prefs(context).getBoolean("enabled", false)
    fun unread(context: Context) = prefs(context).getInt("unread", 0)
    fun favorites(context: Context): List<String> =
        prefs(context).getString("favorites", "")!!.split(',').filter { it.isNotBlank() }

    private val components = listOf(
        "companion.access.ShareAskActivity", "companion.access.JarvisTileService",
        "companion.access.JarvisWidgetSmall", "companion.access.JarvisWidgetWide")

    /** Opt in or out: enables or disables every outside entry point, and redraws widgets and shortcuts. */
    fun sync(context: Context, enabled: Boolean) {
        val app = context.applicationContext
        prefs(app).edit().putBoolean("enabled", enabled).apply()
        components.forEach {
            app.packageManager.setComponentEnabledSetting(ComponentName(app.packageName, "com.jarvis.local.$it"),
                if (enabled) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                PackageManager.DONT_KILL_APP)
        }
        refreshAll(app)
    }

    fun setFavorites(context: Context, ids: List<String>) {
        val app = context.applicationContext
        val clean = ids.mapNotNull { AccessTarget.fromId(it)?.id }.distinct().take(8)
        if (clean == favorites(app)) return
        prefs(app).edit().putString("favorites", clean.joinToString(",")).apply()
        refreshAll(app)
    }

    fun setUnread(context: Context, count: Int) {
        val app = context.applicationContext
        val value = count.coerceAtLeast(0)
        if (value == unread(app)) return
        prefs(app).edit().putInt("unread", value).apply()
        updateWidgets(app)
    }

    /** Ask the system to refresh the tile (it is an active tile: it is only bound when asked). */
    fun refreshTile(context: Context) {
        try {
            TileService.requestListeningState(context, ComponentName(context, JarvisTileService::class.java))
        } catch (_: Exception) { }
    }

    fun refreshAll(context: Context) {
        updateWidgets(context); publishShortcuts(context); refreshTile(context)
    }

    // ---------------------------------------------------------------------------------------------- launching
    fun launchIntent(context: Context, target: AccessTarget): Intent =
        Intent(AccessLaunchActivity.ACTION, null, context, AccessLaunchActivity::class.java)
            .putExtra(AccessLaunchActivity.EXTRA_TARGET, target.id)

    fun pending(context: Context, target: AccessTarget): PendingIntent =
        PendingIntent.getActivity(context, 100 + target.ordinal, launchIntent(context, target),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    // ---------------------------------------------------------------------------------------------- widgets
    private val lastWidget = HashMap<Int, WidgetModel.View>()

    fun updateWidgets(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        for ((cls, size) in listOf(JarvisWidgetSmall::class.java to WidgetModel.Size.SMALL,
            JarvisWidgetWide::class.java to WidgetModel.Size.WIDE)) {
            val ids = manager.getAppWidgetIds(ComponentName(context, cls))
            if (ids.isEmpty()) continue
            val view = WidgetModel.view(enabled(context), unread(context), favorites(context), size)
            for (id in ids) {
                if (!WidgetModel.changed(synchronized(lastWidget) { lastWidget[id] }, view)) continue
                manager.updateAppWidget(id, remoteViews(context, view, size))
                synchronized(lastWidget) { lastWidget[id] = view }
            }
        }
    }

    internal fun remoteViews(context: Context, view: WidgetModel.View, size: WidgetModel.Size): RemoteViews {
        val layout = if (size == WidgetModel.Size.WIDE) R.layout.companion_widget_wide else R.layout.companion_widget_small
        val views = RemoteViews(context.packageName, layout)
        views.setTextViewText(R.id.cw_unread, view.unreadText)
        views.setTextViewText(R.id.cw_caption, view.caption)
        views.setOnClickPendingIntent(R.id.cw_root, pending(context, if (view.enabled) AccessTarget.ASK else AccessTarget.ENABLE))
        val ids = intArrayOf(R.id.cw_b1, R.id.cw_b2, R.id.cw_b3, R.id.cw_b4)
        ids.forEachIndexed { index, id ->
            val button = view.buttons.getOrNull(index)
            if (button == null) views.setViewVisibility(id, android.view.View.GONE)
            else {
                views.setViewVisibility(id, android.view.View.VISIBLE)
                views.setTextViewText(id, button.label)
                views.setOnClickPendingIntent(id, pending(context, button.target))
            }
        }
        return views
    }

    // ---------------------------------------------------------------------------------------------- shortcuts
    /** Dynamic shortcuts mirroring favorites; rate-limited, capped, removed while the companion is off. */
    fun publishShortcuts(context: Context) {
        try {
            val plan = ShortcutPlan.dynamic(enabled(context), favorites(context),
                ShortcutManagerCompat.getMaxShortcutCountPerActivity(context))
            val key = plan.joinToString(",") { it.id }
            val p = prefs(context)
            val changed = key != p.getString("shortcuts_published", null)
            val now = System.currentTimeMillis()
            if (!ShortcutPlan.shouldPush(now, p.getLong("shortcuts_at", 0L), changed)) return
            // Android remembers a shortcut's icon by its resource name, so ic_stat_jarvis keeps its name across updates.
            val list = plan.map {
                ShortcutInfoCompat.Builder(context, "fav_" + it.id).setShortLabel(it.label).setLongLabel(it.label)
                    .setIcon(IconCompat.createWithResource(context, R.drawable.ic_stat_jarvis))
                    .setIntent(launchIntent(context, it)).build()
            }
            if (ShortcutManagerCompat.setDynamicShortcuts(context, list))
                p.edit().putString("shortcuts_published", key).putLong("shortcuts_at", now).apply()
        } catch (_: Exception) { }  // a rate-limited or unsupported launcher: the static shortcuts still work
    }
}
