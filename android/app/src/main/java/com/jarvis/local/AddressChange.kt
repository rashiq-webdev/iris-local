package com.jarvis.local

import android.content.Context
import android.os.Handler
import android.os.Looper
import kotlin.concurrent.thread

/**
 * Changing the PC address while paired. The pairing survives only a switch between addresses THIS PC told the phone about
 * (/app/connect-info). That list used to arrive only at the listener service's start and every 30 minutes, so switching to the
 * tunnel name soon after pairing silently dropped the pairing. Now: a switch that would drop it first syncs connect-info
 * (off the main thread), then, if the pairing would still be dropped, the owner is told plainly and must confirm.
 */
object AddressChange {
    const val DROP_MESSAGE =
        "This address isn't one your PC has told this phone about, so it is treated as another PC, which you pair next. Your " +
            "current PC stays saved: switch back in Devices > Your PCs. If it is the same PC (its Tailscale, home Wi-Fi or tunnel name), cancel, " +
            "make sure the PC is reachable now, and try again: the phone learns the PC's addresses right after pairing and " +
            "each time it connects."

    /** [done] runs on the main thread: true when saving this address would still drop the pairing after the sync. */
    fun check(context: Context, address: String, done: (Boolean) -> Unit) {
        val app = context.applicationContext
        if (!Iris.wouldDropPairing(app, address)) { done(false); return }
        thread(name = "address-change-sync") {
            try { ConnectSync.refresh(app) } catch (_: Exception) { }
            val drops = Iris.wouldDropPairing(app, address)
            Handler(Looper.getMainLooper()).post { done(drops) }
        }
    }
}
