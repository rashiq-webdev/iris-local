package com.jarvis.local.companion.ui

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ServiceStartPolicyTest {
    @Test fun companionOffAndNotALauncherOpenStartsNothing() {
        assertFalse(ServiceStartPolicy.shouldStart(launcherOpen = false, orbEnabled = false, updatesOn = false))
    }

    @Test fun orbOrUpdatesOnStartsTheServiceOnAnyOpen() {
        assertTrue(ServiceStartPolicy.shouldStart(launcherOpen = false, orbEnabled = true, updatesOn = false))
        assertTrue(ServiceStartPolicy.shouldStart(launcherOpen = false, orbEnabled = false, updatesOn = true))
    }

    @Test fun aLauncherOpenKeepsStartingTheListenerAsBefore() {
        assertTrue(ServiceStartPolicy.shouldStart(launcherOpen = true, orbEnabled = false, updatesOn = false))
    }
}
