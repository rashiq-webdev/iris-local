package com.jarvis.local

import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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
}
