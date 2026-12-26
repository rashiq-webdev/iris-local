package com.jarvis.local

import java.io.IOException
import java.net.SocketTimeoutException

/**
 * One request over the home Wi-Fi. A late answer is not a broken Wi-Fi: some answers take the PC longer than the caller
 * waits. Before, one of them put the whole home route aside and the next requests took the slow way round. Now the PC is
 * asked for a sign of life first; only when that stays out does the caller see the error that means "this route failed".
 */
internal object HomeCall {
    /** The route works, the PC was too slow with this answer. */
    class SlowPc(val timeout: SocketTimeoutException) : IOException(timeout)

    /** [attempt] throws SocketTimeoutException only once it was connected (a connection that didn't open is LanUnreachable).
     *  A GET is asked once more on the same route; anything else may have been done already and is never sent twice. */
    fun <T> run(method: String, stillThere: () -> Boolean, attempt: () -> T): T {
        try {
            return attempt()
        } catch (late: SocketTimeoutException) {
            if (!stillThere()) throw late
            if (method != "GET") throw SlowPc(late)
        }
        try { return attempt() } catch (again: SocketTimeoutException) { throw SlowPc(again) }
    }
}
