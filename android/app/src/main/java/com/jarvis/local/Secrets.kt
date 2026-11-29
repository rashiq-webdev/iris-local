package com.jarvis.local

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * The phone brain's Claude API key, which the user types into the app: encrypted with a key that never leaves the
 * phone's Android Keystore (AES-GCM), stored in the app's private files (both of the app's processes read it).
 * Never logged, never sent anywhere but to Claude's API.
 */
object Secrets {
    private const val ALIAS = "jarvis-brain-key"
    private fun file(context: Context) = File(context.filesDir, "brain-key.bin")

    private fun keystoreKey(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build())
        return generator.generateKey()
    }

    fun saveApiKey(context: Context, key: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, keystoreKey()) }
        val sealed = cipher.doFinal(key.trim().toByteArray())
        file(context).writeBytes(byteArrayOf(cipher.iv.size.toByte()) + cipher.iv + sealed)
    }

    fun apiKey(context: Context): String? {
        val data = try { file(context).readBytes() } catch (_: Exception) { return null }
        if (data.isEmpty()) return null
        return try {
            val ivSize = data[0].toInt()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, keystoreKey(), GCMParameterSpec(128, data.copyOfRange(1, 1 + ivSize)))
            String(cipher.doFinal(data.copyOfRange(1 + ivSize, data.size)))
        } catch (_: Exception) { null }
    }

    fun hasApiKey(context: Context) = file(context).exists()

    fun forgetApiKey(context: Context) { file(context).delete() }

    // Other keys, by name (same protection): GOOGLE = the Gemini key copied from the PC (the user's choice, 2026-11-26).
    const val GOOGLE = "google"
    private fun named(context: Context, name: String) = File(context.filesDir, "key-$name.bin")

    fun save(context: Context, name: String, value: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, keystoreKey()) }
        val sealed = cipher.doFinal(value.trim().toByteArray())
        named(context, name).writeBytes(byteArrayOf(cipher.iv.size.toByte()) + cipher.iv + sealed)
    }

    fun get(context: Context, name: String): String? {
        val data = try { named(context, name).readBytes() } catch (_: Exception) { return null }
        if (data.isEmpty()) return null
        return try {
            val ivSize = data[0].toInt()
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, keystoreKey(), GCMParameterSpec(128, data.copyOfRange(1, 1 + ivSize)))
            String(cipher.doFinal(data.copyOfRange(1 + ivSize, data.size)))
        } catch (_: Exception) { null }
    }

    fun has(context: Context, name: String) = named(context, name).exists()

    fun forget(context: Context, name: String) { named(context, name).delete() }
}
