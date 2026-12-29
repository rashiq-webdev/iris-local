package com.jarvis.local

/** When a PC microphone, sound or camera stream that dropped comes back by itself (plain rules, tested on the JVM). */
internal object SenseRetry {
    /** Waits before each new try. Together longer than the PC needs to notice that this phone went away, because until then it
     *  answers "Another phone is listening". */
    val WAITS_MS = longArrayOf(1_000, 2_000, 4_000, 8_000, 15_000, 15_000)

    /** The wait before the next try, or null when it ended for good: the owner or the PC stopped it (1000), it isn't allowed
     *  (4xxx, 401, 403), or a message broke the rules (1002). Only a stream that had worked comes back: one that never
     *  started has something to say to the owner. */
    fun waitFor(code: Int, hadWorked: Boolean, tries: Int): Long? {
        if (!hadWorked || tries >= WAITS_MS.size) return null
        if (code == 1000 || code == 1002 || code == 401 || code == 403 || code in 4000..4999) return null
        return WAITS_MS[tries]
    }

    /** Leave the home Wi-Fi for the saved address: it carried nothing, or the PC's guard refused it there. The guard never says
     *  why; a refusal with words ("Allow PC microphone on the PC first") is Iris's own answer and the same on every route. */
    fun leaveHome(code: Int, heard: Boolean, reason: String = ""): Boolean = if (code in 4000..4999 && reason.isNotBlank()) false else when (code) {
        401, 403, 4401, 4403 -> true
        1000, 1002, 1013 -> false          // the PC itself answered: the other way round would say the same
        else -> !heard
    }
}
