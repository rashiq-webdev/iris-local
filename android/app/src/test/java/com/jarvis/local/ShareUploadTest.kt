package com.jarvis.local

import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareUploadTest {
    @Test fun theInboxWinsElseTheFirstWritableFolder() {
        val shares = JSONArray("""[
            {"id": "a", "name": "Pictures", "write": false, "inbox": false},
            {"id": "b", "name": "Downloads", "write": true, "inbox": false},
            {"id": "c", "name": "Phone", "write": true, "inbox": true}]""")
        assertEquals("c", ShareUpload.chooseInbox(shares)?.id)
        val noInbox = JSONArray("""[{"id": "a", "write": false}, {"id": "b", "name": "Downloads", "write": true}]""")
        assertEquals("b", ShareUpload.chooseInbox(noInbox)?.id)
        assertNull(ShareUpload.chooseInbox(JSONArray("""[{"id": "a", "write": false}]""")))
        assertNull(ShareUpload.chooseInbox(JSONArray("""[{"id": "a", "write": true, "available": false}]""")))
    }

    @Test fun namesThePcAccepts() {
        assertEquals("photo.jpg", ShareUpload.safeName("/storage/emulated/0/DCIM/photo.jpg"))
        assertEquals("a_b_c.txt", ShareUpload.safeName("a:b*c.txt"))
        assertEquals("report", ShareUpload.safeName("report. "))
        assertEquals("shared-file", ShareUpload.safeName(""))
        assertEquals(200, ShareUpload.safeName("x".repeat(300)).length)
    }

    @Test
    fun theResultTitleNeverSaysSentWhenAFileDidNotArrive() {
        assertEquals("Sent to your PC", ShareUpload.doneTitle(1, 0))
        assertEquals("3 files sent to your PC", ShareUpload.doneTitle(3, 0))
        assertEquals("Not sent", ShareUpload.doneTitle(0, 2))
        assertEquals("2 sent, 1 not sent", ShareUpload.doneTitle(2, 1))
    }

    @Test
    fun aPcThatDidNotAnswerIsNotBlamedOnAMissingFolder() {
        val off = ShareUpload.noInboxText(java.net.ConnectException("refused"))
        assertTrue(off.contains("Couldn't reach your PC"))
        assertFalse(off.contains("folder"))
        val none = ShareUpload.noInboxText(null)
        assertTrue(none.contains("Devices, then Files") && none.contains("My devices"))
        assertTrue(ShareUpload.noInboxText(org.json.JSONException("bad")).startsWith("Couldn't check your PC's shared folders"))
        assertTrue(ShareUpload.failureText(java.net.SocketTimeoutException("timeout")).contains("connection to your PC was lost"))
        assertTrue(ShareUpload.failureText(java.io.IOException("x", java.net.UnknownHostException("pc"))).contains("connection to your PC was lost"))
        assertEquals("The file is too big.", ShareUpload.failureText(IllegalStateException("The file is too big.")))
        assertEquals("this phone couldn't read the file.", ShareUpload.failureText(java.io.FileNotFoundException("content://x")))
    }

    @Test
    fun aCertificateRefusalKeepsItsWarningAndIsNeverCalledALostConnection() {
        val pin = Jarvis.PinMismatch("my-pc.example.ts.net")
        val tls = javax.net.ssl.SSLHandshakeException("handshake failed")
        val wrapped = java.io.IOException("send failed", java.security.cert.CertificateException("not the paired PC"))
        assertEquals(pin.message, ShareUpload.failureText(pin))
        assertEquals(pin.message, ShareUpload.noInboxText(pin))
        for (error in listOf<Exception>(pin, tls, wrapped)) {
            for (text in listOf(ShareUpload.failureText(error), ShareUpload.noInboxText(error))) {
                assertFalse(text, text.contains("connection to your PC was lost") || text.contains("Couldn't reach your PC"))
                assertFalse(text, text.contains("share it again") || text.contains("share the file again"))
            }
        }
        assertTrue(ShareUpload.failureText(pin).contains("leave this network"))
    }
}
