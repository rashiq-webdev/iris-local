package com.jarvis.local.companion.ui

import android.content.Context
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.text.Editable
import android.text.InputType
import android.text.TextUtils
import android.text.TextWatcher
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.content.res.ResourcesCompat
import com.jarvis.local.Branding
import com.jarvis.local.R

/** What the panel asks the controller to do. The panel itself never performs an action. */
interface PanelCallbacks {
    fun onShortcut(shortcut: Shortcut)
    fun onBack()
    fun onClose()
    fun onSend(text: String)
    fun onApproval(allow: Boolean)
    fun onApprovalLater()
    fun onAgentOption(item: AgentApproval, option: Pair<String, String>)
    fun onOpenApp()
    fun onStop()
    fun onEmergencyStop()
    fun onResumeListening()
    fun onMarkRead(id: String)
    fun onMarkAllRead()
    fun onInputFocus(active: Boolean)
    fun onImeHeight(px: Int)
    fun onConfig(change: (OrbConfig) -> OrbConfig)
    fun onOpenFullSettings()
    fun destinationFor(text: String): Destination
}

/**
 * The expanded command center, built from plain Views (the overlay has no Compose lifecycle owner). One window; the
 * mode decides which body shows. Every piece of outside text goes through [UntrustedText] and into a plain TextView.
 */
class CompanionPanelView(context: Context, private val cb: PanelCallbacks) : LinearLayout(context) {
    private val d = resources.displayMetrics.density
    private fun dp(v: Float) = (v * d).toInt()
    private fun font(id: Int): Typeface = ResourcesCompat.getFont(context, id) ?: Typeface.DEFAULT

    private val title = text(Branding.ASSISTANT, 15f, TEXT, R.font.inter_semibold)
    private val stateLine = text("", 12f, CYAN_SOFT, R.font.inter_medium)
    private val resultLines = text("", 13f, TEXT_MUTED, R.font.inter_regular).apply { visibility = GONE; setPadding(0, dp(4f), 0, dp(4f)); accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE }
    private val statusLine = text("", 12f, AMBER, R.font.inter_medium).apply { visibility = GONE; accessibilityLiveRegion = ACCESSIBILITY_LIVE_REGION_POLITE }
    private val body = FrameLayout(context)
    private val footer = LinearLayout(context)
    private val stopButton: TextView
    private val resumeButton: TextView
    private var mode = UiMode.PANEL
    private var config = OrbConfig()
    private var imeSeen = false
    private var inputActive = false

    // bodies
    private val grid = LinearLayout(context).apply { orientation = VERTICAL }
    private val gridScroll = ScrollView(context).apply { addView(grid) }
    private val chatLog = LinearLayout(context).apply { orientation = VERTICAL }
    private val chatScroll = ScrollView(context).apply { addView(chatLog) }
    private val input = EditText(context)
    private val destination = text("", 11f, TEXT_FAINT, R.font.inter_regular)
    private val chatBox = LinearLayout(context).apply { orientation = VERTICAL }
    private val updatesList = LinearLayout(context).apply { orientation = VERTICAL }
    private val updatesScroll = ScrollView(context).apply { addView(updatesList) }
    private val approvalBox = LinearLayout(context).apply { orientation = VERTICAL }
    private val agentBox = LinearLayout(context).apply { orientation = VERTICAL }
    private val approvalHolder = LinearLayout(context).apply { orientation = VERTICAL }
    private val approvalScroll = ScrollView(context).apply { addView(approvalHolder) }
    private val approvalText = text("", 15f, TEXT, R.font.inter_regular)
    private val customizeList = LinearLayout(context).apply { orientation = VERTICAL }
    private val customizeScroll = ScrollView(context).apply { addView(customizeList) }

    init {
        orientation = VERTICAL
        background = GradientDrawable().apply { cornerRadius = dp(16f).toFloat(); setColor(CARD_BODY); setStroke(dp(1f), LINE_STRONG) }
        setPadding(dp(14f), dp(10f), dp(14f), dp(12f))
        elevation = dp(12f).toFloat()
        isFocusableInTouchMode = true
        // Approval, Stop and Emergency stop must not be tappable through another app's overlay (tapjacking).
        filterTouchesWhenObscured = true

        val header = LinearLayout(context).apply { gravity = Gravity.CENTER_VERTICAL }
        val titles = LinearLayout(context).apply { orientation = VERTICAL }
        titles.addView(title); titles.addView(stateLine)
        header.addView(titles, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
        header.addView(iconButton("✕", "Close") { cb.onClose() })
        addView(header)
        addView(statusLine)
        addView(resultLines)
        addView(body, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f))

        // grid
        gridScroll.isFillViewport = false
        body.addView(gridScroll, match())
        // chat
        input.apply {
            hint = "Ask ${Branding.ASSISTANT}…"; setHintTextColor(TEXT_FAINT); setTextColor(TEXT); textSize = 15f
            typeface = font(R.font.inter_regular); maxLines = 4
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            imeOptions = EditorInfo.IME_ACTION_SEND
            background = GradientDrawable().apply { cornerRadius = dp(10f).toFloat(); setColor(CARD_HIGH); setStroke(dp(1f), LINE) }
            setPadding(dp(12f), dp(10f), dp(12f), dp(10f)); minHeight = dp(48f)
            contentDescription = "Message to ${Branding.ASSISTANT}"
            // Touching the field is what asks the window to become focusable (and only then).
            setOnTouchListener { _, e -> if (e.action == MotionEvent.ACTION_DOWN && !inputActive) { inputActive = true; cb.onInputFocus(true) }; false }
            setOnEditorActionListener { _, action, _ -> if (action == EditorInfo.IME_ACTION_SEND) { send(); true } else false }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun afterTextChanged(s: Editable?) { refreshDestination() }
            })
        }
        val row = LinearLayout(context).apply { gravity = Gravity.CENTER_VERTICAL }
        row.addView(input, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
        row.addView(pill("Send", CYAN, ON_CYAN) { send() }, LayoutParams(LayoutParams.WRAP_CONTENT, dp(48f)).apply { leftMargin = dp(8f) })
        chatBox.addView(chatScroll, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f))
        chatBox.addView(destination, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { topMargin = dp(6f); bottomMargin = dp(4f) })
        chatBox.addView(row)
        body.addView(chatBox, match())
        body.addView(updatesScroll, match())
        // approval
        approvalBox.apply {
            setPadding(dp(14f), dp(12f), dp(14f), dp(12f))
            background = GradientDrawable().apply { cornerRadius = dp(12f).toFloat(); setColor(AMBER_TINT); setStroke(dp(1f), AMBER) }
        }
        approvalBox.addView(text("${Branding.ASSISTANT} needs your OK", 13f, AMBER, R.font.inter_semibold))
        approvalBox.addView(approvalText.apply { setPadding(0, dp(8f), 0, dp(6f)); maxLines = 8; ellipsize = TextUtils.TruncateAt.END })
        approvalBox.addView(text("Your Windows PC's permission broker decides what is allowed; this only answers the question.", 11f, TEXT_FAINT, R.font.inter_regular)
            .apply { setPadding(0, 0, 0, dp(10f)) })
        val choices = LinearLayout(context).apply { gravity = Gravity.END }
        choices.addView(pill("Not now", CARD_HIGH, TEXT, outline = true) { cb.onApprovalLater() }, LayoutParams(LayoutParams.WRAP_CONTENT, dp(48f)))
        choices.addView(pill("Deny", CARD_HIGH, TEXT, outline = true) { cb.onApproval(false) }, LayoutParams(LayoutParams.WRAP_CONTENT, dp(48f)).apply { leftMargin = dp(10f) })
        choices.addView(pill("Allow", CYAN, ON_CYAN) { cb.onApproval(true) }, LayoutParams(LayoutParams.WRAP_CONTENT, dp(48f)).apply { leftMargin = dp(10f) })
        approvalBox.addView(choices)
        approvalHolder.addView(approvalBox, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(8f) })
        approvalHolder.addView(agentBox)
        body.addView(approvalScroll, match())
        body.addView(customizeScroll, match())

        // footer: stop the current request, resume listening, emergency stop (always reachable)
        footer.gravity = Gravity.CENTER_VERTICAL
        stopButton = pill("■ Stop", CARD_HIGH, TEXT, outline = true) { cb.onStop() }.apply { visibility = GONE }
        resumeButton = pill("Resume listening", CARD_HIGH, CYAN_SOFT, outline = true) { cb.onResumeListening() }.apply { visibility = GONE }
        footer.addView(stopButton, LayoutParams(LayoutParams.WRAP_CONTENT, dp(44f)).apply { rightMargin = dp(8f) })
        footer.addView(resumeButton, LayoutParams(LayoutParams.WRAP_CONTENT, dp(44f)).apply { rightMargin = dp(8f) })
        footer.addView(View(context), LayoutParams(0, 1, 1f))
        footer.addView(pill("Emergency stop", RED_TINT, RED, outline = true, stroke = RED) { cb.onEmergencyStop() }.apply {
            contentDescription = "Emergency stop: cancel everything in progress and pause ${Branding.ASSISTANT} on the PC"
        }, LayoutParams(LayoutParams.WRAP_CONTENT, dp(44f)))
        addView(footer, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { topMargin = dp(10f) })

        // the IME height arrives as an inset once the keyboard is up
        setOnApplyWindowInsetsListener { v, insets -> handleInsets(insets); v.onApplyWindowInsets(insets) }
        showMode(UiMode.PANEL)
    }

    // ------------------------------------------------------------------ public API (main thread)

    fun bind(config: OrbConfig) { this.config = config; title.text = config.name; if (mode == UiMode.CUSTOMIZE) renderCustomize() }

    fun setState(state: OrbState, reason: String? = null) {
        stateLine.text = state.label + (if (reason != null && state == OrbState.SILENT) " ($reason)" else "")
        val busy = state == OrbState.LISTENING || state == OrbState.THINKING || state == OrbState.EXECUTING ||
            state == OrbState.SPEAKING || state == OrbState.WAITING_APPROVAL
        stopButton.visibility = if (busy) VISIBLE else GONE
        resumeButton.visibility = if (state == OrbState.SILENT && reason == "muted") VISIBLE else GONE
        stateLine.contentDescription = "Status: ${stateLine.text}"
    }

    /** A finished one-tap action: one sentence, then a few plain-text lines (data from the PC, never acted on). */
    fun setResult(message: String, lines: List<String>) {
        setStatusMessage(message)
        resultLines.text = lines.joinToString("\n"); resultLines.visibility = if (lines.isEmpty()) GONE else VISIBLE
    }

    fun setStatusMessage(message: String?) {
        resultLines.visibility = GONE
        statusLine.text = message.orEmpty(); statusLine.visibility = if (message.isNullOrEmpty()) GONE else VISIBLE
    }

    fun setShortcuts(items: List<Shortcut>) {
        grid.removeAllViews()
        items.chunked(3).forEach { rowItems ->
            val row = LinearLayout(context)
            rowItems.forEach { s -> row.addView(tile(s), LayoutParams(0, dp(84f), 1f).apply { setMargins(dp(3f), dp(3f), dp(3f), dp(3f)) }) }
            repeat(3 - rowItems.size) { row.addView(View(context), LayoutParams(0, 1, 1f)) }
            grid.addView(row)
        }
    }

    fun setUpdates(items: List<UpdateItem>) {
        updatesList.removeAllViews()
        updatesList.addView(pill("Mark all read", CARD_HIGH, CYAN_SOFT, outline = true) { cb.onMarkAllRead() },
            LayoutParams(LayoutParams.WRAP_CONTENT, dp(44f)).apply { bottomMargin = dp(8f) })
        if (items.isEmpty()) updatesList.addView(text("Nothing new. Updates from your PC appear here.", 14f, TEXT_MUTED, R.font.inter_regular))
        items.forEach { u ->
            val card = LinearLayout(context).apply {
                orientation = VERTICAL; setPadding(dp(12f), dp(10f), dp(12f), dp(10f)); minimumHeight = dp(48f)
                background = GradientDrawable().apply { cornerRadius = dp(10f).toFloat(); setColor(CARD_HIGH); setStroke(dp(1f), if (u.read) LINE else CYAN) }
                isClickable = true
                setOnClickListener { cb.onMarkRead(u.id) }
                contentDescription = "${UntrustedText.sanitize(u.title, 80)}. ${UntrustedText.sanitize(u.body, 160)}. Tap to mark read."
            }
            // Untrusted: plain text only, control and bidi characters removed, length limited.
            card.addView(text(UntrustedText.sanitize(u.title, 80), 14f, if (u.read) TEXT_MUTED else TEXT, R.font.inter_semibold).apply { maxLines = 2; ellipsize = TextUtils.TruncateAt.END })
            if (u.body.isNotBlank()) card.addView(text(UntrustedText.sanitize(u.body, 160), 13f, TEXT_MUTED, R.font.inter_regular).apply { maxLines = 3; ellipsize = TextUtils.TruncateAt.END })
            if (u.timeLabel.isNotBlank()) card.addView(text(UntrustedText.sanitize(u.timeLabel, 30), 11f, TEXT_FAINT, R.font.inter_regular))
            updatesList.addView(card, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(6f) })
        }
    }

    fun setApproval(summary: String?) {
        approvalText.text = UntrustedText.sanitize(summary, 400)
        approvalBox.visibility = if (summary == null) GONE else VISIBLE
    }

    /** Claude Code / Codex prompts: the real choices as buttons; too complex ones just open the app. Untrusted text. */
    fun setAgentApprovals(items: List<AgentApproval>) {
        agentBox.removeAllViews()
        agentBox.visibility = if (items.isEmpty()) GONE else VISIBLE
        items.take(3).forEach { item ->
            val card = LinearLayout(context).apply {
                orientation = VERTICAL; setPadding(dp(14f), dp(12f), dp(14f), dp(12f))
                background = GradientDrawable().apply { cornerRadius = dp(12f).toFloat(); setColor(AMBER_TINT); setStroke(dp(1f), AMBER) }
            }
            card.addView(text(UntrustedText.sanitize(item.title, 100), 13f, AMBER, R.font.inter_semibold))
            card.addView(text(UntrustedText.sanitize(item.detail, 300), 14f, TEXT, R.font.inter_regular).apply {
                setPadding(0, dp(6f), 0, dp(8f)); maxLines = 6; ellipsize = TextUtils.TruncateAt.END
            })
            val row = LinearLayout(context).apply { orientation = VERTICAL }
            if (item.options.isEmpty()) {
                row.addView(pill("Open in ${Branding.ASSISTANT}", CYAN, ON_CYAN) { cb.onOpenApp() }, LayoutParams(LayoutParams.MATCH_PARENT, dp(48f)))
            } else item.options.forEach { opt ->
                row.addView(pill(UntrustedText.sanitize(opt.second, 30), CARD_HIGH, TEXT, outline = true) { cb.onAgentOption(item, opt) },
                    LayoutParams(LayoutParams.MATCH_PARENT, dp(48f)).apply { bottomMargin = dp(4f) })
            }
            card.addView(row)
            agentBox.addView(card, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(8f) })
        }
    }

    fun appendChat(role: String, message: String) {
        val mine = role == "You"
        chatLog.addView(text(UntrustedText.sanitize(message, 700), 14f, if (mine) CYAN_SOFT else TEXT, if (mine) R.font.inter_medium else R.font.inter_regular).apply {
            setPadding(dp(10f), dp(8f), dp(10f), dp(8f))
            background = GradientDrawable().apply { cornerRadius = dp(10f).toFloat(); setColor(if (mine) CYAN_TINT else CARD_HIGH) }
            contentDescription = "$role: ${UntrustedText.sanitize(message, 700)}"
        }, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
            gravity = if (mine) Gravity.END else Gravity.START; bottomMargin = dp(6f)
        })
        while (chatLog.childCount > 30) chatLog.removeViewAt(0)
        chatScroll.post { chatScroll.fullScroll(View.FOCUS_DOWN) }
    }

    fun showMode(next: UiMode, inputOn: Boolean = false) {
        mode = next
        inputActive = inputOn
        gridScroll.visibility = if (next == UiMode.PANEL) VISIBLE else GONE
        chatBox.visibility = if (next == UiMode.CHAT) VISIBLE else GONE
        updatesScroll.visibility = if (next == UiMode.UPDATES) VISIBLE else GONE
        approvalScroll.visibility = if (next == UiMode.APPROVAL) VISIBLE else GONE
        customizeScroll.visibility = if (next == UiMode.CUSTOMIZE) VISIBLE else GONE
        if (next == UiMode.CUSTOMIZE) renderCustomize()
        if (next == UiMode.CHAT) refreshDestination()
        if (!inputOn) { imeSeen = false; input.clearFocus() }
    }

    /** Called after the window became focusable: put the cursor in the field and raise the keyboard. */
    fun raiseKeyboard() {
        input.requestFocus()
        val imm = context.getSystemService(android.view.inputmethod.InputMethodManager::class.java)
        imm?.showSoftInput(input, android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT)
    }

    fun hideKeyboard() {
        val imm = context.getSystemService(android.view.inputmethod.InputMethodManager::class.java)
        imm?.hideSoftInputFromWindow(windowToken, 0)
        input.clearFocus()
    }

    fun release() { setOnApplyWindowInsetsListener(null); input.setOnTouchListener(null); removeAllViews() }

    // ------------------------------------------------------------------ keys, outside touches, insets

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (event.keyCode == KeyEvent.KEYCODE_BACK && event.action == KeyEvent.ACTION_UP) { cb.onBack(); return true }
        return super.dispatchKeyEvent(event)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.action == MotionEvent.ACTION_OUTSIDE) { cb.onBack(); return true }
        return super.onTouchEvent(event)
    }

    private fun handleInsets(insets: WindowInsets) {
        val ime = if (android.os.Build.VERSION.SDK_INT >= 30) insets.getInsets(WindowInsets.Type.ime()).bottom
        else maxOf(0, @Suppress("DEPRECATION") insets.systemWindowInsetBottom - @Suppress("DEPRECATION") insets.stableInsetBottom)
        if (ime > 0) imeSeen = true
        cb.onImeHeight(ime)
        // The keyboard was closed (system Back, or its own button): hand focus back and return to non-focusable.
        if (ime == 0 && imeSeen && inputActive) { imeSeen = false; inputActive = false; input.clearFocus(); cb.onInputFocus(false) }
    }

    // ------------------------------------------------------------------ helpers

    private fun send() {
        val t = input.text.toString().trim()
        if (t.isEmpty()) return
        input.setText("")
        appendChat("You", t)
        cb.onSend(t)
    }

    private fun refreshDestination() {
        val t = input.text.toString()
        destination.text = if (t.isBlank()) "Say where it goes: type a request. Requests about your PC go to the PC."
        else cb.destinationFor(t).label
    }

    private fun tile(s: Shortcut): View {
        val box = LinearLayout(context).apply {
            orientation = VERTICAL; gravity = Gravity.CENTER; setPadding(dp(4f), dp(6f), dp(4f), dp(6f))
            background = GradientDrawable().apply { cornerRadius = dp(12f).toFloat(); setColor(CARD_HIGH); setStroke(dp(1f), LINE) }
            alpha = if (s.usable) 1f else 0.5f
            isClickable = true
            setOnClickListener { cb.onShortcut(s) }
            contentDescription = if (s.usable) "${s.label}. ${s.description}" else "${s.label}. Not available: ${s.unavailableReason}"
        }
        box.addView(text(s.glyph, 20f, CYAN, R.font.inter_semibold).apply { gravity = Gravity.CENTER })
        box.addView(text(s.label, 12f, TEXT, R.font.inter_medium).apply { gravity = Gravity.CENTER; maxLines = 2; ellipsize = TextUtils.TruncateAt.END })
        return box
    }

    private fun renderCustomize() {
        customizeList.removeAllViews()
        fun section(t: String) = customizeList.addView(text(t, 11f, TEXT_FAINT, R.font.inter_medium).apply { setPadding(0, dp(10f), 0, dp(4f)) })
        fun row(label: String, value: String, onTap: () -> Unit) {
            val r = LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL; minimumHeight = dp(48f); isClickable = true; setOnClickListener { onTap() }
                contentDescription = "$label: $value. Tap to change."
                setPadding(dp(10f), 0, dp(10f), 0)
                background = GradientDrawable().apply { cornerRadius = dp(10f).toFloat(); setColor(CARD_HIGH) }
            }
            r.addView(text(label, 14f, TEXT, R.font.inter_regular), LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
            r.addView(text(value, 14f, CYAN_SOFT, R.font.inter_medium))
            customizeList.addView(r, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(4f) })
        }
        fun <T> next(all: Array<T>, cur: T) = all[(all.indexOf(cur) + 1) % all.size]
        section("LOOK")
        row("Accent", config.accent.label) { cb.onConfig { it.copy(accent = next(OrbAccent.values(), it.accent)) } }
        row("Size", "${config.sizeDp} dp") { cb.onConfig { it.copy(sizeDp = if (it.sizeDp + 8 > OrbConfig.SIZE_MAX) OrbConfig.SIZE_MIN else it.sizeDp + 8) } }
        row("Opacity", "${config.opacityPercent}%") { cb.onConfig { it.copy(opacityPercent = if (it.opacityPercent - 15 < OrbConfig.OPACITY_MIN) 100 else it.opacityPercent - 15) } }
        section("MOTION AND UPDATES")
        row("Animation", config.intensity.label) { cb.onConfig { it.copy(intensity = next(AnimationIntensity.values(), it.intensity)) } }
        row("Reduce motion", if (config.reducedMotion) "On" else "Off") { cb.onConfig { it.copy(reducedMotion = !it.reducedMotion) } }
        row("New updates", config.updateStyle.label) { cb.onConfig { it.copy(updateStyle = next(UpdateStyle.values(), it.updateStyle)) } }
        section("GESTURES")
        OrbGesture.values().forEach { g ->
            row(g.label, config.gestures.action(g).label) {
                cb.onConfig { c -> c.copy(gestures = c.gestures.with(g, next(OrbAction.values(), c.gestures.action(g)))) }
            }
        }
        section("MORE")
        row("Name, shortcuts, turn off", "Open settings") { cb.onOpenFullSettings() }
    }

    private fun match() = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)

    private fun text(t: String, sizeSp: Float, color: Int, fontId: Int) = TextView(context).apply {
        text = t; setTextColor(color); setTextSize(TypedValue.COMPLEX_UNIT_SP, sizeSp); typeface = font(fontId)
    }

    private fun iconButton(label: String, description: String, onTap: () -> Unit) = TextView(context).apply {
        text = label; setTextColor(TEXT_MUTED); textSize = 18f; gravity = Gravity.CENTER; this.contentDescription = description
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(CARD_HIGH) }
        layoutParams = LayoutParams(dp(48f), dp(48f)); setOnClickListener { onTap() }
    }

    private fun pill(label: String, fill: Int, ink: Int, outline: Boolean = false, stroke: Int = LINE, onTap: () -> Unit) = TextView(context).apply {
        text = label; setTextColor(ink); textSize = 14f; typeface = font(R.font.inter_semibold); gravity = Gravity.CENTER
        minHeight = dp(44f); setPadding(dp(16f), 0, dp(16f), 0); isClickable = true
        background = GradientDrawable().apply { cornerRadius = dp(10f).toFloat(); setColor(fill); if (outline) setStroke(dp(1f), stroke) }
        setOnClickListener { onTap() }
    }

    private companion object {
        // The design system's palette (JColors) as ints for classic Views; same values as Overlay.kt.
        val CARD_BODY = 0xFA0E1627.toInt()
        val CARD_HIGH = 0xFF152033.toInt()
        val LINE = 0xFF1C2842.toInt()
        val LINE_STRONG = 0xFF2B3C5E.toInt()
        val TEXT = 0xFFE6EBF7.toInt()
        val TEXT_MUTED = 0xFFBDC8D1.toInt()
        val TEXT_FAINT = 0xFF87929A.toInt()
        val CYAN = 0xFF22D3EE.toInt()
        val CYAN_SOFT = 0xFF67E8F9.toInt()
        val CYAN_TINT = 0x1F22D3EE
        val ON_CYAN = 0xFF03222B.toInt()
        val AMBER = 0xFFF5B942.toInt()
        val AMBER_TINT = 0x1FF5B942
        val RED = 0xFFFFB4AB.toInt()
        val RED_TINT = 0x1FFF6B6B
    }
}
