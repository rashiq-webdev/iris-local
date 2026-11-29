package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class DeviceStatusTest {
    @Test fun buildsTheReport() {
        val report = DeviceStatus.report(76, true, "realme", "TestPhone 1", "15", "1.0", "wifi")
        assertEquals(76, report.getInt("battery"))
        assertEquals(true, report.getBoolean("charging"))
        assertEquals("realme TestPhone 1", report.getString("model"))
        assertEquals("Android 15", report.getString("os"))
        assertEquals("wifi", report.getString("network"))
    }

    @Test fun anUnknownBatteryIsLeftOut() {
        assertFalse(DeviceStatus.report(null, false, "x", "y", "15", "", "").has("battery"))
        assertFalse(DeviceStatus.report(150, false, "x", "y", "15", "", "").has("battery"))
    }

    @Test fun theManufacturerIsNotRepeated() {
        assertEquals("Google Pixel 9", DeviceStatus.report(50, false, "Google", "Pixel 9", "15", "", "").getString("model"))
        assertEquals("OPPO CPH2581", DeviceStatus.report(50, false, "OPPO", "OPPO CPH2581", "15", "", "").getString("model"))
    }
}
