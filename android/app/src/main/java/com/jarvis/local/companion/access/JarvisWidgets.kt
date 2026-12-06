package com.jarvis.local.companion.access

import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context

/**
 * Home-screen widgets (small: unread + 3 shortcuts, wide: unread + 4). Event-driven: updatePeriodMillis is 0 and
 * [CompanionAccess.updateWidgets] runs only when the unread count, favorites or opt-in change. The system calls
 * onUpdate once when a widget is added, which draws from persisted state.
 */
abstract class CompanionWidgetProvider(private val size: WidgetModel.Size) : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val view = WidgetModel.view(CompanionAccess.enabled(context), CompanionAccess.unread(context),
            CompanionAccess.favorites(context), size)
        for (id in ids) manager.updateAppWidget(id, CompanionAccess.remoteViews(context, view, size))
    }
}

class JarvisWidgetSmall : CompanionWidgetProvider(WidgetModel.Size.SMALL)
class JarvisWidgetWide : CompanionWidgetProvider(WidgetModel.Size.WIDE)
