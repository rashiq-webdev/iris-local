package com.jarvis.local.companion.ui

import com.jarvis.local.Branding
import com.jarvis.local.ShareUpload
import com.jarvis.local.companion.ui.ConnectActions.NetFacts
import com.jarvis.local.companion.ui.ConnectActions.Outcome
import com.jarvis.local.companion.ui.ConnectActions.PcHttp
import com.jarvis.local.companion.ui.ConnectActions.Reply
import com.jarvis.local.companion.ui.ConnectActions.Route
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException

class ConnectActionsTest {
    private fun http(status: Int, body: String) = PcHttp { _, _, _, _ -> Reply(status, body) }
    private val unreachable = PcHttp { _, _, _, _ -> throw IOException("timeout to 100.64.1.1") }
    private val unpaired = PcHttp { _, _, _, _ -> throw ConnectActions.NotPaired() }
    private val shares = """{"shares":[{"id":"s1","name":"Inbox","write":true,"inbox":true,"available":true}]}"""
    private fun failed(o: Outcome) = (o as Outcome.Failed).message

    @Test fun catalogHasUniqueQaIdsAndTheRightFeatures() {
        val all = ConnectActions.all
        assertEquals(all.size, all.map { it.id }.toSet().size)
        assertTrue(all.all { it.id.startsWith("qa_") })
        assertEquals("file_transfer", QuickActionCatalog.byId("qa_send_file")!!.feature)
        assertTrue(QuickActionCatalog.byId("qa_send_file")!!.foreground)
        assertTrue(QuickActionCatalog.byId("qa_send_file") is ConnectActions.PickedFileAction)
        assertEquals("network_status", QuickActionCatalog.byId("qa_network_status")!!.feature)
        assertEquals("paired_devices", QuickActionCatalog.byId("qa_paired_devices")!!.feature)
        assertEquals("privacy_settings", QuickActionCatalog.byId("qa_allowed")!!.feature)
        assertTrue(QuickActionCatalog.byId("qa_notification_sync")!!.confirm != null)
    }

    @Test fun requestMapsSuccessRefusalNotPairedAndUnreachable() {
        assertTrue(ConnectActions.request(http(200, "{}"), "/x") is Outcome.Ok)
        assertEquals("This device isn't allowed to: share the clipboard.",
            failed(ConnectActions.request(http(403, """{"error":"This device isn't allowed to: share the clipboard."}"""), "/x")))
        assertTrue(failed(ConnectActions.request(unpaired, "/x")).contains("isn't paired"))
        val gone = failed(ConnectActions.request(unreachable, "/x"))
        assertTrue(gone.contains("Can't reach")); assertFalse(gone.contains("100.64"))
    }

    @Test fun malformedOrEmptyErrorBodiesGiveAGenericLine() {
        assertEquals("The PC couldn't do it (error 500).", ConnectActions.refusal("<html>boom</html>", 500))
        assertEquals("The PC couldn't do it (error 502).", ConnectActions.refusal("", 502))
        assertEquals("The PC couldn't do it (error 400).", ConnectActions.refusal("""{"error":""}""", 400))
    }

    @Test fun hostileRefusalTextIsPlainAndBounded() {
        val text = ConnectActions.refusal("""{"error":"‮evil\u0000\u0007 ${"x".repeat(500)}"}""", 403)
        assertTrue(text.length <= 160); assertTrue(text.none { it.isISOControl() || it == '‮' })
    }

    @Test fun sendFileSuccessUsesTheInboxAndReportsPcName() {
        var got: ShareUpload.Target? = null
        val r = ConnectActions.sendFile(http(200, shares), "a.pdf") { got = it; "a (1).pdf" }
        assertEquals("s1", got!!.id)
        assertTrue(r.message, r.message.contains("Sent a (1).pdf") && r.message.contains("Inbox"))
    }

    @Test fun sendFileShowsPcRefusalNotPairedUnreachableAndMalformed() {
        var called = false
        val up: (ShareUpload.Target) -> String = { called = true; "x" }
        assertTrue(ConnectActions.sendFile(http(403, """{"error":"Allow uploads in My devices."}"""), "a", up).message.contains("Allow uploads"))
        assertTrue(ConnectActions.sendFile(unpaired, "a", up).message.contains("isn't paired"))
        assertTrue(ConnectActions.sendFile(unreachable, "a", up).message.contains("Can't reach"))
        assertTrue(ConnectActions.sendFile(http(200, "not json"), "a", up).message.contains("wasn't readable"))
        assertTrue(ConnectActions.sendFile(http(200, """{"shares":[{"id":"s","name":"R","write":false}]}"""), "a", up).message.contains("No writable"))
        assertFalse(called)
    }

    @Test fun sendFileUploadFailuresKeepThePcReasonAndHostileNames() {
        val refused = ConnectActions.sendFile(http(200, shares), "big.iso") { throw IllegalStateException("File too large (limit 2 GB).") }
        assertTrue(refused.message, refused.message.contains("big.iso") && refused.message.contains("too large"))
        val net = ConnectActions.sendFile(http(200, shares), "a") { throw IOException("reset") }
        assertTrue(net.message.contains("can't reach"))
        val hostile = ConnectActions.sendFile(http(200, shares), "‮fdp.exe\u0000") { "ok‮" }
        assertTrue(hostile.message.none { it == '‮' || it.isISOControl() })
    }

    @Test fun classifyPicksTheRoute() {
        assertEquals(Route.LAN, ConnectActions.classify("https://pc.tail1234.ts.net", true))
        assertEquals(Route.TAILSCALE, ConnectActions.classify("https://pc.tail1234.ts.net", false))
        assertEquals(Route.TAILSCALE, ConnectActions.classify("https://100.101.5.6:8443", false))
        assertEquals(Route.DIRECT, ConnectActions.classify("https://100.200.5.6:8443", false))
        assertEquals(Route.WIREGUARD, ConnectActions.classify("https://home.duckdns.org:51821", false))
        assertEquals(Route.DIRECT, ConnectActions.classify("garbage", false))
    }

    @Test fun networkStatusLines() {
        val ok = ConnectActions.describeNetwork(NetFacts(true, Route.LAN, true, true, "wifi", false, true))
        assertTrue(ok.message.contains("LAN")); assertTrue(ok.lines.any { it.contains("Wi-Fi") && !it.contains("VPN") })
        val ts = ConnectActions.describeNetwork(NetFacts(true, Route.TAILSCALE, true, false, "mobile", true, true))
        assertTrue(ts.message.contains("Tailscale")); assertTrue(ts.lines.any { it.contains("mobile data (a VPN is on)") })
        assertTrue(ts.lines.any { it.contains("known, not answering") })
        val wg = ConnectActions.describeNetwork(NetFacts(true, Route.WIREGUARD, false, false, "mobile", true, true))
        assertTrue(wg.message.contains("WireGuard"))
        val down = ConnectActions.describeNetwork(NetFacts(true, Route.TAILSCALE, false, false, "wifi", false, false, "Can't reach the PC right now."))
        assertTrue(down.message.startsWith("The PC is not reachable"))
        assertTrue(ConnectActions.describeNetwork(NetFacts(true, Route.DIRECT, false, false, "offline", false, false)).message.contains("offline"))
        assertTrue(ConnectActions.describeNetwork(NetFacts(false, Route.DIRECT, false, false, "wifi", false, true)).lines.any { it.contains("Not paired") })
    }

    @Test fun devicesShowNamesOnlyAndBound() {
        val body = """{"devices":[{"name":"Pixel","type":"phone","online":true,"grants":["files.write"],"identity":{"fingerprint":"AB:CD"}},
            {"name":"‮Laptop\u0000","type":"pc","online":false}],"capabilities":{}}"""
        val r = ConnectActions.describeDevices(body)
        assertEquals("2 paired devices.", r.message)
        assertEquals("Pixel (phone, online)", r.lines[0]); assertEquals("Laptop (pc, offline)", r.lines[1])
        val all = r.lines.joinToString(); assertFalse(all.contains("files.write") || all.contains("AB:CD"))
        val many = ConnectActions.describeDevices("""{"devices":[${(1..20).joinToString(",") { """{"name":"d$it"}""" }}]}""")
        assertEquals(9, many.lines.size); assertEquals("…and 12 more", many.lines.last())
        assertTrue(ConnectActions.describeDevices("""{"devices":[]}""").message.contains("No devices"))
        assertTrue(ConnectActions.describeDevices("nope").message.contains("wasn't readable"))
        assertTrue(ConnectActions.describeDevices("""{"devices":"x"}""").message.contains("wasn't readable"))
        assertTrue(ConnectActions.describeDevices("""{"devices":[{"name":"${"n".repeat(300)}"}]}""").lines[0].length < 80)
    }

    @Test fun allowedMixesPcGrantsAndPhoneStates() {
        val phone = ConnectActions.PhoneStates(overlay = true, mic = false, notifications = true, notificationAccess = false)
        val r = ConnectActions.describeAllowed(phone, Outcome.Ok("{}"), Outcome.Failed("This device isn't allowed to: browse shared files."))
        assertTrue(r.lines.contains("Talk to ${Branding.ASSISTANT}: allowed by the PC"))
        assertTrue(r.lines.any { it.startsWith("See shared files: This device isn't allowed") })
        assertTrue(r.lines.contains("Microphone: off")); assertTrue(r.lines.contains("Display over other apps: on"))
        assertTrue(r.lines.contains("Notification access: off"))
        val down = ConnectActions.describeAllowed(phone, Outcome.Failed("Can't reach the PC right now."), Outcome.Failed("Can't reach the PC right now."))
        assertTrue(down.message.contains("couldn't be checked"))
    }

    @Test fun notificationToggleDecisions() {
        assertTrue(ConnectActions.decideNotificationToggle(true, true, false) is ConnectActions.Toggle.TurnOff)
        assertTrue(ConnectActions.decideNotificationToggle(true, false, true) is ConnectActions.Toggle.TurnOn)
        val noAccess = ConnectActions.decideNotificationToggle(true, false, false) as ConnectActions.Toggle.Blocked
        assertTrue(noAccess.message.contains("Notification access") || noAccess.message.contains("notification access"))
        assertTrue((ConnectActions.decideNotificationToggle(false, false, true) as ConnectActions.Toggle.Blocked).message.contains("isn't paired"))
    }
}
