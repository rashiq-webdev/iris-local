package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DevicesModelTest {
    @Test
    fun parsesReadingsAndUsesAppNameOnly() {
        val status = JSONObject(
            """
            {"pc":{"system":{"cpu_percent":21.1,"ram_used_gib":8.5,"ram_total_gib":16,
              "battery":{"percent":61},"gpu":[{"name":"RTX 4070","temperature_c":47}],
              "uptime_hours":12.5},"active_window":{"app":"Notepad","title":"Private document"}}}
            """.trimIndent(),
        )
        val state = DevicesModel.parse(status, DevicesPhoneStatus(90, false, "Wi-Fi", "15", "2.0"))
        assertEquals(
            listOf("CPU" to "21%", "RAM" to "8.5 / 16.0 GiB", "Battery" to "61%",
                "GPU" to "RTX 4070 · 47 °C", "Uptime" to "12.5 h", "Active app" to "Notepad"),
            state.pc.map { it.label to it.value },
        )
        assertEquals(
            listOf("90%", "No", "Wi-Fi", "15", "2.0"),
            state.phone.map { it.value },
        )
    }

    @Test
    fun missingAndNullReadingsStayAbsent() {
        val status = JSONObject(
            """{"pc":{"system":{"battery":null,"gpu":[null,{}],"ram_used_gib":4},"active_window":{"title":"Private"}}}""",
        )
        val state = DevicesModel.parse(status, DevicesPhoneStatus())
        assertTrue(state.pc.isEmpty())
        assertTrue(state.phone.isEmpty())
    }

    @Test
    fun hidesAnExecutablePathInsteadOfDisplayingIt() {
        val status = JSONObject("""{"pc":{"active_window":{"app":"C:\\Private\\editor.exe"}}}""")
        assertEquals("Hidden", DevicesModel.parse(status, DevicesPhoneStatus()).pc.single().value)
    }
}
