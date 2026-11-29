package com.jarvis.local

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.ByteArrayInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipInputStream

/** The files the phone sends to the PC to train the personal "Hey Jarvis" (scripts/train_wakeword.py reads them). */
class WakeTrainingTest {
    @get:Rule val temp = TemporaryFolder()

    @Test
    fun wavIs16kMono16BitWithTheSamples() {
        val pcm = shortArrayOf(0, 1, -1, Short.MAX_VALUE, Short.MIN_VALUE)
        val bytes = WakeTraining.wav(pcm)
        val header = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals("RIFF", String(bytes, 0, 4))
        assertEquals("WAVE", String(bytes, 8, 4))
        assertEquals(1, header.getShort(22).toInt())          // mono
        assertEquals(16000, header.getInt(24))                // sample rate
        assertEquals(16, header.getShort(34).toInt())         // bits per sample
        assertEquals(pcm.size * 2, header.getInt(40))         // data size
        assertEquals(44 + pcm.size * 2, bytes.size)
        val samples = ShortArray(pcm.size) { ByteBuffer.wrap(bytes, 44 + it * 2, 2).order(ByteOrder.LITTLE_ENDIAN).short }
        assertArrayEquals(pcm, samples)
    }

    @Test
    fun zipHasTheRecordingsByNameAndNothingElse() {
        val folder = temp.newFolder("wake-samples")
        folder.resolve("wake-01.wav").writeBytes(byteArrayOf(1))
        folder.resolve("other-26.wav").writeBytes(byteArrayOf(2, 2))
        folder.resolve("sub").mkdir()  // a folder is never zipped (the PC accepts flat names only)
        val names = mutableListOf<String>()
        ZipInputStream(ByteArrayInputStream(WakeTraining.zip(folder))).use { zip ->
            while (true) { names += (zip.nextEntry ?: break).name }
        }
        assertEquals(listOf("other-26.wav", "wake-01.wav"), names)
    }
}
