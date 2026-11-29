package com.jarvis.local

/**
 * Hides one-time codes before a notification leaves the phone (Jarvis Connect C6): the same rules as
 * jarvis_core/connect_notifications.redact on the PC, held to the same cases (tests/fixtures/redaction.json).
 * Best effort: with a keyword (code, OTP, verification...) every 4-8 digit group; without one, any standalone
 * 6-8 digit number.
 */
object NotifyRedact {
    private const val MASK = "••••"
    private val KEYWORDS = Regex("\\b(otp|code|verification|verify|passcode|password|pin|2fa|one[- ]time|login|log in|" +
        "sign[- ]in|security|authenticat\\w*|token)\\b", RegexOption.IGNORE_CASE)
    private val DIGIT_GROUP = Regex("(?<!\\w)(?<!\\d[.,])\\d{2,4}[ -]?\\d{2,4}(?!\\w|[.,]\\d)")
    private val LONG_CODE = Regex("(?<!\\w)(?<!\\d[.,])\\d{6,8}(?!\\w|[.,]\\d)")

    fun redact(text: String?): String {
        if (text.isNullOrEmpty()) return ""
        if (KEYWORDS.containsMatchIn(text)) {
            return DIGIT_GROUP.replace(text) { match ->
                val digits = match.value.count { it.isDigit() }
                if (digits in 4..8) MASK else match.value
            }
        }
        return LONG_CODE.replace(text, MASK)
    }
}
