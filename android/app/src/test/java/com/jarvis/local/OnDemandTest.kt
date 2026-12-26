package com.jarvis.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

class OnDemandTest {
    private var clock = 0L
    private var next = 1L
    private val loads = mutableListOf<Long>()
    private val freed = mutableListOf<Long>()
    private val timers = mutableListOf<Pair<Long, () -> Unit>>()  // due time, task
    private val big = OnDemand(300_000, load = { next.also { loads += it; next++ } }, free = { freed += it },
        later = { ms, task -> timers += (clock + ms) to task }, now = { clock })

    private fun passTo(time: Long) {
        while (true) {
            val due = timers.filter { it.first <= time }.minByOrNull { it.first } ?: break
            timers -= due
            clock = maxOf(clock, due.first)
            due.second()
        }
        clock = time
    }

    @Test fun nothingIsLoadedUntilItIsUsed() = assertTrue(loads.isEmpty() && timers.isEmpty())

    @Test fun itIsReleasedAfterFiveIdleMinutesAndLoadedAgainWhenNeeded() {
        assertEquals(1L, big.use { it })
        passTo(299_999); assertTrue(freed.isEmpty())
        passTo(300_000); assertEquals(listOf(1L), freed)
        assertEquals(2L, big.use { it })
        assertEquals(listOf(1L, 2L), loads)
    }

    @Test fun everyUseStartsTheWaitAgainWithOneTimer() {
        big.use { }
        passTo(200_000); big.use { }; big.use { }
        assertEquals(1, timers.size)
        passTo(499_999); assertTrue(freed.isEmpty())
        passTo(500_000); assertEquals(listOf(1L), freed)
        assertEquals(1, loads.size)
        assertTrue(timers.isEmpty())  // nothing keeps ticking while it is not loaded
    }

    @Test fun theWaitStartsWhenTheWorkEndsAndAlsoAfterAnError() {
        try { big.use { clock = 100_000; throw IllegalStateException() } } catch (_: IllegalStateException) { }
        passTo(399_999); assertTrue(freed.isEmpty())
        passTo(400_000); assertEquals(listOf(1L), freed)
    }

    @Test fun aFailedLoadIsTriedAgainNextTime() {
        var works = false
        val flaky = OnDemand(1, load = { if (works) 7L else 0L }, free = { }, later = { _, _ -> }, now = { 0L })
        assertNull(flaky.use { it })
        works = true
        assertEquals(7L, flaky.use { it })
    }

    @Test fun itIsNeverFreedWhileInUse() {
        val inside = CountDownLatch(1); val go = CountDownLatch(1)
        big.use { }
        val check = timers.removeAt(0).second
        val user = thread { big.use { inside.countDown(); go.await(5, TimeUnit.SECONDS) } }
        assertTrue(inside.await(5, TimeUnit.SECONDS))
        clock = 10_000_000
        val timer = thread { check() }
        timer.join(200)
        assertTrue("the release waits for the work", timer.isAlive && freed.isEmpty())
        go.countDown(); user.join(5_000); timer.join(5_000)
        assertFalse(timer.isAlive)
        assertTrue("used a moment ago: kept", freed.isEmpty())
    }
}
