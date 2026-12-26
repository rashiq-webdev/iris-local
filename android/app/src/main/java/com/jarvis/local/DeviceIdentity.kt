package com.jarvis.local

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.SecureRandom
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.Base64

/**
 * This phone's identity for Jarvis Connect (C2): an EC P-256 key pair made in the Android Keystore. The private key
 * never leaves the Keystore; the PC pins the public key at pairing. Requests on the home network are signed with it
 * (jarvis_core/connect_identity.py on the PC checks the same MESSAGE), so a copied device key alone isn't enough.
 */
object DeviceIdentity {
    private const val ALIAS = "jarvis-connect-identity"
    private val random = SecureRandom()

    /** What gets signed: exactly connect_identity.message_v2 on the PC. It covers the body too. */
    fun messageV2(method: String, path: String, stamp: Long, nonce: String, bodyHash: String): ByteArray =
        "jarvis-connect-v2\n$stamp\n$nonce\n${method.uppercase()}\n$path\n$bodyHash".toByteArray(Charsets.UTF_8)

    fun bodyHash(body: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(body).joinToString("") { "%02x".format(it) }

    /**
     * The headers that sign one request. X-Jarvis-Sig2 covers the body: "<unix seconds>.<nonce>.<body SHA-256>.<signature>".
     * X-Jarvis-Sig is the older form for a PC that was not updated yet; an updated PC ignores it when X-Jarvis-Sig2 is there.
     * Both use the same nonce, so the pair works once. The older one goes away in the next release.
     */
    fun headers(method: String, path: String, body: ByteArray, stamp: Long, nonce: String, signer: (ByteArray) -> ByteArray): Map<String, String> {
        val hash = bodyHash(body)
        val signature = Base64.getEncoder().encodeToString(signer(messageV2(method, path, stamp, nonce, hash)))
        return linkedMapOf(
            "X-Jarvis-Sig" to header(method, path, stamp, nonce, signer),
            "X-Jarvis-Sig2" to "$stamp.$nonce.$hash.$signature",
        )
    }

    /** The older message, without the body: connect_identity.message on the PC. */
    fun message(method: String, path: String, stamp: Long, nonce: String): ByteArray =
        "jarvis-connect-v1\n$stamp\n$nonce\n${method.uppercase()}\n$path".toByteArray(Charsets.UTF_8)

    /** The X-Jarvis-Sig header: "<unix seconds>.<nonce>.<base64 DER signature>". */
    fun header(method: String, path: String, stamp: Long, nonce: String, signer: (ByteArray) -> ByteArray): String =
        "$stamp.$nonce.${Base64.getEncoder().encodeToString(signer(message(method, path, stamp, nonce)))}"

    fun newNonce(): String {
        val bytes = ByteArray(18)
        random.nextBytes(bytes)
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
    }

    /** The short fingerprint the PC shows for this key (connect_identity.fingerprint): compare them when pairing. */
    fun fingerprint(publicKeyDer: ByteArray): String {
        val hex = MessageDigest.getInstance("SHA-256").digest(publicKeyDer)
            .joinToString("") { "%02X".format(it) }.substring(0, 20)
        return hex.chunked(4).joinToString("-")
    }

    @Synchronized
    private fun keyPair(): KeyPair {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = store.getEntry(ALIAS, null) as? KeyStore.PrivateKeyEntry
        if (existing != null) return KeyPair(existing.certificate.publicKey, existing.privateKey)
        val generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
        generator.initialize(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .build()
        )
        return generator.generateKeyPair()
    }

    /** The public key as base64 SubjectPublicKeyInfo DER (what the PC pins). */
    fun publicKey(): String = Base64.getEncoder().encodeToString(keyPair().public.encoded)

    fun myFingerprint(): String = fingerprint(keyPair().public.encoded)

    private fun sign(data: ByteArray, key: PrivateKey): ByteArray =
        Signature.getInstance("SHA256withECDSA").run { initSign(key); update(data); sign() }

    /** A DER ECDSA SHA-256 signature by this phone's Keystore key over [data] (lock screen control signs its own message). */
    fun signBytes(data: ByteArray): ByteArray = sign(data, keyPair().private)

    /** Fresh signature headers for this request. [body] is exactly what is sent (nothing for a GET or a WebSocket). */
    fun signRequest(method: String, path: String, body: ByteArray = ByteArray(0)): Map<String, String> {
        val private = keyPair().private
        return headers(method, path, body, System.currentTimeMillis() / 1000, newNonce()) { sign(it, private) }
    }
}
