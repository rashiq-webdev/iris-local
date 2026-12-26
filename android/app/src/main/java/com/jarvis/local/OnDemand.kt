package com.jarvis.local

/**
 * Something big that is loaded when it is needed and let go after `idleMs` without use (the on-phone model: about 2 GB).
 * One lock covers loading, using and freeing, so it can never be freed while it is in use, or loaded twice. `later` runs a
 * task after a delay; `now` is a clock in ms. Nothing here knows about Android: tested on the JVM.
 */
internal class OnDemand(
    private val idleMs: Long,
    private val load: () -> Long,          // a handle, or 0 when it couldn't be loaded
    private val free: (Long) -> Unit,
    private val later: (Long, () -> Unit) -> Unit,
    private val now: () -> Long,
) {
    private var handle = 0L
    private var lastUse = 0L
    private var checking = false

    /** Run `block` with the loaded handle; null when it couldn't be loaded. Blocks while another use is running. */
    @Synchronized fun <T> use(block: (Long) -> T): T? {
        if (handle == 0L) handle = load()
        if (handle == 0L) return null
        try {
            return block(handle)
        } finally {
            lastUse = now()  // counted from the end of the work, however long it took
            if (!checking) { checking = true; later(idleMs, ::check) }
        }
    }

    @Synchronized private fun check() {
        checking = false
        if (handle == 0L) return
        val left = lastUse + idleMs - now()
        if (left > 0) { checking = true; later(left, ::check); return }
        val old = handle
        handle = 0L  // first: nothing can find a freed handle, even if freeing fails
        free(old)
    }
}
