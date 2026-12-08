package com.jarvis.local.companion.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.os.SystemClock
import android.view.MotionEvent
import android.view.View
import android.view.accessibility.AccessibilityNodeInfo
import android.view.animation.LinearInterpolator
import com.jarvis.local.Branding
import kotlin.math.max
import kotlin.math.min

/**
 * The collapsed orb: a small non-focusable view. It draws the Iris eye (soft dark disc, almond lids, ring iris in the
 * accent colour, pupil with a highlight) for the real state (the pure picture is [EyePoser]), an unread badge, and
 * classifies touches with [GestureClassifier]. It animates only while [animation] asks for motion AND the view is
 * actually visible; hidden, reduced-motion, "off", error, paused and offline all mean no running animator at all.
 *
 * Battery: the idle blink is NOT a looping animator. A [BlinkScheduler] picks the next blink 4 to 7 s away, one
 * postDelayed waits for it (the CPU sleeps), a ~250 ms ValueAnimator draws the blink, and the cycle repeats. Only
 * thinking, working and "needs your OK" keep a frame loop, and only while those states last; listening and speaking
 * redraw on each level update, with no loop of their own.
 */
class OrbView(context: Context, private val callbacks: Callbacks) : View(context) {
    interface Callbacks {
        fun onGesture(event: GestureEvent)
        fun onAccessibilityAction(action: OrbAction)
        fun dockedEdge(): Edge
        fun accessibleActions(): List<Pair<OrbAction, String>>
    }

    private val density = resources.displayMetrics.density
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private fun newClassifier(doubleTap: Boolean) = GestureClassifier(GestureConfig(
        touchSlopPx = 8f * density, swipeMinPx = 36f * density, swipeMinVelocity = 700f * density,
        doubleTapEnabled = doubleTap))
    private var classifier = newClassifier(true)

    private var state = OrbState.IDLE
    private var accent = 0xFF22D3EE.toInt()
    private var amoled = false
    private var unread = 0
    private var levelNow = 0f
    private var phase = 0f
    private var blinkFactor = 1f
    private var blinkDouble = false
    private var blinkAnimator: ValueAnimator? = null
    private val blinkScheduler = BlinkScheduler(SystemClock.elapsedRealtimeNanos())
    private val lidPath = Path()
    private val eyeClip = Path()
    private var animation = OrbAnimation(OrbMotion.NONE, 0, 0f)
    private var animator: ValueAnimator? = null
    private var name = Branding.ASSISTANT
    private var classifierDoubleTap = true
    private val startBlink = Runnable { runBlink() }
    private val deadline = Runnable { dispatch(classifier.onTime(SystemClock.uptimeMillis())); armDeadline() }

    init {
        isClickable = true
        isFocusable = false                       // never takes key focus
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
        accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE   // state changes are announced by the system
        accessibilityDelegate = object : AccessibilityDelegate() {
            override fun onInitializeAccessibilityNodeInfo(host: View, info: AccessibilityNodeInfo) {
                super.onInitializeAccessibilityNodeInfo(host, info)
                info.className = "android.widget.Button"
                // Every gesture has an action a screen-reader user can pick from the actions menu.
                callbacks.accessibleActions().forEachIndexed { i, (_, label) ->
                    info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_BASE + i, label))
                }
            }

            override fun performAccessibilityAction(host: View, action: Int, args: android.os.Bundle?): Boolean {
                val i = action - ACTION_BASE
                val list = callbacks.accessibleActions()
                if (i in list.indices) { callbacks.onAccessibilityAction(list[i].first); return true }
                return super.performAccessibilityAction(host, action, args)
            }
        }
        refreshDescription()
    }

    fun configure(name: String, accent: Int, amoled: Boolean, doubleTapUsed: Boolean) {
        this.name = name; this.accent = accent; this.amoled = amoled; 
        if (doubleTapUsed != (this.classifierDoubleTap)) { classifierDoubleTap = doubleTapUsed; classifier = newClassifier(doubleTapUsed) }
        refreshDescription(); invalidate()
    }

    fun setState(state: OrbState, animation: OrbAnimation) {
        val changed = this.state != state
        this.state = state
        applyAnimation(animation)
        if (changed) refreshDescription()
        invalidate()
    }

    fun setUnread(count: Int) {
        if (count == unread) return
        unread = count
        refreshDescription(); invalidate()
    }

    fun setLevel(level: Float) {
        levelNow = level
        if (animation.motion == OrbMotion.WAVE) invalidate()
    }

    /** Only the animation the policy allows; stopping releases the animator and the blink timer at once. */
    fun applyAnimation(next: OrbAnimation) {
        val before = animation
        animation = next
        if (!next.moving || !isShown) { stopAnimator(); return }
        if (!next.continuous) { animator?.cancel(); animator = null; phase = 0f }
        else if (animator == null || before.periodMs != next.periodMs) {
            animator?.cancel()
            animator = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = max(600L, next.periodMs); repeatCount = ValueAnimator.INFINITE
                interpolator = LinearInterpolator()
                addUpdateListener { phase = it.animatedValue as Float; invalidate() }
                start()
            }
        }
        if (next.blinks) { if (blinkAnimator == null && !blinkPending) scheduleBlink() } else stopBlink()
    }

    private var blinkPending = false

    private fun scheduleBlink() {
        val plan = blinkScheduler.next()
        blinkDouble = plan.double
        blinkPending = true
        postDelayed(startBlink, plan.delayMs)
    }

    private fun runBlink() {
        blinkPending = false
        if (!animation.blinks || !isShown) return
        blinkAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = EyeBlink.totalMs(blinkDouble); interpolator = LinearInterpolator()
            addUpdateListener { blinkFactor = EyeBlink.factor((it.animatedFraction * EyeBlink.totalMs(blinkDouble)).toLong(), blinkDouble); invalidate() }
            addListener(object : android.animation.AnimatorListenerAdapter() {
                var cancelled = false
                override fun onAnimationCancel(a: android.animation.Animator) { cancelled = true }
                override fun onAnimationEnd(a: android.animation.Animator) {
                    blinkFactor = 1f; blinkAnimator = null; invalidate()
                    if (!cancelled && animation.blinks && isShown) scheduleBlink()
                }
            })
            start()
        }
    }

    private fun stopBlink() {
        removeCallbacks(startBlink); blinkPending = false
        blinkAnimator?.let { blinkAnimator = null; it.cancel() }
        blinkFactor = 1f
    }

    /** One short attention nudge (a new update), skipped when motion is reduced. */
    fun nudge(allowed: Boolean) {
        if (!allowed || !isShown) return
        animate().scaleX(1.15f).scaleY(1.15f).setDuration(160).withEndAction {
            animate().scaleX(1f).scaleY(1f).setDuration(160).start()
        }.start()
    }

    fun release() {
        stopAnimator()
        removeCallbacks(deadline)
        animate().cancel()
    }

    private fun stopAnimator() { animator?.cancel(); animator = null; phase = 0f; stopBlink() }

    override fun onVisibilityAggregated(isVisible: Boolean) {
        super.onVisibilityAggregated(isVisible)
        if (!isVisible) stopAnimator() else applyAnimation(animation)
    }

    /** The display turned off: no timers or frames until it is on again (an overlay gets no visibility callback for it). */
    override fun onScreenStateChanged(screenState: Int) {
        super.onScreenStateChanged(screenState)
        if (screenState == SCREEN_STATE_OFF) stopAnimator() else applyAnimation(animation)
    }

    override fun onDetachedFromWindow() { release(); super.onDetachedFromWindow() }

    private fun refreshDescription() {
        val unreadText = when (unread) { 0 -> ""; 1 -> ". 1 unread update"; else -> ". $unread unread updates" }
        contentDescription = "$name, ${state.label}$unreadText. Double tap to open the shortcut menu."
    }

    // ------------------------------------------------------------------ touch

    override fun onTouchEvent(e: MotionEvent): Boolean {
        val t = e.eventTime
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                dispatch(classifier.onDown(t, e.rawX, e.rawY, badge = hitsBadge(e.x, e.y), docked = callbacks.dockedEdge()))
            }
            MotionEvent.ACTION_MOVE -> dispatch(classifier.onMove(t, e.rawX, e.rawY))
            MotionEvent.ACTION_UP -> {
                dispatch(classifier.onUp(t, e.rawX, e.rawY))
            }
            MotionEvent.ACTION_CANCEL -> dispatch(classifier.onCancel())
        }
        armDeadline()
        return true
    }

    /** A TalkBack double-tap arrives as a click: it opens the shortcut menu (the Tap assignment's safe default). */
    override fun performClick(): Boolean {
        callbacks.onAccessibilityAction(OrbAction.OPEN_PANEL)
        return true
    }

    private fun hitsBadge(x: Float, y: Float): Boolean {
        if (unread <= 0) return false
        val r = badgeRadius() * 1.4f
        return (x - badgeCx()) * (x - badgeCx()) + (y - badgeCy()) * (y - badgeCy()) <= r * r
    }

    private fun armDeadline() {
        removeCallbacks(deadline)
        val next = classifier.nextDeadline() ?: return
        postDelayed(deadline, max(0L, next - SystemClock.uptimeMillis()))
    }

    private fun dispatch(events: List<GestureEvent>) = events.forEach(callbacks::onGesture)

    // ------------------------------------------------------------------ drawing

    private fun badgeRadius() = min(width, height) * 0.2f
    private fun badgeCx() = width - badgeRadius() - 1f
    private fun badgeCy() = badgeRadius() + 1f

    // The icon's own geometry (brand/iris/iris-mark.svg, 512 x 512), drawn with the same paths and gradients.
    private val almond = Path().apply {
        moveTo(36f, 256f); cubicTo(108f, 124f, 200f, 100f, 256f, 100f); cubicTo(312f, 100f, 404f, 124f, 476f, 256f)
        cubicTo(404f, 388f, 312f, 412f, 256f, 412f); cubicTo(200f, 412f, 108f, 388f, 36f, 256f); close()
    }
    private val blades = Path().apply {
        moveTo(256f, 138f); cubicTo(296f, 156f, 316f, 196f, 304f, 228f)
        moveTo(358f, 197f); cubicTo(362f, 241f, 338f, 278f, 304f, 284f)
        moveTo(358f, 315f); cubicTo(322f, 340f, 278f, 338f, 256f, 312f)
        moveTo(256f, 374f); cubicTo(216f, 356f, 196f, 316f, 208f, 284f)
        moveTo(154f, 315f); cubicTo(150f, 271f, 174f, 234f, 208f, 228f)
        moveTo(154f, 197f); cubicTo(190f, 172f, 234f, 174f, 256f, 200f)
    }
    private val closedLine = Path().apply { moveTo(36f, 256f); lineTo(476f, 256f) }
    private val eyeShader = android.graphics.LinearGradient(28f, 256f, 484f, 256f,
        intArrayOf(0xFF22D3EE.toInt(), 0xFF818CF8.toInt(), 0xFFC084FC.toInt()), floatArrayOf(0f, 0.52f, 1f), android.graphics.Shader.TileMode.CLAMP)
    private val bladeShader = android.graphics.LinearGradient(140f, 140f, 372f, 372f,
        0xFF818CF8.toInt(), 0xFFC084FC.toInt(), android.graphics.Shader.TileMode.CLAMP)
    private val ambientShader = android.graphics.RadialGradient(256f, 256f, 148f,
        intArrayOf(0x5222D3EE, 0x1422D3EE, 0x0022D3EE), floatArrayOf(0f, 0.55f, 1f), android.graphics.Shader.TileMode.CLAMP)

    private fun stroke(canvas: Canvas, path: Path, width: Float, shader: android.graphics.Shader?, color: Int, alpha: Int) {
        paint.style = Paint.Style.STROKE; paint.strokeWidth = width
        paint.strokeCap = Paint.Cap.ROUND; paint.strokeJoin = Paint.Join.ROUND
        paint.shader = shader; paint.color = color; paint.alpha = alpha
        canvas.drawPath(path, paint)
        paint.shader = null
    }

    private fun circle(canvas: Canvas, r: Float, width: Float, shader: android.graphics.Shader?, color: Int, alpha: Int) {
        paint.style = Paint.Style.STROKE; paint.strokeWidth = width
        paint.shader = shader; paint.color = color; paint.alpha = alpha
        canvas.drawCircle(256f, 256f, r, paint)
        paint.shader = null
    }

    /** The outline colour for the states that must not look like a calm eye (null = the icon's gradient). */
    private fun outlineOverride(): Int? = when (state) {
        OrbState.WAITING_APPROVAL -> 0xFFF5B942.toInt()
        OrbState.ERROR -> 0xFFFF6B6B.toInt()
        OrbState.DISCONNECTED, OrbState.SILENT -> 0xFF87929A.toInt()
        else -> null
    }

    override fun onDraw(canvas: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val r = min(width, height) / 2f * 0.82f
        val pose = EyePoser.pose(state, animation, blinkFactor, phase, levelNow)
        val over = outlineOverride()
        val a = if (EyePoser.sleeping(state)) 140 else 255

        // The dark disc behind the eye (the icon's near-black navy, or pure black on AMOLED).
        paint.style = Paint.Style.FILL; paint.shader = null
        paint.color = if (amoled) 0xFF000000.toInt() else 0xF50A1322.toInt()
        canvas.drawCircle(cx, cy, r, paint)

        val s = r * 0.93f / 229f                                 // the almond (458 units wide) fits inside the disc
        val thick = max(1f, 1.3f * density / (10f * s))          // keep the thin strokes legible on a small orb
        val squash = pose.openness * pose.widen
        canvas.save()
        canvas.translate(cx, cy); canvas.scale(s, s); canvas.translate(-256f, -256f)
        if (squash < 0.06f) {
            // Closed: the almond flattens to one line.
            stroke(canvas, closedLine, 18f * thick, if (over == null) eyeShader else null, over ?: 0, a)
        } else {
            // The lids close by squashing the whole eye vertically about its centre line.
            canvas.translate(256f, 256f); canvas.scale(1f, squash); canvas.translate(-256f, -256f)
            paint.style = Paint.Style.FILL; paint.shader = ambientShader; paint.alpha = (255 * pose.ringGlow).toInt().coerceIn(0, 255)
            canvas.drawCircle(256f, 256f, 148f, paint); paint.shader = null
            stroke(canvas, almond, 18f * thick, if (over == null) eyeShader else null, over ?: 0, a)
            val bs = if (over == null) bladeShader else null
            val ringAlpha = (a * (0.55f + 0.45f * pose.ringGlow)).toInt().coerceIn(0, 255)
            circle(canvas, 118f, 10f * thick, bs, over ?: 0, (ringAlpha * 0.9f).toInt())
            circle(canvas, 68f, 8f * thick, bs, over ?: 0, (ringAlpha * 0.75f).toInt())
            canvas.save()
            canvas.rotate(pose.bladeDeg, 256f, 256f)
            stroke(canvas, blades, 10f * thick, bs, over ?: 0, ringAlpha)
            canvas.restore()
            // Pupil: the accent (cyan) ring and dot with a soft glow, looking around and breathing with the level.
            canvas.save()
            canvas.translate(pose.pupilX * 26f, pose.pupilY * 16f)
            canvas.translate(256f, 256f); canvas.scale(pose.pupilScale, pose.pupilScale); canvas.translate(-256f, -256f)
            val rgb = accent and 0xFFFFFF
            val glow = android.graphics.RadialGradient(256f, 256f, 78f,
                intArrayOf(rgb or ((90 * pose.ringGlow).toInt().coerceIn(0, 255) shl 24), rgb),
                floatArrayOf(0f, 1f), android.graphics.Shader.TileMode.CLAMP)
            paint.style = Paint.Style.FILL; paint.shader = glow; paint.alpha = 255
            canvas.drawCircle(256f, 256f, 78f, paint); paint.shader = null
            circle(canvas, 46f, 12f * thick, null, accent, a)
            paint.style = Paint.Style.FILL; paint.color = accent; paint.alpha = a
            canvas.drawCircle(256f, 256f, 18f, paint)
            canvas.restore()
        }
        canvas.restore()

        val mark = over ?: accent
        if (state == OrbState.DISCONNECTED) {   // the PC is not reachable: a small slash under the sleeping eye
            paint.color = mark; paint.style = Paint.Style.STROKE; paint.strokeWidth = r * 0.1f; paint.strokeCap = Paint.Cap.ROUND
            canvas.drawLine(cx - r * 0.25f, cy + r * 0.62f, cx + r * 0.25f, cy + r * 0.34f, paint)
        } else if (state == OrbState.SILENT) {  // not listening: a small dot under the closed eye
            paint.style = Paint.Style.FILL; paint.color = mark; canvas.drawCircle(cx, cy + r * 0.45f, r * 0.07f, paint)
        }
        paint.style = Paint.Style.FILL
        if (unread > 0) {
            val br = badgeRadius()
            paint.color = 0xFFF5B942.toInt()
            canvas.drawCircle(badgeCx(), badgeCy(), br, paint)
            paint.color = 0xFF04202F.toInt(); paint.textAlign = Paint.Align.CENTER; paint.textSize = br * 1.25f
            paint.isFakeBoldText = true
            canvas.drawText(if (unread > 9) "9+" else unread.toString(), badgeCx(), badgeCy() + br * 0.42f, paint)
            paint.isFakeBoldText = false
        }
    }

    private companion object { const val ACTION_BASE = 0x7F0B1000 }
}
