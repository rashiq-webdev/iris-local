package com.jarvis.local.companion.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.os.SystemClock
import android.view.MotionEvent
import android.view.View
import android.view.accessibility.AccessibilityNodeInfo
import android.view.animation.LinearInterpolator
import com.jarvis.local.Branding
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * The collapsed orb: a small non-focusable view. It draws the Jarvis core (soft disc, ring, dot) tinted by the real
 * state, an unread badge, and classifies touches with [GestureClassifier]. It animates only while [animation] asks for
 * motion AND the view is actually visible; idle, hidden, reduced-motion and "off" all mean no running animator.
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
    private val rect = RectF()
    private fun newClassifier(doubleTap: Boolean) = GestureClassifier(GestureConfig(
        touchSlopPx = 8f * density, swipeMinPx = 36f * density, swipeMinVelocity = 700f * density,
        doubleTapEnabled = doubleTap))
    private var classifier = newClassifier(true)

    private var state = OrbState.IDLE
    private var accent = 0xFF38BDF8.toInt()
    private var amoled = false
    private var unread = 0
    private var levelNow = 0f
    private var phase = 0f
    private var animation = OrbAnimation(OrbMotion.NONE, 0, 0f)
    private var animator: ValueAnimator? = null
    private var name = Branding.ASSISTANT
    private var classifierDoubleTap = true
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

    /** Only the animation the policy allows; stopping releases the animator at once. */
    fun applyAnimation(next: OrbAnimation) {
        animation = next
        if (next.motion == OrbMotion.NONE || !isShown) { stopAnimator(); return }
        if (animator == null) {
            animator = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = max(600L, animation.periodMs.coerceAtLeast(600)); repeatCount = ValueAnimator.INFINITE
                interpolator = LinearInterpolator()
                addUpdateListener { phase = it.animatedValue as Float; invalidate() }
                start()
            }
        }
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

    private fun stopAnimator() { animator?.cancel(); animator = null; phase = 0f }

    override fun onVisibilityAggregated(isVisible: Boolean) {
        super.onVisibilityAggregated(isVisible)
        if (!isVisible) stopAnimator() else applyAnimation(animation)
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

    override fun onDraw(canvas: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        var r = min(width, height) / 2f * 0.82f
        val motion = animation.motion
        val wave = if (motion == OrbMotion.WAVE) levelNow * animation.amplitude * 2f else 0f
        val breathe = if (motion == OrbMotion.BREATHE) animation.amplitude * (0.5f + 0.5f * sin(phase * 2f * Math.PI.toFloat())) else 0f
        r *= 1f + wave + breathe

        val ring = ringColor()
        paint.style = Paint.Style.FILL
        paint.color = if (amoled) 0xFF000000.toInt() else 0xF5121A2B.toInt()
        canvas.drawCircle(cx, cy, r, paint)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = r * 0.14f
        paint.color = ring
        if (motion == OrbMotion.SPIN) {
            paint.alpha = 70; canvas.drawCircle(cx, cy, r * 0.78f, paint); paint.color = ring
            rect.set(cx - r * 0.78f, cy - r * 0.78f, cx + r * 0.78f, cy + r * 0.78f)
            canvas.drawArc(rect, phase * 360f, 100f, false, paint)
        } else canvas.drawCircle(cx, cy, r * 0.78f, paint)
        paint.style = Paint.Style.FILL
        when (state) {
            OrbState.SILENT -> { paint.color = ring; canvas.drawRect(cx - r * 0.22f, cy - r * 0.06f, cx + r * 0.22f, cy + r * 0.06f, paint) }
            OrbState.COMPLETED -> { paint.color = ring; canvas.drawCircle(cx, cy, r * 0.34f, paint) }
            OrbState.ERROR, OrbState.WAITING_APPROVAL -> {
                paint.color = ring
                canvas.drawRect(cx - r * 0.07f, cy - r * 0.34f, cx + r * 0.07f, cy + r * 0.08f, paint)
                canvas.drawCircle(cx, cy + r * 0.26f, r * 0.08f, paint)
            }
            else -> { paint.color = ring; canvas.drawCircle(cx, cy, r * 0.30f, paint) }
        }
        if (state == OrbState.DISCONNECTED) {   // a diagonal slash: the PC is not reachable
            paint.color = ring; paint.style = Paint.Style.STROKE; paint.strokeWidth = r * 0.12f
            canvas.drawLine(cx - r * 0.5f, cy + r * 0.5f, cx + r * 0.5f, cy - r * 0.5f, paint)
        }
        if (unread > 0) {
            val br = badgeRadius()
            paint.style = Paint.Style.FILL; paint.color = 0xFFF5B942.toInt()
            canvas.drawCircle(badgeCx(), badgeCy(), br, paint)
            paint.color = 0xFF04202F.toInt(); paint.textAlign = Paint.Align.CENTER; paint.textSize = br * 1.25f
            paint.isFakeBoldText = true
            canvas.drawText(if (unread > 9) "9+" else unread.toString(), badgeCx(), badgeCy() + br * 0.42f, paint)
            paint.isFakeBoldText = false
        }
    }

    private fun ringColor(): Int = when (state) {
        OrbState.WAITING_APPROVAL -> 0xFFF5B942.toInt()
        OrbState.COMPLETED -> 0xFF52E87C.toInt()
        OrbState.ERROR -> 0xFFFF6B6B.toInt()
        OrbState.DISCONNECTED, OrbState.SILENT -> 0x9987929A.toInt()   // dimmed
        else -> accent
    }

    private companion object { const val ACTION_BASE = 0x7F0B1000 }
}
