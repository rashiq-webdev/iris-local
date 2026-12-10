package com.jarvis.local

import java.io.File
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class WakeSettingTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun onByDefault() {
        assertFalse(WakeSetting.isOff(folder.root))
    }

    @Test fun offIsRememberedAndTurnsBackOn() {
        WakeSetting.setOff(folder.root, true)
        assertTrue(WakeSetting.isOff(folder.root))
        assertTrue(WakeSetting.isOff(File(folder.root.path)))  // a second reader (the other process) sees it
        WakeSetting.setOff(folder.root, false)
        assertFalse(WakeSetting.isOff(folder.root))
    }

    @Test fun turningOnTwiceIsHarmless() {
        WakeSetting.setOff(folder.root, false)
        WakeSetting.setOff(folder.root, false)
        assertFalse(WakeSetting.isOff(folder.root))
    }
}
