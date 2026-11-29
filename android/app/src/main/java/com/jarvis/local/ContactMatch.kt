package com.jarvis.local

/**
 * Who to call or message (Jarvis 2.0 milestone 3.8, moved out of PhoneActions unchanged): a number said aloud wins;
 * otherwise the contact whose name matches exactly, then one that starts with the words, then one that contains
 * them. Pure Kotlin, so it is unit tested on the JVM.
 */
object ContactMatch {
    /** The number itself when one was said ("call 98400 12345"), else null. */
    fun spokenNumber(who: String): String? {
        val digits = who.filter { it.isDigit() || it == '+' }
        return if (digits.count { it.isDigit() } >= 5) digits else null
    }

    /** The best (name, number) among the contacts for what was said, or null. */
    fun best(who: String, contacts: List<Pair<String, String>>): Pair<String, String>? {
        val wanted = who.lowercase().removePrefix("my ").trim()
        if (wanted.isEmpty()) return null
        return contacts.firstOrNull { it.first.lowercase() == wanted }
            ?: contacts.firstOrNull { it.first.lowercase().startsWith(wanted) }
            ?: contacts.firstOrNull { wanted in it.first.lowercase() }
    }
}
