package com.jarvis.local

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * The "Hey Iris" model as a build-time input (owner's decision 2026-12-08: Hey Iris only). Gradle runs unit tests with
 * the module folder (android/app) as the working directory.
 *
 * The model file is not in git. When the build is given -PirisWakeModel, Gradle passes it on as the IRIS_WAKE_MODEL
 * environment variable and the size test runs on it; without it that test is skipped and says so. Everything else here
 * needs no file.
 */
class HeyIrisModelTest {
    private fun module(path: String): File = File(path).takeIf { it.exists() } ?: File("app/$path")
    private fun text(path: String): String = module(path).readText()
    private fun modelFile(): File? = System.getenv("IRIS_WAKE_MODEL")?.takeIf { it.isNotBlank() }?.let { File(it) }

    @Test
    fun theModelFileHasTheExpectedSizeWhenItIsGiven() {
        val file = modelFile()
        assumeTrue("IRIS_WAKE_MODEL not set: the model file was not checked", file != null)
        val bytes = file!!.readBytes()
        assertEquals(HeyIrisModel.SIZE_BYTES, bytes.size)
        assertEquals(64, HeyIrisModel.sha256Hex(bytes).length)
    }

    @Test
    fun sha256IsHexUppercaseAndKnownForEmptyInput() {
        assertEquals("E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855", HeyIrisModel.sha256Hex(ByteArray(0)))
    }

    @Test
    fun thresholdAndCooldownAreWhatThePhoneTestMeasured() {
        assertEquals(0.5f, HeyIrisModel.THRESHOLD, 0f)
        assertEquals(2_000L, HeyIrisModel.COOLDOWN_MS)
        assertEquals(7_406_175, HeyIrisModel.SIZE_BYTES)
        // the live decision uses the same number, not its own copy
        assertEquals(HeyIrisModel.THRESHOLD, WakeDecision.CONFIRM_ALONE, 0f)
    }

    @Test
    fun theWakePhraseIsHeyIrisAndTheMissingModelTextIsPlain() {
        assertEquals("Hey Iris", Branding.WAKE_PHRASE)
        assertEquals("Hey Iris voice wake needs the Iris wake model; tap Talk instead.", HeyIrisModel.NEEDS_MODEL)
    }

    @Test
    fun aBuildWithoutTheModelHasNoRecordedChecksum() {
        // Unit tests are compiled without -PirisWakeModel unless the build passes it; both are valid, so check the pairing.
        if (modelFile() == null) assertNull(HeyIrisModel.buildSha())
        else assertEquals(64, HeyIrisModel.buildSha()!!.length)
    }

    @Test
    fun onlyAOneByOneThousandTwoHundredEightyChunkInputIsAWakeModel() {
        assertTrue(LiveKitWake.validChunkShape(longArrayOf(1, 1280)))
        assertTrue(LiveKitWake.validChunkShape(longArrayOf(-1, 1280)))
        assertFalse(LiveKitWake.validChunkShape(longArrayOf(1, 640)))
        assertFalse(LiveKitWake.validChunkShape(longArrayOf(1280)))
        assertFalse(LiveKitWake.validChunkShape(longArrayOf(2, 1280)))
        assertFalse(LiveKitWake.validChunkShape(null))
    }

    @Test
    fun noHeyJarvisWakeModelOrSettingIsLeftInTheApp() {
        assertFalse(module("src/main/assets/wakeword/livekit_hey_jarvis.onnx").exists())
        assertFalse(module("src/main/java/com/jarvis/local/PersonalWake.kt").exists())
        assertFalse(module("src/main/java/com/jarvis/local/WakeTraining.kt").exists())
        for (file in listOf("JarvisService.kt", "WakeDetector.kt", "WakeDecision.kt", "LiveKitWake.kt", "HeyIrisModel.kt", "Notifier.kt")) {
            val source = text("src/main/java/com/jarvis/local/$file")
            for (word in listOf("hey_jarvis", "livekit_hey_jarvis", "wake_hey_iris", "PersonalWake", "WakeTraining", "SETTING_KEY")) {
                assertFalse("$file still refers to $word", source.contains(word))
            }
        }
        assertFalse(text("src/main/res/values/branding.xml").contains("Hey Jarvis"))
    }

    @Test
    fun theLiveWakePathLoadsTheBundledHeyIrisModel() {
        assertEquals("wakeword/hey_iris.onnx", HeyIrisModel.ASSET)
        val detector = text("src/main/java/com/jarvis/local/WakeDetector.kt")
        assertTrue(detector.contains("LiveKitWake(context, env) { HeyIrisModel.load(context) }"))
        val service = text("src/main/java/com/jarvis/local/JarvisService.kt")
        assertTrue(service.contains("HeyIrisModel.present(this)"))
        assertTrue(service.contains("HeyIrisModel.COOLDOWN_MS"))
    }

    @Test
    fun theModelIsABuildInputNotInGitAndNotPinnedToOneHash() {
        // never in the committed assets: only -PirisWakeModel adds it, from outside the repository
        assertFalse(module("src/main/assets/wakeword/hey_iris.onnx").exists())
        val gradle = text("build.gradle.kts")
        assertTrue(gradle.contains("irisWakeModel"))
        assertTrue(gradle.contains("IRIS_WAKE_MODEL_SHA256"))
        assertTrue(gradle.contains("7_406_175"))
        assertFalse("a model swap must not need a code edit: no pinned SHA-256", Regex("[0-9A-F]{64}").containsMatchIn(gradle))
        val ignore = File("../../.gitignore").takeIf { it.exists() } ?: File("../.gitignore")
        assumeTrue(".gitignore not found", ignore.exists())
        assertTrue(ignore.readText().contains("*.onnx"))
    }

    @Test
    fun theCheckScreenIsReachableOnlyWhenTheModelIsBundledAndMakesNoSupportClaim() {
        val settings = text("src/main/java/com/jarvis/local/SettingsScreen.kt")
        assertTrue(settings.contains("HeyIrisModel.present("))
        assertTrue(text("src/main/AndroidManifest.xml").contains(".WakeTestActivity"))
        val screen = text("src/main/java/com/jarvis/local/WakeTestScreen.kt")
        assertTrue(screen.contains("Wake word check"))
        assertFalse(screen.contains("Test only, not active"))
        assertFalse(screen.contains("supported"))
        val notice = text("src/irisWake/assets/wakeword/HEY_IRIS_NOTICE")
        for (word in listOf("livekit-wakeword", "Apache", "Kokoro-82M", "LibriSpeech", "FLEURS", "MUSAN", "CC BY 4.0")) {
            assertTrue("notice lacks $word", notice.contains(word))
        }
    }
}
