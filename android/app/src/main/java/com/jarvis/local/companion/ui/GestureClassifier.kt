package com.jarvis.local.companion.ui

import kotlin.math.abs
import kotlin.math.hypot

/** What the user did to the orb. Produced by [GestureClassifier]; mapped to actions by [GestureAssignments]. */
sealed interface GestureEvent {
    data object Tap : GestureEvent
    data object DoubleTap : GestureEvent
    data object LongPress : GestureEvent
    data object BadgeTap : GestureEvent
    data class DragStart(val x: Float, val y: Float) : GestureEvent
    data class DragMove(val x: Float, val y: Float) : GestureEvent
    data class DragEnd(val x: Float, val y: Float) : GestureEvent
    /** A quick fling toward the docked edge: minimize. */
    data object SwipeToEdge : GestureEvent
    data object Cancelled : GestureEvent
}

data class GestureConfig(
    val touchSlopPx: Float = 12f,
    val longPressMs: Long = 450,
    val doubleTapMs: Long = 280,
    /** When no gesture uses a double tap, a tap fires at once instead of waiting [doubleTapMs]. */
    val doubleTapEnabled: Boolean = true,
    val swipeMinPx: Float = 40f,
    val swipeMinVelocity: Float = 900f,   // px per second
    val velocityWindowMs: Long = 120,
)

/**
 * A small, time-driven touch state machine (no Android types, driven by the view with real timestamps).
 * The view calls [onDown]/[onMove]/[onUp]/[onCancel] and, when [nextDeadline] is non-null, [onTime] at that time.
 * Every method returns the events produced (possibly none).
 */
class GestureClassifier(private val config: GestureConfig = GestureConfig()) {
    private enum class Phase { IDLE, DOWN, DRAGGING, LONG_PRESSED }

    private var phase = Phase.IDLE
    private var downX = 0f
    private var downY = 0f
    private var downTime = 0L
    private var onBadge = false
    private var dockedEdge = Edge.RIGHT
    private var pendingTapAt = -1L        // a tap waits here for a possible second tap
    private var pendingTapX = 0f
    private var pendingTapY = 0f
    private val samples = ArrayDeque<Triple<Long, Float, Float>>()

    /** The time at which [onTime] must next be called, or null when nothing is pending. */
    fun nextDeadline(): Long? = when {
        phase == Phase.DOWN && !onBadge -> downTime + config.longPressMs
        pendingTapAt >= 0 -> pendingTapAt
        else -> null
    }

    fun onDown(time: Long, x: Float, y: Float, badge: Boolean = false, docked: Edge = Edge.RIGHT): List<GestureEvent> {
        val out = mutableListOf<GestureEvent>()
        // A tap still waiting for a second tap fires now when this touch is late or somewhere else.
        if (pendingTapAt >= 0 && (time >= pendingTapAt || !near(x, y, pendingTapX, pendingTapY))) {
            out += GestureEvent.Tap; pendingTapAt = -1
        }
        phase = Phase.DOWN
        downX = x; downY = y; downTime = time; onBadge = badge; dockedEdge = docked
        samples.clear(); samples.addLast(Triple(time, x, y))
        return out
    }

    fun onMove(time: Long, x: Float, y: Float): List<GestureEvent> {
        when (phase) {
            Phase.DOWN -> {
                if (!near(x, y, downX, downY)) {
                    phase = Phase.DRAGGING
                    pendingTapAt = -1       // moving cancels a pending first tap's double-tap window
                    record(time, x, y)
                    return listOf(GestureEvent.DragStart(downX, downY), GestureEvent.DragMove(x, y))
                }
            }
            Phase.DRAGGING -> { record(time, x, y); return listOf(GestureEvent.DragMove(x, y)) }
            else -> {}
        }
        return emptyList()
    }

    fun onUp(time: Long, x: Float, y: Float): List<GestureEvent> {
        val was = phase
        phase = Phase.IDLE
        when (was) {
            Phase.DRAGGING -> {
                record(time, x, y)
                val vx = velocityX()
                val dx = x - downX
                val dy = y - downY
                val fling = abs(vx) >= config.swipeMinVelocity && abs(dx) >= config.swipeMinPx &&
                    abs(dx) > 2 * abs(dy) && OrbGeometry.towardEdge(dockedEdge, dx)
                return if (fling) listOf(GestureEvent.DragEnd(x, y), GestureEvent.SwipeToEdge)
                else listOf(GestureEvent.DragEnd(x, y))
            }
            Phase.DOWN -> {
                if (onBadge) return listOf(GestureEvent.BadgeTap)
                if (!config.doubleTapEnabled) return listOf(GestureEvent.Tap)
                if (pendingTapAt >= 0 && near(x, y, pendingTapX, pendingTapY)) {
                    pendingTapAt = -1
                    return listOf(GestureEvent.DoubleTap)
                }
                pendingTapAt = time + config.doubleTapMs
                pendingTapX = x; pendingTapY = y
                return emptyList()
            }
            else -> return emptyList()   // LONG_PRESSED already fired; IDLE: stray up
        }
    }

    fun onTime(now: Long): List<GestureEvent> {
        if (phase == Phase.DOWN && now >= downTime + config.longPressMs && !onBadge) {
            phase = Phase.LONG_PRESSED
            pendingTapAt = -1
            return listOf(GestureEvent.LongPress)
        }
        if (phase == Phase.IDLE && pendingTapAt >= 0 && now >= pendingTapAt) {
            pendingTapAt = -1
            return listOf(GestureEvent.Tap)
        }
        return emptyList()
    }

    fun onCancel(): List<GestureEvent> {
        val dragging = phase == Phase.DRAGGING
        phase = Phase.IDLE; pendingTapAt = -1; samples.clear()
        return if (dragging) listOf(GestureEvent.Cancelled) else emptyList()
    }

    private fun near(x: Float, y: Float, ox: Float, oy: Float) = hypot(x - ox, y - oy) <= config.touchSlopPx

    private fun record(time: Long, x: Float, y: Float) {
        samples.addLast(Triple(time, x, y))
        while (samples.size > 2 && time - samples.first().first > config.velocityWindowMs) samples.removeFirst()
    }

    private fun velocityX(): Float {
        if (samples.size < 2) return 0f
        val a = samples.first(); val b = samples.last()
        val dt = (b.first - a.first).coerceAtLeast(1)
        return (b.second - a.second) * 1000f / dt
    }
}
