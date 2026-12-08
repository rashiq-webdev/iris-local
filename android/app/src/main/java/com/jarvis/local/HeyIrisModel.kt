package com.jarvis.local

import android.content.Context
import java.io.IOException
import java.security.MessageDigest

/**
 * The "Hey Iris" wake word model (docs/branding/HEY_IRIS_STATUS.md), the one the live wake path loads since the owner's
 * decision of 2026-12-08 ("Hey Iris only, remove Jarvis now"). It is a livekit-wakeword model, run by LiveKitWake with the
 * onnxruntime-android already in the app.
 *
 * The weights are derived from the owner's voice, so the file is NOT in git or in any public build: it is a build-time
 * input, `-PirisWakeModel=<path>` (build.gradle.kts checks its size and records its SHA-256 in
 * BuildConfig.IRIS_WAKE_MODEL_SHA256). Swapping the model is replacing that one file and rebuilding. A build without
 * the property has no wake word at all: [present] is false, the service says [NEEDS_MODEL], and Talk still works.
 */
object HeyIrisModel {
    const val ASSET = "wakeword/hey_iris.onnx"
    const val NOTICE_ASSET = "wakeword/HEY_IRIS_NOTICE"
    /** The size every model of this family has; build.gradle.kts refuses any other file. */
    const val SIZE_BYTES = 7_406_175
    /** Measured on the owner's phone (HEY_IRIS_STATUS.md): trigger at this score, then wait COOLDOWN_MS. */
    const val THRESHOLD = 0.5f
    const val COOLDOWN_MS = 2_000L

    /** What Settings and the status notification say when this build has no wake model. */
    const val NEEDS_MODEL = "Hey Iris voice wake needs the Iris wake model; tap Talk instead."

    fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02X".format(it) }

    /** SHA-256 recorded at build time, or null for a build without a model. */
    fun buildSha(): String? = BuildConfig.IRIS_WAKE_MODEL_SHA256.ifEmpty { null }

    /** The model asset is in this build. */
    fun present(context: Context): Boolean =
        try { context.assets.open(ASSET).close(); true } catch (_: IOException) { false }

    /** The model's bytes (the ones handed to onnxruntime); throws IOException when this build has none. */
    fun load(context: Context): ByteArray = context.assets.open(ASSET).use { it.readBytes() }

    fun licenceText(context: Context): String = try {
        context.assets.open(NOTICE_ASSET).use { String(it.readBytes(), Charsets.UTF_8) }
    } catch (_: IOException) { "" }
}
