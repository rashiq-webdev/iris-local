package com.jarvis.local

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class ChatPicturesTest {
    private fun photo(byte: Int = 1) = ChatAttachment(false, byteArrayOf(9), listOf(ChatStill(byteArrayOf(byte.toByte()), null)))
    private fun video() = ChatAttachment(true, byteArrayOf(9), List(8) { ChatStill(byteArrayOf(it.toByte()), it.toDouble()) })

    @Test
    fun namesWhatIsAttachedAndAsksWhenNothingWasWritten() {
        assertEquals("", ChatPictures.label(emptyList()))
        assertEquals("a photo", ChatPictures.label(listOf(photo())))
        assertEquals("2 photos and a video", ChatPictures.label(listOf(photo(), video(), photo())))
        assertEquals("How much is it?", ChatPictures.question(" How much is it? ", listOf(photo())))
        assertEquals("What is in this photo?", ChatPictures.question(" ", listOf(photo())))
        assertEquals("What happens in this video?", ChatPictures.question("", listOf(video())))
        assertEquals("", ChatPictures.question("", emptyList()))  // nothing at all is still nothing to send
    }

    @Test
    fun takesFourAtMostAndOneVideoAndSaysWhatWasLeftOut() {
        val (four, tooMany) = ChatPictures.add(listOf(photo()), List(4) { photo() })
        assertEquals(4, four.size)
        assertEquals(ChatPictures.TOO_MANY, tooMany)
        val (one, second) = ChatPictures.add(listOf(video()), listOf(video(), photo()))
        assertEquals(listOf(true, false), one.map { it.video })
        assertTrue(second!!.startsWith("One video at a time"))
        assertNull(ChatPictures.add(emptyList(), listOf(photo())).second)
    }

    @Test
    fun neverSendsMoreThanThePcTakes() {
        assertEquals(8, ChatPictures.chosen(listOf(video())).size)
        val mixed = ChatPictures.chosen(listOf(photo(), photo(), photo(), video()))
        assertEquals(8, mixed.size)
        assertEquals(listOf(0.0, 2.0, 4.0, 5.0, 7.0), mixed.mapNotNull { it.at })  // spread over the whole video, in order
        assertEquals(listOf(500_000L, 1_500_000L), ChatPictures.times(2_000, 2))
    }

    @Test
    fun bodyIsWhatThePcReads() {
        val body = JSONObject(ChatPictures.body("What is it?", "abc", listOf(photo(65), video())).toString())
        assertEquals("What is it?", body.getString("text"))
        assertEquals("abc", body.getString("chat_id"))
        val pictures = body.getJSONArray("pictures")
        assertEquals(8, pictures.length())
        assertEquals("QQ==", pictures.getJSONObject(0).getString("data"))
        assertTrue(pictures.getJSONObject(0).isNull("at"))
        assertEquals(0.0, pictures.getJSONObject(1).getDouble("at"), 0.0)
    }

    @Test
    fun retrySendsTheSamePicturesAndOlderMessagesLetThemGo() {
        val sent = photo()
        val failed = AiState().addUserMessage("What is it?", listOf(sent)).applyError()
        assertSame(sent, failed.retryAttached.single())
        val answered = failed.retry().applyReply(JSONObject().put("reply", "A receipt."))
        assertTrue(answered.retryAttached.isEmpty())
        val next = answered.addUserMessage("And now?")
        val old = next.messages.first() as AiMessage.User
        assertEquals("a photo", old.label)
        assertEquals(1, old.attached.single().thumb.size)
        assertTrue(old.attached.single().stills.isEmpty())
        assertTrue(next.applyError().retryAttached.isEmpty())
    }
}
