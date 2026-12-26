package com.jarvis.local

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.annotation.StringRes
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.security.cert.CertificateException
import javax.net.ssl.SSLException
import javax.net.ssl.SSLPeerUnverifiedException

/** Tailscale on this phone, as far as an app can see it: not installed, installed but not connected, connected. Which account
 *  it is signed in with is not visible. */
internal enum class PhoneTailscale { MISSING, OFF, ON }

internal object TailscaleApp {
    const val PACKAGE = "com.tailscale.ipn"

    /** [interfaces]: name and addresses of each network interface that is up. Connected = a tunnel with an address of Tailscale's
     *  range (a phone network can use that range too, but not on a tunnel). */
    fun stateOf(installed: Boolean, interfaces: List<Pair<String, List<String>>>): PhoneTailscale = when {
        interfaces.any { (name, addresses) -> name.startsWith("tun") && addresses.any(::tailscaleAddress) } -> PhoneTailscale.ON
        installed -> PhoneTailscale.OFF
        else -> PhoneTailscale.MISSING
    }

    private fun tailscaleAddress(text: String): Boolean {
        val parts = text.split(".").map { it.toIntOrNull() ?: return false }
        return parts.size == 4 && parts[0] == 100 && parts[1] in 64..127
    }

    fun state(context: Context): PhoneTailscale {
        val installed = try { context.packageManager.getPackageInfo(PACKAGE, 0); true } catch (_: Exception) { false }
        val up = try {
            java.net.NetworkInterface.getNetworkInterfaces().toList().filter { it.isUp }
                .map { item -> item.name to item.inetAddresses.toList().mapNotNull { it.hostAddress } }
        } catch (_: Exception) { emptyList() }
        return stateOf(installed, up)
    }

    /** Opens the app, or its Play Store page when it isn't installed. False when nothing could be opened. */
    fun open(context: Context): Boolean {
        val app = context.packageManager.getLaunchIntentForPackage(PACKAGE)
        val pages = listOfNotNull(app, page("market://details?id=$PACKAGE"), page("https://play.google.com/store/apps/details?id=$PACKAGE"))
        for (intent in pages) {
            try { context.startActivity(intent); return true } catch (_: ActivityNotFoundException) { }
        }
        return false
    }

    private fun page(address: String) = Intent(Intent.ACTION_VIEW, Uri.parse(address))
}

/** Why the PC could not be reached while pairing, in words that say what to do. The text needs the three Branding names. */
internal enum class PairTrouble(@StringRes val text: Int) {
    TAILSCALE_MISSING(R.string.setup_trouble_tailscale_missing),
    TAILSCALE_OFF(R.string.setup_trouble_tailscale_off),
    OTHER_ACCOUNT(R.string.setup_trouble_other_account),
    PC_SILENT(R.string.setup_trouble_pc_silent),
    NOT_OPEN(R.string.setup_trouble_not_open),
    NOT_READY(R.string.setup_trouble_not_ready),
    HOME_WIFI(R.string.setup_trouble_home_wifi),
    UNKNOWN(R.string.setup_pair_unreachable),
    ;

    companion object {
        private fun causes(error: Throwable?) = generateSequence(error) { it.cause }.take(8)

        /** The PC showed a certificate and it was not accepted: a security matter. Every other TLS failure (it closed the connection,
         *  or has no certificate yet: Tailscale makes the first one on the first request) is not. */
        fun certificateRefused(error: Throwable?): Boolean =
            causes(error).any { it is CertificateException || it is SSLPeerUnverifiedException }

        fun of(error: Throwable?, host: String, tailscale: PhoneTailscale): PairTrouble {
            if (PairLink.privateIpv4(host)) return HOME_WIFI
            if (!host.lowercase().removeSuffix(".").endsWith(".ts.net")) return UNKNOWN
            return when {
                tailscale == PhoneTailscale.MISSING -> TAILSCALE_MISSING
                tailscale == PhoneTailscale.OFF -> TAILSCALE_OFF
                causes(error).any { it is UnknownHostException } -> OTHER_ACCOUNT  // connected, and its network has no such PC
                causes(error).any { it is SSLException } -> NOT_READY
                causes(error).any { it is SocketTimeoutException } -> PC_SILENT
                causes(error).any { "refused" in it.message.orEmpty().lowercase() } -> NOT_OPEN
                else -> UNKNOWN
            }
        }
    }
}
