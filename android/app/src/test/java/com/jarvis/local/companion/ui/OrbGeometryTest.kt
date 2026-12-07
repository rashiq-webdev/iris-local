package com.jarvis.local.companion.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrbGeometryTest {
    private val screen = IntRect(0, 0, 1080, 2400)
    private val insets = IntRect(0, 90, 0, 120)
    private val area = OrbGeometry.usableArea(screen, insets, 16)

    @Test fun usableAreaSubtractsInsetsAndMargin() {
        assertEquals(IntRect(16, 106, 1064, 2264), area)
    }

    @Test fun degenerateScreenNeverInverts() {
        val a = OrbGeometry.usableArea(IntRect(0, 0, 20, 50), IntRect(30, 40, 30, 40), 16)
        assertTrue(a.width >= 0 && a.height >= 0)
    }

    @Test fun clampKeepsOrbFullyInside() {
        assertEquals(Pt(16, 106), OrbGeometry.clamp(-500, -500, 150, area))
        assertEquals(Pt(1064 - 150, 2264 - 150), OrbGeometry.clamp(5000, 5000, 150, area))
        assertEquals(Pt(300, 400), OrbGeometry.clamp(300, 400, 150, area))
    }

    @Test fun orbLargerThanAreaStillGivesAPoint() {
        assertEquals(Pt(16, 106), OrbGeometry.clamp(900, 900, 5000, area))
    }

    @Test fun snapsToNearestEdge() {
        assertEquals(Edge.LEFT, OrbGeometry.nearestEdge(100, area))
        assertEquals(Edge.RIGHT, OrbGeometry.nearestEdge(900, area))
    }

    @Test fun placementRoundTripsThroughPixels() {
        val size = 150
        val p = OrbGeometry.placementFor(700, 1200, size, area)
        assertEquals(Edge.RIGHT, p.edge)
        val pt = OrbGeometry.positionFor(p, size, area)
        assertEquals(area.right - size, pt.x)
        assertEquals(1200.0, pt.y.toDouble(), 1.0)
    }

    @Test fun placementSurvivesRotation() {
        val portrait = OrbGeometry.placementFor(900, 1200, 150, area)
        val land = OrbGeometry.usableArea(IntRect(0, 0, 2400, 1080), IntRect(90, 0, 120, 0), 16)
        val pt = OrbGeometry.positionFor(portrait, 150, land)
        assertTrue(land.contains(pt.x, pt.y))
        assertEquals(land.right - 150, pt.x)
        assertTrue(pt.y + 150 <= land.bottom)
    }

    @Test fun extremeFractionsStayInside() {
        for (f in listOf(-3f, 0f, 1f, 7f, Float.NaN)) {
            val pt = OrbGeometry.positionFor(OrbPlacement(Edge.LEFT, f), 150, area)
            assertTrue("f=$f", pt.y >= area.top && pt.y + 150 <= area.bottom)
            assertEquals(area.left, pt.x)
        }
    }

    @Test fun minimizedOrbHangsOffTheEdge() {
        val pt = OrbGeometry.positionFor(OrbPlacement(Edge.RIGHT, 0.5f), 150, area, hang = 100)
        assertEquals(area.right - 150 + 100, pt.x)
        val l = OrbGeometry.positionFor(OrbPlacement(Edge.LEFT, 0.5f), 150, area, hang = 100)
        assertEquals(area.left - 100, l.x)
    }

    @Test fun tinyAreaPlacementFractionIsHalf() {
        val tiny = IntRect(0, 0, 200, 100)
        assertEquals(0.5f, OrbGeometry.placementFor(10, 10, 150, tiny).yFraction, 0.001f)
    }

    @Test fun dismissZoneIsBottomCentre() {
        val zone = OrbGeometry.dismissZone(area, 150)
        assertEquals(area.bottom, zone.bottom)
        assertTrue(OrbGeometry.inDismissZone(area.centerX - 75, area.bottom - 150, 150, zone))
        assertFalse(OrbGeometry.inDismissZone(20, 300, 150, zone))
    }

    @Test fun swipeDirectionDependsOnDockedEdge() {
        assertTrue(OrbGeometry.towardEdge(Edge.RIGHT, 50f))
        assertFalse(OrbGeometry.towardEdge(Edge.RIGHT, -50f))
        assertTrue(OrbGeometry.towardEdge(Edge.LEFT, -50f))
    }

    @Test fun panelOpensOnTheOrbsSideAndStaysInside() {
        val orb = IntRect(900, 100, 1050, 250)
        val r = OrbGeometry.panelRect(orb, 900, 1600, area)
        assertEquals(area.right, r.right)
        assertTrue(r.top >= area.top && r.bottom <= area.bottom)
        val left = OrbGeometry.panelRect(IntRect(16, 1000, 166, 1150), 900, 600, area)
        assertEquals(area.left, left.left)
    }

    @Test fun panelWidthCappedOnTablets() {
        val wide = IntRect(0, 0, 2560, 1600)
        val r = OrbGeometry.panelRect(IntRect(2400, 700, 2550, 850), 2000, 800, wide, maxW = 720)
        assertEquals(720, r.width)
    }

    @Test fun panelShrinksAboveKeyboard() {
        val r = OrbGeometry.panelRect(IntRect(900, 1500, 1050, 1650), 900, 1600, area, imeHeight = 900)
        assertTrue(r.bottom <= area.bottom - 900)
        assertTrue(r.top >= area.top)
    }

    @Test fun chatSitsAboveKeyboardWhenHeightKnownElseAtTop() {
        val withIme = OrbGeometry.chatRect(area, 900, 700, imeHeight = 1000)
        assertEquals(area.bottom - 1000, withIme.bottom)
        val without = OrbGeometry.chatRect(area, 900, 2000, imeHeight = 0)
        assertEquals(area.top, without.top)
        assertTrue(without.height <= (area.height * 0.42f).toInt())
    }

    @Test fun orientationFromSize() {
        assertEquals(Orientation.PORTRAIT, Orientation.of(1080, 2400))
        assertEquals(Orientation.LANDSCAPE, Orientation.of(2400, 1080))
        assertEquals(Orientation.PORTRAIT, Orientation.of(1000, 1000))
    }

    @Test fun gridPanelHeightGrowsOnTallScreensWithinBounds() {
        assertEquals(380, OrbGeometry.gridPanelHeightDp(500))   // short: the old height
        assertEquals(476, OrbGeometry.gridPanelHeightDp(794))   // a 794 dp phone: 60%
        assertEquals(520, OrbGeometry.gridPanelHeightDp(1200))  // capped
    }
}
