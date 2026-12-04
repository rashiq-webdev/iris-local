package com.jarvis.local

/**
 * The user's rule (2026-11-26): only requests about the PC go to the PC; everything else is handled on the phone.
 * A request is about the PC when it names the PC (or its Claude Code / Codex sessions, screen, desktop or files).
 */
object PcRouting {
    private val PC = Regex(
        "\\b(pc|computer|laptop|desktop|windows|claude( code)?|codex|terminal|vs ?code|" +
            "(on|in|from|to) (the|my) (pc|computer|laptop|screen|desktop)|my (pc|computer|laptop)|" +
            "(pc|computer|laptop)'s|lock (the|my) (pc|computer)|unlock|switch (the )?(account|user))\\b",
        RegexOption.IGNORE_CASE)

    fun isPcCommand(text: String) = PC.containsMatchIn(text)

    private val END = Regex("^\\s*(stop|that's all|that is all|thanks|thank you|bye|goodbye|nothing|never ?mind|" +
        "no thanks|cancel)[.!]?\\s*$", RegexOption.IGNORE_CASE)

    private val OTHER_PLACE = Regex(
        """\b(time|date|day)\b.*\b(in|at|for|of)\s+(?!the\b|my\b|a\b|an\b|this\b|that\b|\d)[a-z]{3,}""",
        RegexOption.IGNORE_CASE)

    /** "what is the time in Singapore": the phone's own clock can't answer it, so it goes to the brain. */
    fun asksAboutAnotherPlace(text: String) = OTHER_PLACE.containsMatchIn(text)

    /** Ends the conversation ("stop", "that's all", "thanks"…). */
    fun isEnd(text: String) = END.matches(text)
}
