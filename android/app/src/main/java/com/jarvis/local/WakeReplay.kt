package com.jarvis.local

/** The detector supplies no word-end timestamp, so replay up to 700 ms of 100 ms frames. */
internal fun selectWakeReplayFrames(preroll: List<ShortArray>): List<ShortArray> =
    preroll.takeLast(7)
