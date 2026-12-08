package com.jarvis.local

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * The "Hey Iris" test model: its checksum, and the proof that the normal wake path does not use it. Gradle runs unit tests
 * with the module folder (android/app) as the working directory.
 *
 * The model file is not in git. It is found through the JARVIS_WAKE_TEST_MODEL environment variable or, like the build,
 * through -PwakeTestModel (the build passes it on as that variable); without it the checksum test is skipped and
 * says so. The checks that need no file still run.
 */
class HeyIrisModelTest {
    private fun module(path: String): File = File(path).takeIf { it.exists() } ?: File("app/$path")
    private fun text(path: String): String = module(path).readText()
    private fun modelFile(): File? = System.getenv("JARVIS_WAKE_TEST_MODEL")?.takeIf { it.isNotBlank() }?.let { File(it) }

    @Test
    fun theModelFileMatchesTheRecordedChecksumWhenItIsGiven() {
        val file = modelFile()
        assumeTrue("JARVIS_WAKE_TEST_MODEL not set: checksum of the model file not checked", file != null)
        val bytes = file!!.readBytes()
        assertEquals(HeyIrisModel.SIZE_BYTES, bytes.size)
        assertEquals(HeyIrisModel.SHA256, HeyIrisModel.sha256Hex(bytes))
        assertTrue(HeyIrisModel.matches(bytes))
    }

    @Test
    fun anyOtherBytesAreRefused() {
        assertFalse(HeyIrisModel.matches(ByteArray(0)))
        assertFalse(HeyIrisModel.matches(ByteArray(HeyIrisModel.SIZE_BYTES)))
        assertEquals("E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855", HeyIrisModel.sha256Hex(ByteArray(0)))
    }

    @Test
    fun theChecksumIsTheOneInTheStatusDocument() {
        val doc = File("../../docs/branding/HEY_IRIS_STATUS.md").takeIf { it.exists() } ?: File("../docs/branding/HEY_IRIS_STATUS.md")
        assumeTrue("status document not found from ${File(".").absolutePath}", doc.exists())
        assertTrue(doc.readText().contains(HeyIrisModel.SHA256))
        assertTrue(doc.readText().contains("not cleared to ship"))
    }

    @Test
    fun theSettingIsOffByDefault() {
        assertEquals("wake_hey_iris", HeyIrisModel.SETTING_KEY)
        assertFalse(HeyIrisModel.SETTING_DEFAULT)
    }

    @Test
    fun theLiveWakePathLoadsOnlyHeyJarvisModelsWhateverTheSetting() {
        for (flag in listOf(false, true)) {
            assertEquals(listOf("wakeword/livekit_hey_jarvis.onnx"), HeyIrisModel.liveModelAssets(flag))
        }
        assertEquals("wakeword/livekit_hey_jarvis.onnx", LiveKitWake.DEFAULT_ASSET)
        assertNotEquals(LiveKitWake.DEFAULT_ASSET, HeyIrisModel.ASSET)
    }

    @Test
    fun noLiveWakeCodeMentionsHeyIris() {
        for (file in listOf("JarvisService.kt", "WakeDetector.kt", "WakeDecision.kt", "ListenPolicy.kt", "PersonalWake.kt", "WakeTraining.kt")) {
            val source = text("src/main/java/com/jarvis/local/$file")
            for (word in listOf("HeyIris", "hey_iris", "WakeTest", "wake_hey_iris")) {
                assertFalse("$file must not refer to $word: the test mode is not part of the live wake path", source.contains(word))
            }
        }
        // WakeDetector builds LiveKitWake with its default (Hey Jarvis) model: no model argument is passed.
        assertTrue(text("src/main/java/com/jarvis/local/WakeDetector.kt").contains("LiveKitWake(context, env)"))
    }

    @Test
    fun theTestScreenIsReachableOnlyWhenTheModelIsBundled() {
        val settings = text("src/main/java/com/jarvis/local/SettingsScreen.kt")
        assertTrue(settings.contains("HeyIrisModel.present("))
        assertTrue(text("src/main/AndroidManifest.xml").contains(".WakeTestActivity"))
        // the model is never in the main assets: only the opt-in build property adds it
        assertFalse(module("src/main/assets/wakeword/hey_iris.onnx").exists())
        val gradle = text("build.gradle.kts")
        assertTrue(gradle.contains("wakeTestModel"))
        assertTrue(gradle.contains(HeyIrisModel.SHA256))
    }

    @Test
    fun theScreenSaysTestOnlyAndTheLicenceNoticeIsPresent() {
        assertTrue(text("src/main/java/com/jarvis/local/WakeTestScreen.kt").contains("Test only, not active"))
        val notice = text("src/wakeTest/assets/wakeword/HEY_IRIS_NOTICE")
        for (word in listOf("livekit-wakeword", "Apache", "Kokoro-82M", "LibriSpeech", "FLEURS", "MUSAN", "CC BY 4.0")) {
            assertTrue("notice lacks $word", notice.contains(word))
        }
    }
}
