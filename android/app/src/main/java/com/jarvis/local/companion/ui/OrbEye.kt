package com.jarvis.local.companion.ui

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import kotlin.random.Random

/**
 * The Companion eye, as pure math (no Android classes) so every state and every blink is unit-testable on the JVM.
 * OrbView only turns an [EyePose] into Canvas paths.
 *
 * Battery decision (docs/branding/COMPANION_EYE.md): an idle eye must not keep a 60 fps animator alive. The blink is
 * therefore event-driven: [BlinkScheduler] says when the next blink starts (4 to 7 s away, now and then a double blink),
 * the view sleeps in between (one postDelayed, the CPU is idle), runs a ~250 ms ValueAnimator for the blink, and goes
 * back to sleep. Only thinking, working and "needs your OK" keep a frame loop, and only while they last.
 */
data class EyePose(
    /** Eyelid opening: 0 = shut (sleeping line), 1 = wide open. Always within [0, 1]. */
    val openness: Float,
    /** Where the iris looks, as a fraction of its travel: -1 = far left/up, 1 = far right/down. Within [-1, 1]. */
    val pupilX: Float = 0f,
    val pupilY: Float = 0f,
    /** Pupil size relative to calm (1). Within [0.6, 1.5]. */
    val pupilScale: Float = 1f,
    /** How bright the iris ring is: 0.35 dim .. 1 full. */
    val ringGlow: Float = 0.8f,
    /** The eye is drawn this much taller than the icon (listening / approval open a bit wider). Within [1, 1.1]. */
    val widen: Float = 1f,
    /** Rotation of the six aperture blades in degrees (thinking turns them a few degrees). Within [-8, 8]. */
    val bladeDeg: Float = 0f,
)

/** One scheduled blink: start it [delayMs] from now; [double] = two quick blinks in a row. */
data class BlinkPlan(val delayMs: Long, val double: Boolean)

/** Chooses the blink moments. Seeded so tests can replay it; the view seeds it from the clock. */
class BlinkScheduler(seed: Long) {
    private val random = Random(seed)

    fun next(): BlinkPlan = BlinkPlan(
        delayMs = MIN_DELAY_MS + random.nextLong(MAX_DELAY_MS - MIN_DELAY_MS + 1),
        double = random.nextFloat() < DOUBLE_CHANCE,
    )

    companion object {
        const val MIN_DELAY_MS = 4_000L
        const val MAX_DELAY_MS = 7_000L
        const val DOUBLE_CHANCE = 0.15f
    }
}

object EyeBlink {
    /** One blink: a quick close then a slightly slower open. */
    const val SINGLE_MS = 250L
    const val DOUBLE_GAP_MS = 90L

    fun totalMs(double: Boolean): Long = if (double) SINGLE_MS * 2 + DOUBLE_GAP_MS else SINGLE_MS

    /** Eyelid factor in [0, 1] [elapsedMs] after a blink started: 1 = no effect (open), 0 = fully shut. */
    fun factor(elapsedMs: Long, double: Boolean): Float {
        if (elapsedMs < 0 || elapsedMs >= totalMs(double)) return 1f
        val t = if (elapsedMs < SINGLE_MS) elapsedMs
        else if (double && elapsedMs >= SINGLE_MS + DOUBLE_GAP_MS) elapsedMs - SINGLE_MS - DOUBLE_GAP_MS
        else return 1f                                                  // the gap between two blinks of a double blink
        val p = t.toFloat() / SINGLE_MS
        return if (p < CLOSE_FRACTION) 1f - smooth(p / CLOSE_FRACTION) else smooth((p - CLOSE_FRACTION) / (1f - CLOSE_FRACTION))
    }

    private const val CLOSE_FRACTION = 0.4f
    private fun smooth(x: Float) = x * x * (3f - 2f * x)
}

object EyePoser {
    /** True for the states where the eye is shut (asleep): paused / not listening and the PC not reachable. */
    fun sleeping(state: OrbState) = state == OrbState.SILENT || state == OrbState.DISCONNECTED

    /** The resting eyelid opening of a state, with no motion at all (this is also the reduced-motion picture). */
    fun restingOpenness(state: OrbState): Float = when (state) {
        OrbState.SILENT, OrbState.DISCONNECTED -> 0f          // sleeping eye
        OrbState.ERROR -> 0.5f                                // half-lowered lid: something is wrong
        else -> 1f                                            // the icon's eye, exactly
    }

    /** Listening and "needs your OK" open the eye a little wider than the icon. */
    fun restingWiden(state: OrbState): Float = when (state) {
        OrbState.LISTENING -> 1.08f
        OrbState.WAITING_APPROVAL -> 1.05f
        else -> 1f
    }

    private fun restingGlow(state: OrbState): Float = when (state) {
        OrbState.LISTENING -> 1f
        OrbState.WAITING_APPROVAL, OrbState.SPEAKING -> 0.9f
        OrbState.SILENT, OrbState.DISCONNECTED -> 0.4f
        OrbState.ERROR -> 0.85f
        else -> 0.7f
    }

    /**
     * The eye at one instant.
     * @param animation what OrbAnimation asked for; [OrbMotion.NONE] gives the static open (or sleeping) eye.
     * @param blinkFactor [EyeBlink.factor] of the running blink (1 when none).
     * @param phase 0..1 position in the animation period for continuous motions (glance, circle, ring pulse).
     * @param level 0..1 mic / voice level for listening and speaking.
     */
    fun pose(state: OrbState, animation: OrbAnimation, blinkFactor: Float, phase: Float, level: Float): EyePose {
        val rest = restingOpenness(state)
        val glow = restingGlow(state)
        val widen = restingWiden(state)
        if (!animation.moving || sleeping(state)) return EyePose(rest, ringGlow = glow, widen = widen)
        val bf = if (animation.blinks) blinkFactor.coerceIn(0f, 1f) else 1f
        val lv = level.coerceIn(0f, 1f)
        val amp = animation.amplitude.coerceAtLeast(0f)
        val ph = phase * 2f * PI.toFloat()
        val openness = (rest * bf).coerceIn(0f, 1f)
        return when (animation.motion) {
            // Pupil swells with the voice; ring brightens while listening.
            OrbMotion.WAVE -> EyePose(openness, pupilScale = (1f + lv * amp * 3f).coerceIn(0.6f, 1.5f),
                ringGlow = (glow * (0.8f + 0.2f * lv)).coerceIn(0f, 1f), widen = widen)
            OrbMotion.GLANCE -> EyePose(openness, pupilX = (sin(ph) * amp).coerceIn(-1f, 1f), ringGlow = glow, widen = widen,
                bladeDeg = (sin(ph) * amp * 8f).coerceIn(-8f, 8f))
            OrbMotion.SPIN -> EyePose(openness, pupilX = (cos(ph) * amp).coerceIn(-1f, 1f),
                pupilY = (sin(ph) * amp).coerceIn(-1f, 1f), ringGlow = glow, widen = widen)
            OrbMotion.BREATHE -> EyePose(openness, ringGlow = (0.55f + 0.45f * (0.5f + 0.5f * sin(ph))).coerceIn(0f, 1f), widen = widen)
            OrbMotion.PULSE -> EyePose(openness, pupilScale = (1f + amp * 2.5f * (0.5f + 0.5f * sin(ph))).coerceIn(0.6f, 1.5f),
                ringGlow = (glow * (0.75f + 0.25f * sin(ph))).coerceIn(0f, 1f), widen = widen)
            else -> EyePose(openness, ringGlow = glow, widen = widen)   // NONE with blink: calm eye, only the lid moves
        }
    }
}
