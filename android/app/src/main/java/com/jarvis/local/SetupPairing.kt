package com.jarvis.local

import android.content.Context

/**
 * Pairing from the setup screen with the 6-digit code shown in Iris Desktop. The same rules as the window's dialogs
 * (PairingFlow has them): the code goes only to the address configured now ([Jarvis.base], typed by the owner,
 * never taken from anything else), a key that arrives after the address changed is dropped, and nothing is paired
 * without the owner entering the code. Blocking: call it from a background thread.
 */
internal object SetupPairing {
    enum class Result { PAIRED, WRONG_CODE, ADDRESS_CHANGED, UNREACHABLE, REFUSED, CONFIRM_CERT, CERT_REFUSED }

    /** [fingerprint] and [checkCode] are set for CONFIRM_CERT: the owner compares the code with the PC, then pairs again with it. */
    class Outcome(val result: Result, val fingerprint: String = "", val checkCode: String = "")

    fun looksLikeCode(text: String) = PairingFlow.looksLikeCode(text)

    /** [pin]: the fingerprint the owner just confirmed (see PairingFlow). */
    fun redeemCode(context: Context, pc: String, code: String, pin: String? = null): Outcome {
        if (!looksLikeCode(code)) return Outcome(Result.WRONG_CODE)
        if (pc.isEmpty() || pc != Jarvis.base) return Outcome(Result.ADDRESS_CHANGED)
        val answer = PairingFlow.redeem(context, pc, PairingFlow.CODE, code, pin)
        return when (answer.status) {
            PairingFlow.Status.PAIRED -> Outcome(Result.PAIRED)
            PairingFlow.Status.WRONG_CODE -> Outcome(Result.WRONG_CODE)
            PairingFlow.Status.ADDRESS_CHANGED -> Outcome(Result.ADDRESS_CHANGED)
            PairingFlow.Status.UNREACHABLE -> Outcome(Result.UNREACHABLE)
            PairingFlow.Status.CONFIRM_CERT -> Outcome(Result.CONFIRM_CERT, answer.fingerprint, answer.checkCode)
            PairingFlow.Status.PIN_MISMATCH, PairingFlow.Status.BAD_CERTIFICATE -> Outcome(Result.CERT_REFUSED)
            PairingFlow.Status.EXPIRED, PairingFlow.Status.REFUSED -> Outcome(Result.REFUSED)
        }
    }

    /** Whether the paired PC answers right now: a signed status call, for the "Your connection" step. */
    fun pcAnswers(context: Context): Boolean {
        val key = Jarvis.deviceKey(context) ?: return false
        return try {
            Jarvis.call("/api/v1/status", deviceKey = key, timeoutMs = 8_000).status == 200
        } catch (_: Exception) {
            false
        }
    }
}
