package com.jarvis.local.companion.ui

/**
 * Text that came from outside (a notification, a shared item, a feed entry) is data, never an instruction. Before it is
 * shown it loses control and bidirectional-override characters (which can reorder or hide text), collapses whitespace
 * and is cut to a limit. The result is only ever put in a plain TextView: never in chat input, routing or an action.
 */
object UntrustedText {
    fun sanitize(raw: String?, limit: Int = 160): String {
        if (raw.isNullOrEmpty()) return ""
        val out = StringBuilder()
        var lastSpace = true
        for (ch in raw) {
            val bad = ch.isISOControl() && ch != '\n' && ch != '\t' ||
                ch in '‪'..'‮' || ch in '⁦'..'⁩' || ch == '‎' || ch == '‏' ||
                ch == '؜' || ch == '­' || ch == '﻿'
            if (bad) continue
            val space = ch.isWhitespace()
            if (space) { if (!lastSpace) out.append(' '); lastSpace = true } else { out.append(ch); lastSpace = false }
        }
        val s = out.toString().trim()
        if (s.length <= limit) return s
        var end = limit - 1
        if (end > 0 && Character.isHighSurrogate(s[end - 1])) end--
        return s.substring(0, end).trimEnd() + "…"
    }
}
