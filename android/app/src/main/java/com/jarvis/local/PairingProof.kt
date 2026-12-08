package com.jarvis.local

import java.security.MessageDigest
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * The proof the phone sends instead of the 6-digit code (or the QR secret) when it pairs at an address whose certificate it
 * cannot check against the system store: the home-network listener's own, self-signed one. Byte for byte what
 * jarvis_core/connect_pairing.py computes (tests share vectors).
 *
 * proof = HMAC-SHA256(key = SHA-256(code or secret), message = label, kind, certificate fingerprint, nonce, SHA-256 of the
 * phone's public key), joined with newlines. The fingerprint is the one this phone SAW in the TLS handshake and has
 * already pinned for the connection, so a relay presenting another certificate produces a proof the PC rejects.
 *
 * What it is not: a PAKE. A 6-digit code can be guessed offline from the proof by someone who can both see it and keep the
 * phone from reaching the PC. That is why the certificate must first be anchored out of band (the QR code's fingerprint, or
 * the owner comparing the check code); see docs/security/PAIRING_ANY_ADDRESS.md.
 */
object PairingProof {
    const val LABEL = "iris-pair-v2"

    fun message(kind: String, fingerprint: String, nonce: String, publicKeyDer: ByteArray): ByteArray =
        listOf(LABEL, kind, fingerprint.uppercase(), nonce, sha256Hex(publicKeyDer)).joinToString("\n").toByteArray(Charsets.UTF_8)

    fun proof(kind: String, credential: String, fingerprint: String, nonce: String, publicKeyDer: ByteArray): String {
        val key = MessageDigest.getInstance("SHA-256").digest(credential.toByteArray(Charsets.UTF_8))
        val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key, "HmacSHA256")) }
        return mac.doFinal(message(kind, fingerprint, nonce, publicKeyDer)).toHex()
    }

    /** The first 20 hex digits of the certificate fingerprint in groups of four (the PC shows the same): compare them. */
    fun checkCode(fingerprint: String): String =
        fingerprint.uppercase().filter { it in "0123456789ABCDEF" }.take(20).chunked(4).joinToString("-")

    private fun sha256Hex(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).toHex()

    private fun ByteArray.toHex() = joinToString("") { "%02x".format(it) }
}
