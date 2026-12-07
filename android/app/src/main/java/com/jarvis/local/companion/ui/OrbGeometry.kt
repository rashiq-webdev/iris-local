package com.jarvis.local.companion.ui

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** Plain integer rectangle (pixels) so the placement math runs on the JVM. */
data class IntRect(val left: Int, val top: Int, val right: Int, val bottom: Int) {
    val width get() = right - left
    val height get() = bottom - top
    val centerX get() = (left + right) / 2
    val centerY get() = (top + bottom) / 2
    fun contains(x: Int, y: Int) = x in left until right && y in top until bottom
}

data class Pt(val x: Int, val y: Int)

enum class Edge { LEFT, RIGHT }

enum class Orientation { PORTRAIT, LANDSCAPE;
    companion object { fun of(width: Int, height: Int) = if (width > height) LANDSCAPE else PORTRAIT }
}

/**
 * Where the orb rests: on the left or right edge, at a fraction (0 = top, 1 = bottom) of the free vertical range.
 * A fraction survives rotation, tablets, split-screen resizing and cutouts; pixels would not.
 */
data class OrbPlacement(val edge: Edge = Edge.RIGHT, val yFraction: Float = 0.6f) {
    fun sane() = copy(yFraction = if (yFraction.isNaN()) 0.6f else yFraction.coerceIn(0f, 1f))
}

/** Placement, clamping and snapping math for the orb and its panels. No Android types. */
object OrbGeometry {
    /** The area the orb may use: the screen minus system bars / cutouts (insets) and a small margin. */
    fun usableArea(screen: IntRect, insets: IntRect, margin: Int): IntRect {
        val l = screen.left + max(0, insets.left) + margin
        val t = screen.top + max(0, insets.top) + margin
        val r = screen.right - max(0, insets.right) - margin
        val b = screen.bottom - max(0, insets.bottom) - margin
        // A degenerate screen (split-screen sliver) still yields a valid, non-inverted area.
        return IntRect(l, t, max(l, r), max(t, b))
    }

    /** Top-left of an orb of [size] kept fully inside [area]. */
    fun clamp(x: Int, y: Int, size: Int, area: IntRect): Pt =
        Pt(x.coerceIn(area.left, max(area.left, area.right - size)), y.coerceIn(area.top, max(area.top, area.bottom - size)))

    fun nearestEdge(centerX: Int, area: IntRect): Edge = if (centerX < area.centerX) Edge.LEFT else Edge.RIGHT

    /** Top-left pixel position for a saved placement. [peek] pixels of an edge-docked orb may hang off-screen (minimized). */
    fun positionFor(placement: OrbPlacement, size: Int, area: IntRect, hang: Int = 0): Pt {
        val p = placement.sane()
        val x = when (p.edge) { Edge.LEFT -> area.left - hang; Edge.RIGHT -> max(area.left, area.right - size) + hang }
        val range = max(0, area.height - size)
        val y = area.top + (range * p.yFraction).toInt()
        return Pt(x, y)
    }

    /** Placement to remember after a drag ends at top-left (x, y): snapped to the nearest edge, fraction of the range. */
    fun placementFor(x: Int, y: Int, size: Int, area: IntRect): OrbPlacement {
        val clamped = clamp(x, y, size, area)
        val range = area.height - size
        val f = if (range <= 0) 0.5f else (clamped.y - area.top).toFloat() / range
        return OrbPlacement(nearestEdge(clamped.x + size / 2, area), f.coerceIn(0f, 1f))
    }

    /** The dismiss target: a band at the bottom centre of the screen where a dragged orb is dropped to hide it. */
    fun dismissZone(area: IntRect, orbSize: Int): IntRect {
        val w = orbSize * 2
        val h = orbSize * 2
        val cx = area.centerX
        return IntRect(cx - w / 2, max(area.top, area.bottom - h), cx + w / 2, area.bottom)
    }

    fun inDismissZone(x: Int, y: Int, size: Int, zone: IntRect) = zone.contains(x + size / 2, y + size / 2)

    /** Is a fling toward the docked edge? (a "swipe to minimize"). */
    fun towardEdge(edge: Edge, dx: Float) = if (edge == Edge.LEFT) dx < 0 else dx > 0

    /**
     * Rectangle for a panel opened from the orb. Width is capped (tablets), it sits beside the orb on the orb's side,
     * vertically centred on the orb but kept inside [area] above the keyboard ([imeHeight] px, 0 when hidden).
     */
    /**
     * The shortcut panel's height in dp: 380 on short screens, up to 60% of the usable height on tall ones (max 520), so the
     * tile grid keeps about two and a half rows next to a result text (real phone, 2026-12-07: 380 left one and a half).
     */
    fun gridPanelHeightDp(areaHeightDp: Int): Int = (areaHeightDp * 0.6f).toInt().coerceIn(380, 520)

    fun panelRect(orb: IntRect, panelW: Int, panelH: Int, area: IntRect, imeHeight: Int = 0, maxW: Int = Int.MAX_VALUE): IntRect {
        val bottomLimit = max(area.top, area.bottom - max(0, imeHeight))
        val w = min(min(panelW, maxW), area.width)
        val h = min(panelH, bottomLimit - area.top)
        val onRight = orb.centerX >= area.centerX
        val x = if (onRight) area.right - w else area.left
        val y = (orb.centerY - h / 2).coerceIn(area.top, max(area.top, bottomLimit - h))
        return IntRect(x, y, x + w, y + h)
    }

    /**
     * The chat panel while the keyboard is up: sits at the top of the usable area when the IME height is unknown
     * (some devices do not report it for overlay windows), otherwise right above the keyboard.
     */
    fun chatRect(area: IntRect, panelW: Int, panelH: Int, imeHeight: Int, maxW: Int = Int.MAX_VALUE): IntRect {
        val w = min(min(panelW, maxW), area.width)
        val x = area.left + (area.width - w) / 2
        if (imeHeight > 0) {
            val bottom = max(area.top, area.bottom - imeHeight)
            val h = min(panelH, bottom - area.top)
            return IntRect(x, bottom - h, x + w, bottom)
        }
        val h = min(panelH, (area.height * 0.42f).toInt())
        return IntRect(x, area.top, x + w, area.top + h)
    }

    /** Distance helper for tests and the drag-to-dismiss "magnet". */
    fun distance(a: Pt, b: Pt) = abs(a.x - b.x) + abs(a.y - b.y)
}
