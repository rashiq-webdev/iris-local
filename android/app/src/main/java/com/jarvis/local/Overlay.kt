package com.jarvis.local

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.SweepGradient
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.view.animation.OvershootInterpolator
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.PI
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * A Gemini-style card over whatever app is on screen: what you asked, what Jarvis is doing, and its answer.
 * Animated: a glowing edge that circles the card, a breathing orb, sound bars that follow the voice, and text that
 * fades in. ✕ closes it (onClosed); Stop (while thinking or speaking) silences Jarvis but keeps the answer (onStop).
 * Needs "Display over other apps"; without it nothing is shown. All calls are safe from any thread.
 */
class Overlay(
    private val context: Context,
    private val onClosed: () -> Unit = {},
    private val onStop: () -> Unit = {},
) {
    private val main = Handler(Looper.getMainLooper())
    private val windows = context.getSystemService(WindowManager::class.java)
    private var root: View? = null
    private lateinit var youText: TextView
    private lateinit var statusText: TextView
    private lateinit var replyText: TextView
    private lateinit var orb: View
    private lateinit var bars: WaveBars
    private lateinit var stopButton: TextView
    private lateinit var approvalBox: LinearLayout
    private lateinit var approvalText: TextView
    private var approvalAnswer: ((Boolean) -> Unit)? = null
    private lateinit var glow: GlowDrawable
    private val animators = mutableListOf<ValueAnimator>()
    private var working = false
    private var speaking = false
    private var dismissed = false  // ✕ tapped: stay closed until the next "Hey Jarvis" (fresh = true)
    private val hideTask = Runnable { removeNow() }

    val visible get() = root != null

    fun allowed() = Settings.canDrawOverlays(context)

    /**
     * Update the card (creating it if needed). `null` leaves a line as it is; "" hides it.
     * working: listening or thinking (orb and edge busy, Stop shown). hideAfterMs > 0 closes it after that long
     * unless something new is shown first.
     */
    fun show(you: String? = null, status: String? = null, reply: String? = null, working: Boolean = true,
             hideAfterMs: Long = 0, fresh: Boolean = false) {
        com.jarvis.local.companion.ui.CompanionSignalHub.shared.onShow(you, status, reply, working)  // the optional orb mirrors the card's state
        main.post {
            if (fresh) dismissed = false
            if (dismissed) return@post
            if (!allowed()) { android.util.Log.w("JarvisWake", "card: display over other apps is off"); return@post }
            if (root == null && !create()) return@post
            you?.let { set(youText, it) }
            status?.let { set(statusText, it) }
            reply?.let { set(replyText, it) }
            this.working = working
            refreshState()
            main.removeCallbacks(hideTask)
            if (hideAfterMs > 0) main.postDelayed(hideTask, hideAfterMs)
        }
    }

    /**
     * Jarvis needs your OK for an action (the same approval as in the app): shows what it wants to do with Allow and
     * Deny buttons; `onAnswer` gets the tap. summary = null removes the question (answered or expired elsewhere).
     */
    fun approval(summary: String?, onAnswer: (Boolean) -> Unit = {}) {
        // One shared, answer-once wrapper: the card's buttons and the optional orb answer the same question at most once.
        val answer = com.jarvis.local.companion.ui.CompanionSignalHub.shared.onApproval(summary, onAnswer) {
            main.post { approvalAnswer = null; if (root != null) approvalBox.visibility = View.GONE }
        }
        main.post {
            if (summary == null) {
                approvalAnswer = null
                if (root != null) approvalBox.visibility = View.GONE
                return@post
            }
            dismissed = false  // a question always shows, even after ✕
            if (!allowed() || (root == null && !create())) return@post
            approvalAnswer = answer
            approvalText.text = summary
            if (approvalBox.visibility != View.VISIBLE) {
                approvalBox.visibility = View.VISIBLE
                approvalBox.alpha = 0f; approvalBox.translationY = dp(8f).toFloat()
                approvalBox.animate().alpha(1f).translationY(0f).setDuration(240).setInterpolator(DecelerateInterpolator()).start()
            }
            main.removeCallbacks(hideTask)  // stays until answered
        }
    }

    private fun answerApproval(allow: Boolean) {
        val answer = approvalAnswer ?: return
        approvalAnswer = null
        approvalBox.visibility = View.GONE
        answer(allow)
    }

    /** Jarvis is speaking: the bars move with the voice and Stop is shown. */
    fun speaking(on: Boolean) {
        com.jarvis.local.companion.ui.CompanionSignalHub.shared.onSpeaking(on)
        main.post { speaking = on; if (root != null) refreshState() }
    }

    /** Microphone loudness (0..1) while the user talks: the bars follow it. */
    fun level(value: Float) {
        com.jarvis.local.companion.ui.CompanionSignalHub.shared.onLevel(value)
        main.post { if (root != null) bars.input = value }
    }

    fun hide(afterMs: Long = 0) {
        main.post {
            main.removeCallbacks(hideTask)
            if (afterMs > 0) main.postDelayed(hideTask, afterMs) else removeNow()
        }
    }

    private fun refreshState() {
        val busy = working || speaking
        stopButton.visibility = if (busy) View.VISIBLE else View.GONE
        bars.mode = when { speaking -> WaveBars.SPEAKING; working -> WaveBars.LISTENING; else -> WaveBars.IDLE }
        glow.busy = busy
    }

    private fun set(view: TextView, text: String) {
        if (view.text.toString() == text) return
        view.text = text
        view.visibility = if (text.isBlank()) View.GONE else View.VISIBLE
        if (text.isNotBlank()) {  // new text fades and slides in
            view.alpha = 0f; view.translationY = dp(6f).toFloat()
            view.animate().alpha(1f).translationY(0f).setDuration(220).setInterpolator(DecelerateInterpolator()).start()
        }
    }

    private fun dp(value: Float) =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value, context.resources.displayMetrics).toInt()

    private fun create(): Boolean {
        // The Stitch look (2026-12-02): navy card, hairline edge with a cyan light travelling round it, Inter.
        glow = GlowDrawable(dp(16f).toFloat(), dp(1.5f).toFloat())
        val card = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            background = glow
            setPadding(dp(20f), dp(16f), dp(20f), dp(18f))
            elevation = dp(14f).toFloat()
            // No tap-to-open: opening the window from the card and then swiping it away made ColorOS close Jarvis
            // completely, so it stopped listening (2026-11-25). ✕ and Stop are the card's only actions.
        }
        val header = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        orb = CoreView(context)  // the assistant core, as in the app
        header.addView(orb, LinearLayout.LayoutParams(dp(22f), dp(22f)))
        header.addView(TextView(context).apply {
            text = Branding.ASSISTANT; setTextColor(TEXT_MUTED); textSize = 14f; typeface = font(R.font.inter_semibold)
            setPadding(dp(10f), 0, dp(10f), 0)
        })
        bars = WaveBars(context)
        header.addView(bars, LinearLayout.LayoutParams(0, dp(22f), 1f))
        header.addView(TextView(context).apply {  // a full finger-sized target (48 dp): small taps missed it
            text = "✕"; setTextColor(TEXT_MUTED); textSize = 18f; gravity = Gravity.CENTER
            minWidth = dp(48f); minHeight = dp(48f)
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(CARD_HIGH) }
            setOnClickListener { dismissed = true; onClosed(); removeNow() }
        }, LinearLayout.LayoutParams(dp(48f), dp(48f)))
        card.addView(header)

        youText = TextView(context).apply {
            setTextColor(TEXT); textSize = 21f; setPadding(0, dp(12f), 0, 0); typeface = font(R.font.inter_semibold)
            maxLines = 4; ellipsize = TextUtils.TruncateAt.END
        }
        statusText = TextView(context).apply {
            setTextColor(CYAN_SOFT); textSize = 14f; setPadding(0, dp(10f), 0, 0); typeface = font(R.font.inter_medium)
            maxLines = 2; ellipsize = TextUtils.TruncateAt.END
        }
        replyText = TextView(context).apply {
            setTextColor(TEXT); textSize = 16f; setPadding(0, dp(12f), 0, 0); typeface = font(R.font.inter_regular)
            maxLines = 8; ellipsize = TextUtils.TruncateAt.END; setLineSpacing(dp(2f).toFloat(), 1f)
        }
        listOf(youText, statusText, replyText).forEach { it.visibility = View.GONE; card.addView(it) }

        // Approval: what Jarvis wants to do, then Deny / Allow (finger-sized).
        approvalBox = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL; visibility = View.GONE
            setPadding(dp(14f), dp(12f), dp(14f), dp(12f))
            background = GradientDrawable().apply {
                cornerRadius = dp(12f).toFloat(); setColor(AMBER_TINT); setStroke(dp(1f), AMBER)
            }
        }
        approvalBox.addView(TextView(context).apply {
            text = "${Branding.ASSISTANT} needs your OK"; setTextColor(AMBER); textSize = 13f; typeface = font(R.font.inter_semibold)
        })
        approvalText = TextView(context).apply {
            setTextColor(TEXT); textSize = 15f; setPadding(0, dp(6f), 0, dp(10f)); typeface = font(R.font.inter_regular)
            maxLines = 5; ellipsize = TextUtils.TruncateAt.END
        }
        approvalBox.addView(approvalText)
        val choices = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.END }
        fun choice(label: String, fill: Int, ink: Int, allow: Boolean) = TextView(context).apply {
            text = label; setTextColor(ink); textSize = 15f; typeface = font(R.font.inter_semibold)
            gravity = Gravity.CENTER; minHeight = dp(48f); minWidth = dp(104f)
            setPadding(dp(18f), 0, dp(18f), 0)
            background = GradientDrawable().apply {
                cornerRadius = dp(8f).toFloat(); setColor(fill); if (!allow) setStroke(dp(1f), LINE)
            }
            setOnClickListener { answerApproval(allow) }
        }
        choices.addView(choice("Deny", CARD_HIGH, TEXT, false))
        choices.addView(choice("Allow", CYAN, ON_CYAN, true),
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                .apply { leftMargin = dp(10f) })
        approvalBox.addView(choices)
        card.addView(approvalBox, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12f) })

        stopButton = TextView(context).apply {
            text = "■  Stop"; setTextColor(TEXT); textSize = 14f; typeface = font(R.font.inter_semibold)
            gravity = Gravity.CENTER
            setPadding(dp(20f), dp(9f), dp(20f), dp(9f))
            background = GradientDrawable().apply {
                cornerRadius = dp(8f).toFloat(); setColor(CARD_HIGH); setStroke(dp(1f), LINE)
            }
            visibility = View.GONE
            setOnClickListener { onStop() }
        }
        card.addView(stopButton, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(14f); gravity = Gravity.END })

        val frame = FrameLayout(context).apply { setPadding(dp(12f), 0, dp(12f), dp(28f)) }
        frame.addView(card, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT))

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT).apply { gravity = Gravity.BOTTOM }
        return try {
            windows.addView(frame, params)
            root = frame
            // Springy entrance: up from below, growing slightly into place.
            frame.translationY = dp(260f).toFloat(); frame.alpha = 0f; card.scaleX = 0.94f; card.scaleY = 0.94f
            frame.animate().translationY(0f).alpha(1f).setDuration(380).setInterpolator(OvershootInterpolator(0.8f)).start()
            card.animate().scaleX(1f).scaleY(1f).setDuration(380).setInterpolator(OvershootInterpolator(0.8f)).start()
            startAnimations()
            true
        } catch (error: Exception) {
            android.util.Log.e("JarvisWake", "card could not be shown", error)
            false  // permission withdrawn meanwhile
        }
    }

    private fun startAnimations() {
        // The glow circles the card: faster while busy. The orb breathes: quicker and bigger while busy.
        animators += ValueAnimator.ofFloat(0f, 360f).apply {
            duration = 4_000; repeatCount = ValueAnimator.INFINITE; interpolator = LinearInterpolator()
            addUpdateListener { glow.advance(if (glow.busy) 2.6f else 0.8f) }
            start()
        }
        animators += ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 1_400; repeatCount = ValueAnimator.INFINITE; repeatMode = ValueAnimator.REVERSE
            addUpdateListener {
                val t = it.animatedValue as Float
                val busy = working || speaking
                val scale = 1f + (if (busy) 0.28f else 0.08f) * t
                orb.scaleX = scale; orb.scaleY = scale
                orb.alpha = if (busy) 0.65f + 0.35f * t else 0.9f
            }
            start()
        }
        animators += ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 1_000; repeatCount = ValueAnimator.INFINITE; interpolator = LinearInterpolator()
            addUpdateListener { bars.tick() }
            start()
        }
    }

    private fun removeNow() {
        com.jarvis.local.companion.ui.CompanionSignalHub.shared.onHide()
        main.removeCallbacks(hideTask)
        val view = root ?: return
        root = null
        speaking = false; working = false; approvalAnswer = null
        animators.forEach { it.cancel() }; animators.clear()
        view.animate().translationY(dp(260f).toFloat()).alpha(0f).setDuration(220)
            .setInterpolator(DecelerateInterpolator()).withEndAction {
                try { windows.removeView(view) } catch (_: Exception) { }
            }.start()
    }

    /** The navy card inside a hairline edge with a cyan light that slowly travels round it (brighter when busy). */
    private class GlowDrawable(private val radius: Float, private val stroke: Float) : Drawable() {
        var busy = false
        private var angle = 0f
        private val edgePaint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val bodyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = CARD_BODY }
        private val colors = intArrayOf(CYAN, LINE_STRONG, LINE, LINE_STRONG, CYAN_SOFT, CYAN)
        private val matrix = Matrix()
        private var shader: SweepGradient? = null
        private val rect = RectF()

        fun advance(degrees: Float) {
            angle = (angle + degrees) % 360f
            invalidateSelf()
        }

        override fun onBoundsChange(bounds: android.graphics.Rect) {
            shader = SweepGradient(bounds.exactCenterX(), bounds.exactCenterY(), colors, null)
            edgePaint.shader = shader; haloPaint.shader = shader
        }

        override fun draw(canvas: Canvas) {
            val b = bounds
            matrix.setRotate(angle, b.exactCenterX(), b.exactCenterY())
            shader?.setLocalMatrix(matrix)
            rect.set(b.left.toFloat(), b.top.toFloat(), b.right.toFloat(), b.bottom.toFloat())
            haloPaint.alpha = if (busy) 70 else 25  // the edge glows a little brighter while the assistant works
            canvas.drawRoundRect(rect, radius, radius, haloPaint)
            rect.inset(stroke, stroke)
            canvas.drawRoundRect(rect, radius - stroke, radius - stroke, bodyPaint)
            edgePaint.style = Paint.Style.STROKE; edgePaint.strokeWidth = stroke
            edgePaint.alpha = 255
            canvas.drawRoundRect(rect, radius - stroke, radius - stroke, edgePaint)
        }

        override fun setAlpha(alpha: Int) {}
        override fun setColorFilter(colorFilter: ColorFilter?) {}
        @Deprecated("Deprecated in Java")
        override fun getOpacity() = PixelFormat.TRANSLUCENT
    }

    /** Five rounded bars: follow the microphone while listening, pulse like speech while Jarvis talks. */
    private class WaveBars(context: Context) : View(context) {
        var mode = IDLE
        var input = 0f
        private var level = 0f
        private var phase = 0f
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        private val colors = intArrayOf(CYAN, 0xFF5CC9F9.toInt(), CYAN_SOFT, 0xFF5CC9F9.toInt(), CYAN)
        private val shape = floatArrayOf(0.55f, 0.85f, 1f, 0.8f, 0.5f)

        fun tick() {
            phase += 0.22f
            val target = when (mode) {
                SPEAKING -> 0.45f + 0.35f * ((sin(phase * 1.7f) + 1f) / 2f)
                LISTENING -> max(0.15f, min(1f, input))
                else -> 0.08f
            }
            level += (target - level) * 0.35f
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            val barWidth = height * 0.22f
            val gap = barWidth * 0.9f
            val total = 5 * barWidth + 4 * gap
            var x = (width - total) / 2f
            for (i in 0 until 5) {
                val wobble = 0.75f + 0.25f * sin(phase + i * 1.1f)
                val h = max(barWidth, height * level * shape[i] * wobble)
                val top = (height - h) / 2f
                paint.color = colors[i]
                canvas.drawRoundRect(x, top, x + barWidth, top + h, barWidth / 2f, barWidth / 2f, paint)
                x += barWidth + gap
            }
        }

        companion object {
            const val IDLE = 0
            const val LISTENING = 1
            const val SPEAKING = 2
            @Suppress("unused") private const val TWO_PI = (2 * PI).toFloat()
        }
    }

    /** The Jarvis core (as JarvisCore in the app): a soft disc, a cyan ring and a dot. */
    private class CoreView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        override fun onDraw(canvas: Canvas) {
            val r = min(width, height) / 2f
            val cx = width / 2f
            val cy = height / 2f
            paint.style = Paint.Style.FILL; paint.color = CYAN_TINT
            canvas.drawCircle(cx, cy, r, paint)
            paint.style = Paint.Style.STROKE; paint.strokeWidth = r * 0.14f; paint.color = CYAN
            canvas.drawCircle(cx, cy, r * 0.78f, paint)
            paint.style = Paint.Style.FILL
            canvas.drawCircle(cx, cy, r * 0.30f, paint)
        }
    }

    private fun font(id: Int): Typeface =
        androidx.core.content.res.ResourcesCompat.getFont(context, id) ?: Typeface.DEFAULT_BOLD

    private companion object {
        // The redesign's palette (JColors in JarvisDesign.kt), as ints for these classic views.
        val CARD_BODY = 0xF5121A2B.toInt()
        val CARD_HIGH = 0xFF19202E.toInt()
        val LINE = 0xFF1F2A40.toInt()
        val LINE_STRONG = 0xFF2D3B59.toInt()
        val TEXT = 0xFFDCE2F6.toInt()
        val TEXT_MUTED = 0xFFBDC8D1.toInt()
        val CYAN = 0xFF38BDF8.toInt()
        val CYAN_SOFT = 0xFF8ED5FF.toInt()
        val CYAN_TINT = 0x2638BDF8
        val ON_CYAN = 0xFF04202F.toInt()
        val AMBER = 0xFFF5B942.toInt()
        val AMBER_TINT = 0x1FF5B942
    }
}
