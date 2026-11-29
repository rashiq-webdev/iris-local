package com.jarvis.local

import android.content.ComponentName
import android.content.Context
import android.provider.Settings

internal fun phoneControlEnabled(context: Context): Boolean {
    val phoneControl = ComponentName(context, PhoneControl::class.java).flattenToString()
    return Settings.Secure.getString(context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
        .orEmpty().split(':').any { entry ->
            ComponentName.unflattenFromString(entry)?.flattenToString().equals(phoneControl, ignoreCase = true)
        }
}
