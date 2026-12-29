package com.jarvis.local

import android.content.Context
import android.os.Build
import org.json.JSONObject

/**
 * Pairing with the 6-digit code or the QR secret, at any address the PC lists. One implementation for the window's dialogs,
 * the QR link and the setup screens (they used to repeat the same steps). Blocking: call it from a background thread.
 *
 * How the phone trusts the certificate where it pairs (docs/security/PAIRING_ANY_ADDRESS.md):
 *  1. An address that already has a pin (scanned from the owner's own screen, or paired before): the pin, and only the pin.
 *  2. Any other address: the normal certificate check, exactly as before. The code is sent as before.
 *  3. If that check fails (a self-signed certificate such as the home-network listener's): the phone LOOKS at the certificate
 *     without trusting it (CertCapture: nothing is sent), shows the owner a check code to compare with the PC's screen, and
 *     only after "they match" pairs over a second connection pinned to exactly that certificate, with a PROOF, never the
 *     bare code. Names that always have a real certificate (Tailscale, DuckDNS) never get this way: an untrusted certificate
 *     there is refused outright.
 */
internal object PairingFlow {
    enum class Status {
        PAIRED, WRONG_CODE, ADDRESS_CHANGED, UNREACHABLE, REFUSED,
        /** The certificate is not from an authority: the owner must compare [Result.checkCode] with the PC, then call again with [Result.fingerprint]. */
        CONFIRM_CERT,
        /** An address pinned earlier now shows another certificate: refused, never trusted. */
        PIN_MISMATCH,
        /** A name that always has a real certificate shows an untrusted one: refused. */
        BAD_CERTIFICATE,
        EXPIRED,
        /** This phone's Tailscale uses another account than the PC lets in. */
        WRONG_ACCOUNT,
    }

    class Result(
        val status: Status,
        val message: String = "",
        val fingerprint: String = "",
        val checkCode: String = "",
        /** Set for UNREACHABLE: what is probably wrong. */
        val trouble: PairTrouble? = null,
    )

    /** Kinds the PC knows: the typed code, or the secret from a QR code. */
    const val CODE = "code"
    const val SECRET = "secret"

    fun looksLikeCode(text: String) = text.length == 6 && text.all { it in '0'..'9' }

    /**
     * Pair at [address] (the app's own address, or one a scanned QR code named). [credential] is the code or secret.
     * [pin] is a fingerprint known out of band (a v=2 QR code's) or confirmed by the owner this time; [adopt] allows the app's
     * address to become [address] when they differ (only for a scanned QR code the owner confirmed).
     */
    fun redeem(
        context: Context, address: String, kind: String, credential: String,
        pin: String? = null, adopt: Boolean = false, name: String? = null,
    ): Result {
        val startBase = Iris.base
        if (address.isEmpty() || (!adopt && address != startBase)) return Result(Status.ADDRESS_CHANGED)
        val saved = LanClient.pinFor(address)
        if (pin != null && saved != null && !saved.equals(pin, ignoreCase = true)) {
            return Result(Status.PIN_MISMATCH, mismatchMessage(address))
        }
        val trusted = saved ?: pin
        return try {
            if (trusted != null) redeemPinned(context, startBase, address, kind, credential, trusted, name)
            else redeemChecked(context, startBase, address, kind, credential, name)
        } catch (error: Iris.PinMismatch) {
            Result(Status.PIN_MISMATCH, mismatchMessage(address))
        } catch (error: Exception) {
            unreachable(context, address, error)
        }
    }

    private fun unreachable(context: Context, address: String, error: Exception?) = Result(Status.UNREACHABLE,
        trouble = PairTrouble.of(error, PcAddress.hostAndPort(address)?.first.orEmpty(), TailscaleApp.state(context)))

    private fun mismatchMessage(address: String) =
        "This isn't the PC this phone expected at $address: its certificate is different. Nothing was sent. If you reset " +
            "the PC's home-network connection, forget the saved certificate and compare the code again; otherwise someone " +
            "on this network may be pretending to be your PC."

    private fun deviceBody(context: Context, extra: JSONObject.() -> Unit): ByteArray {
        val tablet = context.resources.configuration.smallestScreenWidthDp >= 600
        return JSONObject().put("name", "${Build.MANUFACTURER} ${Build.MODEL}").put("type", if (tablet) "tablet" else "phone")
            .put("public_key", DeviceIdentity.publicKey()).apply(extra).toString().toByteArray()
    }

    /** Case 2: the system's certificate check, the code sent as always. A failed certificate goes on to case 3. */
    private fun redeemChecked(context: Context, startBase: String, address: String, kind: String, credential: String, name: String?): Result {
        val body = deviceBody(context) {
            put("code", if (kind == CODE) credential else "").put("secret", if (kind == SECRET) credential else "")
        }
        val path = "/connect/pair"
        val reply = try {
            Iris.send("$address$path", "POST", body, "application/json", null, null, 30_000, null, path, followRedirects = false)
        } catch (error: javax.net.ssl.SSLException) {
            return untrusted(context, address, error)
        }
        return finish(context, startBase, address, reply, null, name)
    }

    /** Case 3, step one: look at the certificate (nothing is sent) and ask the owner to compare. */
    private fun untrusted(context: Context, address: String, error: Exception): Result {
        val (host, port) = PcAddress.hostAndPort(address) ?: return Result(Status.UNREACHABLE)
        if (PcAddress.alwaysHasRealCertificate(host)) {
            if (!PairTrouble.certificateRefused(error)) return unreachable(context, address, error)  // it showed none at all
            return Result(Status.BAD_CERTIFICATE,
                "$host should have a normal certificate, but it showed one the phone doesn't trust. Pairing was stopped: " +
                    "someone on this network may be in the way. Try again on another network.")
        }
        val fingerprint = CertCapture.fetch(host, port) ?: return unreachable(context, address, null)
        return Result(Status.CONFIRM_CERT, fingerprint = fingerprint, checkCode = PairingProof.checkCode(fingerprint))
    }

    /** Cases 1 and 3, step two: a connection that trusts exactly [pin], and a proof instead of the code. */
    private fun redeemPinned(context: Context, startBase: String, address: String, kind: String, credential: String, pin: String, name: String?): Result {
        val publicKey = DeviceIdentity.publicKey()
        val begin = Iris.send("$address/connect/pair/begin", "POST", "{}".toByteArray(), "application/json", null, null,
            15_000, null, "/connect/pair/begin", followRedirects = false, pin = pin)
        val begun = parse(begin.body)
        if (begin.status != 200) return failure(begin.status, begun)
        val nonce = begun.optString("nonce")
        if (nonce.isEmpty()) return Result(Status.REFUSED)
        val proof = PairingProof.proof(kind, credential, pin, nonce, java.util.Base64.getDecoder().decode(publicKey))
        val body = deviceBody(context) { put("kind", kind).put("proof", proof).put("nonce", nonce) }
        val reply = Iris.send("$address/connect/pair", "POST", body, "application/json", null, null, 30_000, null,
            "/connect/pair", followRedirects = false, pin = pin)
        return finish(context, startBase, address, reply, pin, name)
    }

    private fun parse(text: String): JSONObject = try { JSONObject(text) } catch (_: Exception) { JSONObject() }

    internal fun failure(status: Int, answer: JSONObject): Result = when {
        answer.optString("reason") == "account" -> Result(Status.WRONG_ACCOUNT, answer.optString("error"))
        else -> failureByStatus(status, answer)
    }

    private fun failureByStatus(status: Int, answer: JSONObject): Result = when (status) {
        401 -> Result(Status.WRONG_ACCOUNT, answer.optString("error"))  // how a PC before Beta 5 refuses another Tailscale login
        403 -> Result(Status.WRONG_CODE, answer.optString("error"))
        410 -> Result(Status.EXPIRED, answer.optString("error"))
        else -> Result(Status.REFUSED, answer.optString("error"))
    }

    private fun finish(context: Context, startBase: String, address: String, reply: Iris.Reply, pin: String?, name: String?): Result {
        val answer = parse(reply.body)
        if (reply.status != 200) return failure(reply.status, answer)
        val key = try { answer.getString("device_key") } catch (_: Exception) { return Result(Status.REFUSED) }
        // The address may have changed while this was in flight: a key from the old PC is never kept (it would be sent to the new one).
        if (!Iris.adoptPairing(context, startBase, address, key, pin, name)) return Result(Status.ADDRESS_CHANGED)
        // Learn the PC's other addresses (the Tailscale name, the tunnel name, the home address) NOW, not at the next 30 minute
        // sync: switching the app's address to one of them before this ran used to drop the pairing. Outside the lock.
        try { ConnectSync.refresh(context) } catch (_: Exception) { }
        return Result(Status.PAIRED)
    }
}
