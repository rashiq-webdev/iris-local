package com.jarvis.local

/** The detector supplies no word-end timestamp, so replay up to 700 ms of 100 ms frames. */
internal fun selectWakeReplayFrames(preroll: List<ShortArray>): List<ShortArray> =
    preroll.takeLast(7)

/**
 * Speech recognition of only the wake phrase ("Hey Iris", with the spellings the recognizer gives it): not a request.
 * "Iris" alone counts too, as the bare wake word did before. "Hey Jarvis" is deliberately not here any more (2026-12-08).
 */
internal val WAKE_ONLY_PHRASE = Regex("""(?i)^\W*(hey|hi|ok|okay)?\W*(iris|irish|eyris|airis|ayris|ires)\W*$""")
