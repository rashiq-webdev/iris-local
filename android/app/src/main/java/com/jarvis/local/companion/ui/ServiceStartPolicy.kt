package com.jarvis.local.companion.ui

/**
 * When the app opens, should JarvisService (which hosts the orb and the live update refresh) be started? A launcher open
 * always did (the listener). Any other open of the app (a notification or shortcut intent, an update, a restart after
 * force-stop) starts it only when the Companion orb or its update sync is on; with the Companion off nothing new runs.
 */
object ServiceStartPolicy {
    fun shouldStart(launcherOpen: Boolean, orbEnabled: Boolean, updatesOn: Boolean): Boolean =
        launcherOpen || orbEnabled || updatesOn
}
