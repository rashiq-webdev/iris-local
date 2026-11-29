package com.jarvis.local

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.graphics.Rect
import android.os.Bundle
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Jarvis's hands on the phone (the user turns it on once in Settings → Accessibility → Jarvis): read what's on
 * screen, tap, type, scroll, Back / Home / Recents. Used by the phone brain (PhoneBrain.kt). It never acts by itself:
 * every action comes from a request the user made, and risky ones (send, pay, delete, call) are confirmed first.
 */
class PhoneControl : AccessibilityService() {
    companion object {
        @Volatile var instance: PhoneControl? = null
        fun on() = instance != null
    }

    /** The last screen read: index -> node, so "tap 3" means the element numbered 3 in that reading. */
    private var lastNodes: List<AccessibilityNodeInfo> = emptyList()

    override fun onServiceConnected() { instance = this }
    override fun onDestroy() { instance = null; super.onDestroy() }
    override fun onUnbind(intent: android.content.Intent?): Boolean { instance = null; return super.onUnbind(intent) }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    /** The screen as numbered elements: their words, what they are, and whether they can be tapped or typed into. */
    fun readScreen(): JSONObject {
        val root = rootInActiveWindow ?: return JSONObject().put("error", "Nothing readable on screen right now")
        val nodes = mutableListOf<AccessibilityNodeInfo>()
        val items = JSONArray()
        fun walk(node: AccessibilityNodeInfo?, depth: Int) {
            if (node == null || depth > 40 || nodes.size >= 150) return
            if (!node.isVisibleToUser) return
            val words = listOfNotNull(node.text?.toString(), node.contentDescription?.toString(),
                node.hintText?.toString()).map { it.trim() }.filter { it.isNotEmpty() }.distinct().joinToString(" · ")
            val useful = words.isNotEmpty() || node.isClickable || node.isEditable || node.isScrollable
            if (useful) {
                val box = Rect().also { node.getBoundsInScreen(it) }
                nodes += node
                items.put(JSONObject().put("n", nodes.size).put("text", words.take(160))
                    .put("kind", (node.className ?: "").toString().substringAfterLast('.'))
                    .apply {
                        if (node.isClickable) put("tap", true)
                        if (node.isEditable) put("type", true)
                        if (node.isScrollable) put("scroll", true)
                        if (node.isChecked) put("checked", true)
                    }.put("at", "${box.centerX()},${box.centerY()}"))
            }
            for (i in 0 until node.childCount) walk(node.getChild(i), depth + 1)
        }
        walk(root, 0)
        lastNodes = nodes
        return JSONObject().put("app", root.packageName?.toString() ?: "").put("elements", items)
    }

    fun words(n: Int): String {
        val node = lastNodes.getOrNull(n - 1) ?: return ""
        return listOfNotNull(node.text?.toString(), node.contentDescription?.toString()).joinToString(" ")
    }

    /** Tap element n from the last reading (or its nearest tappable parent); by position when it can't be clicked. */
    fun tap(n: Int): String {
        val node = lastNodes.getOrNull(n - 1) ?: return "No element $n: read the screen again"
        var target: AccessibilityNodeInfo? = node
        while (target != null && !target.isClickable) target = target.parent
        if (target != null && target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) return "tapped $n"
        val box = Rect().also { node.getBoundsInScreen(it) }
        return if (gesture(box.centerX().toFloat(), box.centerY().toFloat())) "tapped $n (by position)" else "couldn't tap $n"
    }

    /** Put text in element n (a text field), or in the focused field when n is 0. */
    fun type(n: Int, text: String): String {
        val node = if (n > 0) lastNodes.getOrNull(n - 1) else rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        node ?: return "No text field to type into: read the screen and pick one"
        if (!node.isEditable) return "Element $n isn't a text field"
        node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text) }
        return if (node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) "typed" else "couldn't type there"
    }

    fun scroll(n: Int, down: Boolean): String {
        val node = if (n > 0) lastNodes.getOrNull(n - 1) else null
        val target = node ?: findScrollable(rootInActiveWindow) ?: return "Nothing scrollable on screen"
        val action = if (down) AccessibilityNodeInfo.ACTION_SCROLL_FORWARD else AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
        return if (target.performAction(action)) "scrolled ${if (down) "down" else "up"}" else "couldn't scroll"
    }

    private fun findScrollable(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
        if (node == null) return null
        if (node.isScrollable && node.isVisibleToUser) return node
        for (i in 0 until node.childCount) findScrollable(node.getChild(i))?.let { return it }
        return null
    }

    fun press(key: String): String {
        val action = when (key) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            "notifications" -> GLOBAL_ACTION_NOTIFICATIONS
            "quick_settings" -> GLOBAL_ACTION_QUICK_SETTINGS
            else -> return "Unknown key: $key"
        }
        return if (performGlobalAction(action)) "pressed $key" else "couldn't press $key"
    }

    /** A tap at a screen position (pixels): the PC's click on the mirrored screen (Connect C8). */
    fun tapAt(x: Float, y: Float): Boolean = gesture(x, y)

    /** A swipe between two screen positions (pixels) over `ms` milliseconds (Connect C8). */
    fun swipe(x1: Float, y1: Float, x2: Float, y2: Float, ms: Long): Boolean {
        val stroke = GestureDescription.StrokeDescription(Path().apply { moveTo(x1, y1); lineTo(x2, y2) }, 0,
            ms.coerceIn(50, 2000))
        return dispatchGesture(GestureDescription.Builder().addStroke(stroke).build(), null, null)
    }

    private fun gesture(x: Float, y: Float): Boolean {
        val stroke = GestureDescription.StrokeDescription(Path().apply { moveTo(x, y) }, 0, 60)
        val done = CountDownLatch(1)
        var ok = false
        val sent = dispatchGesture(GestureDescription.Builder().addStroke(stroke).build(), object : GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) { ok = true; done.countDown() }
            override fun onCancelled(gestureDescription: GestureDescription?) { done.countDown() }
        }, null)
        if (sent) done.await(2, TimeUnit.SECONDS)
        return ok
    }
}
