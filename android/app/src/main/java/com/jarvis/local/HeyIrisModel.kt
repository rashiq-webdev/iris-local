package com.jarvis.local

import android.content.Context
import java.security.MessageDigest

/**
 * The experimental "Hey Iris" model (docs/branding/HEY_IRIS_STATUS.md: NOT cleared to ship), used ONLY by the wake word
 * test screen. It is a livekit-wakeword model with the same inputs and outputs as livekit_hey_jarvis.onnx, so
 * LiveKitWake runs it with the onnxruntime-android already in the app (no new dependency).
 *
 * The file is bundled only when the build is made with -PwakeTestModel=<path to hey_iris.onnx> (see build.gradle.kts, which
 * checks the same SHA-256 at build time). A normal build has no such asset, hides the test screen, and never loads it.
 * Nothing in the live wake path (JarvisService, WakeDetector, WakeDecision) refers to this object.
 */
object HeyIrisModel {
    const val ASSET = "wakeword/hey_iris.onnx"
    const val NOTICE_ASSET = "wakeword/HEY_IRIS_NOTICE"
    const val SHA256 = "2592FCB2C16136B26E9ABCB64F8DB92A6A4B854AA2C334B94DA64FDAD34CC9B0"
    const val SIZE_BYTES = 7_406_175
    const val THRESHOLD = 0.5f
    const val COOLDOWN_MS = 2_000L

    /** The setting that would gate "Hey Iris" for normal use. Off by default; nothing reads it in this build. */
    const val SETTING_KEY = "wake_hey_iris"
    const val SETTING_DEFAULT = false

    fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02X".format(it) }

    /** True when these exact bytes are the model of docs/branding/HEY_IRIS_STATUS.md. */
    fun matches(bytes: ByteArray): Boolean = bytes.size == SIZE_BYTES && sha256Hex(bytes).equals(SHA256, ignoreCase = true)

    /** The model asset is in this build (a test build only). */
    fun present(context: Context): Boolean =
        try { context.assets.open(ASSET).close(); true } catch (_: java.io.IOException) { false }

    /** The model's bytes, hashed before use: the bytes returned are the ones handed to onnxruntime. */
    fun loadVerified(context: Context): ByteArray {
        val bytes = context.assets.open(ASSET).use { it.readBytes() }
        check(matches(bytes)) { "hey_iris.onnx does not match the SHA-256 in HEY_IRIS_STATUS.md; refusing to run it" }
        return bytes
    }

    /** The model files the live wake path loads, whatever the setting says: "Hey Iris" is not among them (test only). */
    @Suppress("UNUSED_PARAMETER")
    fun liveModelAssets(wakeHeyIris: Boolean): List<String> = listOf(LiveKitWake.DEFAULT_ASSET)

    fun licenceText(context: Context): String = try {
        context.assets.open(NOTICE_ASSET).use { String(it.readBytes(), Charsets.UTF_8) }
    } catch (_: java.io.IOException) { "" }
}
