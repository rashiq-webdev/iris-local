package com.jarvis.local.companion.ui

import com.jarvis.local.Branding
import org.junit.Assert.*
import org.junit.Test

class RemotePcActionsTest {
    private val ok = { r: PcRequest, _: String -> PcReply(200, "{}") }
    private val statusJson = """{"busy":true,"stage":"thinking","locked":false,"paused":false,"pending":null,
      "pc":{"system":{"cpu_percent":12.5,"ram_percent":61,"ram_used_gib":19.2,"ram_total_gib":31.8,
      "battery":{"percent":82,"charging":true},"gpu":[{"name":"RTX 4070","temperature_c":"45","utilization_percent":"5"}]}},
      "claude_code":[{"state":"working"},{"state":"closed"}],"codex":[{"state":"needs_you"}]}"""

    @Test fun requestsAreBuiltExactly() {
        assertEquals("/api/v1/status", RemotePcActionLogic.statusRequest().path)
        val b = org.json.JSONObject(RemotePcActionLogic.privacyRequest(true).body!!)
        assertTrue(b.getBoolean("on") && b.getBoolean("confirmed") && b.length() == 2)
        assertEquals("/api/v1/connect/privacy", RemotePcActionLogic.privacyRequest(false).path)
        assertEquals("lock", org.json.JSONObject(RemotePcActionLogic.lockRequest().body!!).getString("action"))
        assertEquals("POST", RemotePcActionLogic.lockRequest().method)
    }

    @Test fun statusSuccess() {
        val r = RemotePcCall.execute("k", RemotePcActionLogic.statusRequest(), { _, _ -> PcReply(200, statusJson) }, RemotePcActionLogic::parseStatus)
        val text = r.lines.joinToString("\n")
        assertTrue(text, "Battery: 82%, charging" in text && "CPU 13%" in text && "GPU RTX 4070: 5% load, 45 C" in text)
        assertTrue("${Branding.ASSISTANT} is working: thinking." in text && "Claude Code: 1 working" in text && "Codex: 1 need you" in text)
    }

    @Test fun statusLoadPending() {
        assertTrue(RemotePcActionLogic.loadPending(PcReply(200, """{"pc":null,"busy":false}""")))
        assertFalse(RemotePcActionLogic.loadPending(PcReply(200, statusJson)))
        assertFalse(RemotePcActionLogic.loadPending(PcReply(200, "not json")))
    }

    @Test fun refusalShowsPcReason() {
        val r = RemotePcCall.execute("k", RemotePcActionLogic.lockRequest(), { _, _ -> PcReply(403, """{"error":"This device isn't allowed to: x."}""") }, RemotePcActionLogic::parseLock)
        assertEquals("This device isn't allowed to: x.", r.message)
        assertEquals("The PC couldn't do it (error 500).", RemotePcCall.execute("k", RemotePcActionLogic.lockRequest(), { _, _ -> PcReply(500, "oops") }, RemotePcActionLogic::parseLock).message)
    }

    @Test fun notPairedAndUnreachable() {
        var called = false
        assertEquals(RemotePcCall.NOT_PAIRED, RemotePcCall.execute(null, RemotePcActionLogic.lockRequest(), { _, _ -> called = true; PcReply(200, "") }, RemotePcActionLogic::parseLock).message)
        assertFalse(called)
        assertEquals(RemotePcCall.UNREACHABLE, RemotePcCall.execute("k", RemotePcActionLogic.lockRequest(), { _, _ -> throw java.io.IOException("x") }, RemotePcActionLogic::parseLock).message)
    }

    @Test fun malformedJson() {
        assertEquals(RemotePcCall.UNREADABLE, RemotePcCall.execute("k", RemotePcActionLogic.statusRequest(), { _, _ -> PcReply(200, "<html>") }, RemotePcActionLogic::parseStatus).message)
        assertEquals(RemotePcCall.UNREADABLE, RemotePcCall.execute("k", RemotePcActionLogic.lockRequest(), { _, _ -> PcReply(200, "") }, RemotePcActionLogic::parseLock).message)
    }

    @Test fun privacyAndLockReplies() {
        assertTrue(RemotePcActionLogic.parsePrivacy(true, PcReply(200, """{"ok":true,"on":true}""")).message.contains("is on"))
        assertTrue(RemotePcActionLogic.parsePrivacy(false, PcReply(200, """{"ok":true,"on":false}""")).message.contains("locking"))
        assertEquals("Privacy Mode is still off.", RemotePcActionLogic.parsePrivacy(true, PcReply(200, """{"on":false}""")).message)
        assertEquals("The PC is locked.", RemotePcActionLogic.parseLock(PcReply(200, """{"ok":true,"locked":true}""")).message)
        assertTrue(RemotePcActionLogic.parseLock(PcReply(200, """{"ok":true}""")).message.contains("didn't confirm"))
    }

    @Test fun hostileTextIsPlainAndBounded() {
        val evil = "{\"busy\":true,\"stage\":\"a\\u0007\\nb${"x".repeat(500)}\",\"pc\":{\"system\":{\"gpu\":[{\"name\":\"G\\u0000\\u001b[31mPU\"}]}}}"
        val r = RemotePcActionLogic.parseStatus(PcReply(200, evil)).bounded()
        assertTrue(r.lines.all { l -> l.none { it.isISOControl() } && l.length <= 140 })
        assertTrue(r.lines.size <= QuickResult.MAX_LINES)
        assertTrue(RemotePcCall.errorOf("{\"error\":\"The PC\\nsaid\\u0007 no\"}", 403).none { it.isISOControl() })
        assertTrue(RemotePcCall.errorOf("{\"error\":\"" + "e".repeat(999) + "\"}", 400).length <= 160)
    }

    @Test fun specsAreGatedAndConfirmed() {
        val byId = RemotePcActions.all.associateBy { it.id }
        assertEquals(setOf("qa_pc_status", "qa_privacy_on", "qa_privacy_off", "qa_pc_lock"), byId.keys)
        assertNull(byId["qa_pc_status"]!!.confirm)
        assertNotNull(byId["qa_pc_lock"]!!.confirm); assertNotNull(byId["qa_privacy_on"]!!.confirm); assertNotNull(byId["qa_privacy_off"]!!.confirm)
        assertEquals("power_controls", byId["qa_pc_lock"]!!.feature)
        assertEquals("privacy_mode", byId["qa_privacy_on"]!!.feature)
        assertEquals("pc_status", byId["qa_pc_status"]!!.feature)
        assertEquals(RemotePcActions.all.size, RemotePcActions.all.map { it.id }.toSet().size)
    }
}
