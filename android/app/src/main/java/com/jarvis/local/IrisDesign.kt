package com.jarvis.local

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.HorizontalDivider
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp

/**
 * The IRIS Aurora look (owner-approved redesign, 2026-12-09; replaces "Obsidian Cyan Precision"): a deep navy canvas, cards set
 * apart by a 1 px hairline instead of shadows, ONE cyan accent (the main action and the Iris core), and green /
 * amber / red only for status. Inter throughout. Every screen takes its colours and type from here.
 */
object JColors {
    /** True when the light theme is showing; set by [IrisTheme] from the system setting. State, so readers recompose. */
    var light by androidx.compose.runtime.mutableStateOf(false)
    val Ground get() = if (light) Color(0xFFF1F5F9) else Color(0xFF080F1D)        // the canvas
    val Card get() = if (light) Color(0xFFFFFFFF) else Color(0xFF0E1627)          // cards
    val CardHigh get() = if (light) Color(0xFFEEF2F6) else Color(0xFF152033)      // a card inside a card, tiles, inputs
    val CardHighest get() = if (light) Color(0xFFE2E8F0) else Color(0xFF1D2A41)   // pressed / selected surfaces
    val Line get() = if (light) Color(0xFFD5DDE8) else Color(0xFF1C2842)          // the 1 px hairline
    val LineStrong get() = if (light) Color(0xFF64748B) else Color(0xFF2B3C5E)    // overlays and focused fields
    val Text get() = if (light) Color(0xFF0F172A) else Color(0xFFE6EBF7)
    val TextMuted get() = if (light) Color(0xFF475569) else Color(0xFFBDC8D1)
    val TextFaint get() = if (light) Color(0xFF5A6879) else Color(0xFF87929A)
    val Cyan get() = if (light) Color(0xFF0E7490) else Color(0xFF22D3EE)          // the one accent: primary buttons, active state, the core
    val CyanSoft get() = if (light) Color(0xFF0E7490) else Color(0xFF67E8F9)      // accent text and links on dark
    val OnCyan get() = if (light) Color(0xFFFFFFFF) else Color(0xFF03222B)        // text on a cyan fill
    val CyanTint get() = if (light) Color(0x1A0E7490) else Color(0x1F22D3EE)      // selected tab pill, info chips
    val Green get() = if (light) Color(0xFF047857) else Color(0xFF52E87C)
    val GreenTint get() = if (light) Color(0x1A047857) else Color(0x1F52E87C)
    val Amber get() = if (light) Color(0xFF8A5700) else Color(0xFFF5B942)
    val AmberTint get() = if (light) Color(0x1A8A5700) else Color(0x1FF5B942)
    val Red get() = if (light) Color(0xFFB91C1C) else Color(0xFFFFB4AB)           // danger text
    val RedFill get() = if (light) Color(0xFFB91C1C) else Color(0xFFE11D48)       // End call, destructive fills
    val RedTint get() = if (light) Color(0x1AB91C1C) else Color(0x1FFF6B6B)
    val Well get() = if (light) Color(0xFFE2E8F0) else Color(0xFF070E1C)   // an inset well behind tabs and code blocks
    val Indigo get() = if (light) Color(0xFF4F46E5) else Color(0xFF818CF8)        // Aurora secondary: model and "Everyday" accents, the Iris gradient
    val IndigoTint get() = if (light) Color(0x1A4F46E5) else Color(0x1F818CF8)
    val Violet get() = if (light) Color(0xFF7E22CE) else Color(0xFFC084FC)        // Aurora tertiary: approval and Experimental badges
    val VioletTint get() = if (light) Color(0x1A7E22CE) else Color(0x1FC084FC)
}

val InterFamily = FontFamily(
    Font(R.font.inter_regular, FontWeight.Normal),
    Font(R.font.inter_medium, FontWeight.Medium),
    Font(R.font.inter_semibold, FontWeight.SemiBold),
)

/** Space Grotesk (variable, OFL-1.1) for headlines; body and labels stay Inter. minSdk 26 supports variable fonts. */
@OptIn(androidx.compose.ui.text.ExperimentalTextApi::class)
val GroteskFamily = FontFamily(
    Font(R.font.space_grotesk, FontWeight.Medium, variationSettings = androidx.compose.ui.text.font.FontVariation.Settings(androidx.compose.ui.text.font.FontVariation.weight(500))),
    Font(R.font.space_grotesk, FontWeight.SemiBold, variationSettings = androidx.compose.ui.text.font.FontVariation.Settings(androidx.compose.ui.text.font.FontVariation.weight(600))),
)

/** Stitch's type scale (sizes in sp, letter spacing in em). */
object JType {
    val HeadlineXl = TextStyle(fontFamily = GroteskFamily, fontWeight = FontWeight.SemiBold, fontSize = 28.sp, lineHeight = 36.sp, letterSpacing = (-0.02).em)
    val HeadlineLg = TextStyle(fontFamily = GroteskFamily, fontWeight = FontWeight.SemiBold, fontSize = 24.sp, lineHeight = 32.sp, letterSpacing = (-0.02).em)
    val HeadlineMd = TextStyle(fontFamily = GroteskFamily, fontWeight = FontWeight.Medium, fontSize = 18.sp, lineHeight = 26.sp, letterSpacing = (-0.015).em)
    val BodyLg = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Normal, fontSize = 15.sp, lineHeight = 24.sp, letterSpacing = (-0.01).em)
    val BodyMd = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Normal, fontSize = 14.sp, lineHeight = 20.sp, letterSpacing = (-0.005).em)
    val BodySm = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Normal, fontSize = 13.sp, lineHeight = 18.sp)
    val Label = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Medium, fontSize = 13.sp, lineHeight = 16.sp, letterSpacing = (-0.01).em)
    val Section = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Medium, fontSize = 11.sp, lineHeight = 16.sp, letterSpacing = 0.04.em)
}

private fun irisColorScheme() = (if (JColors.light) lightColorScheme() else darkColorScheme()).copy(
    primary = JColors.Cyan, onPrimary = JColors.OnCyan,
    primaryContainer = JColors.CyanTint, onPrimaryContainer = JColors.CyanSoft,
    secondary = JColors.TextMuted, onSecondary = JColors.Ground,
    secondaryContainer = JColors.CardHighest, onSecondaryContainer = JColors.Text,
    tertiary = JColors.Green, onTertiary = JColors.Ground,
    background = JColors.Ground, onBackground = JColors.Text,
    surface = JColors.Ground, onSurface = JColors.Text,
    surfaceVariant = JColors.CardHigh, onSurfaceVariant = JColors.TextMuted,
    surfaceContainerLowest = JColors.Ground, surfaceContainerLow = JColors.Card,
    surfaceContainer = JColors.Card, surfaceContainerHigh = JColors.CardHigh, surfaceContainerHighest = JColors.CardHighest,
    outline = JColors.LineStrong, outlineVariant = JColors.Line,
    error = JColors.Red, onError = JColors.Ground,
)

private val IrisTypography = Typography(
    displaySmall = JType.HeadlineXl, headlineLarge = JType.HeadlineXl, headlineMedium = JType.HeadlineLg,
    headlineSmall = JType.HeadlineMd, titleLarge = JType.HeadlineMd, titleMedium = JType.BodyLg.copy(fontWeight = FontWeight.Medium),
    titleSmall = JType.Label, bodyLarge = JType.BodyLg, bodyMedium = JType.BodyMd, bodySmall = JType.BodySm,
    labelLarge = JType.Label, labelMedium = JType.Section, labelSmall = JType.Section,
)

/** Dark or light follows the phone's setting (the Aurora design has both). */
@Composable
fun IrisTheme(content: @Composable () -> Unit) {
    val dark = androidx.compose.foundation.isSystemInDarkTheme()
    androidx.compose.runtime.remember(dark) { JColors.light = !dark; dark }
    MaterialTheme(colorScheme = irisColorScheme(), typography = IrisTypography, content = content)
}

/** The Iris mark (the logo), and the state of the voice: full colour when [active], muted grey when not. */
@Composable
fun IrisCore(size: Dp = 28.dp, active: Boolean = true, modifier: Modifier = Modifier) {
    // The simplified drawing up to 48 dp, the full one (aperture blades) above.
    val mark = painterResource(if (size <= 48.dp) R.drawable.ic_iris_mark_small else R.drawable.ic_iris_mark)
    val tone = if (active) null else ColorFilter.colorMatrix(ColorMatrix().apply { setToSaturation(0f) })
    Image(
        painter = mark, contentDescription = null, modifier = modifier.size(size), alpha = if (active) 1f else 0.5f,
        colorFilter = tone,
    )
}

enum class Tone { Ok, Warn, Danger, Info, Neutral }

/** A small rounded status label with a dot: online, waiting, failed, ... (state in form, not only in words). */
@Composable
fun StatusChip(text: String, tone: Tone = Tone.Neutral, modifier: Modifier = Modifier, dot: Boolean = true) {
    val (fg, bg) = when (tone) {
        Tone.Ok -> JColors.Green to JColors.GreenTint
        Tone.Warn -> JColors.Amber to JColors.AmberTint
        Tone.Danger -> JColors.Red to JColors.RedTint
        Tone.Info -> JColors.CyanSoft to JColors.CyanTint
        Tone.Neutral -> JColors.TextMuted to JColors.CardHigh
    }
    Row(
        modifier.clip(CircleShape).background(bg).padding(horizontal = 10.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        if (dot) Box(Modifier.size(6.dp).clip(CircleShape).background(fg))
        Text(text, style = JType.Label, color = fg, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

/** The small muted heading above a group ("QUICK ACTIONS"), with optional text or an action on the right. */
@Composable
fun SectionLabel(text: String, modifier: Modifier = Modifier, trailing: (@Composable RowScope.() -> Unit)? = null) {
    Row(modifier.fillMaxWidth().padding(top = 8.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text.uppercase(), style = JType.Section, color = JColors.TextFaint, modifier = Modifier.weight(1f))
        trailing?.invoke(this)
    }
}

/** A card: card colour, 1 px hairline, 12 dp corners. */
@Composable
fun JCard(
    modifier: Modifier = Modifier,
    padding: PaddingValues = PaddingValues(16.dp),
    border: Color = JColors.Line,
    content: @Composable ColumnScope.() -> Unit,
) = Surface(modifier, shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, border)) {
    Column(Modifier.padding(padding), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
}

/** The page header: the core, the title, and one status chip on the right. One header per screen. */
@Composable
fun ScreenHeader(title: String, modifier: Modifier = Modifier, subtitle: String? = null,
                 trailing: (@Composable RowScope.() -> Unit)? = null) {
    Row(modifier.fillMaxWidth().padding(top = 12.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IrisCore(30.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = JType.HeadlineXl, color = JColors.Text, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (subtitle != null) Text(subtitle, style = JType.BodySm, color = JColors.TextMuted, maxLines = 2)
        }
        trailing?.invoke(this)
    }
}

/** Primary (cyan fill), secondary (card fill) and danger buttons, 8 dp corners, at least 48 dp tall. A long label (Tamil,
 *  a large font size) wraps to a second line and the button grows, instead of the text being cut off. */
@Composable
fun PrimaryButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true,
                  icon: (@Composable () -> Unit)? = null, compact: Boolean = false) =
    Button(onClick, modifier.heightIn(min = 48.dp), enabled = enabled, shape = RoundedCornerShape(8.dp),
        contentPadding = if (compact) PaddingValues(horizontal = 8.dp) else ButtonDefaults.ContentPadding,
        colors = ButtonDefaults.buttonColors(containerColor = JColors.Cyan, contentColor = JColors.OnCyan,
            disabledContainerColor = JColors.CardHighest, disabledContentColor = JColors.TextFaint)) {
        if (icon != null) { icon(); Spacer(Modifier.width(8.dp)) }
        Text(text, style = JType.Label.copy(fontSize = if (compact) 14.sp else 15.sp, lineHeight = 18.sp), maxLines = 2,
            overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
    }

@Composable
fun SecondaryButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true,
                    danger: Boolean = false, icon: (@Composable () -> Unit)? = null) =
    OutlinedButton(onClick, modifier.heightIn(min = 48.dp), enabled = enabled, shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, JColors.Line),
        colors = ButtonDefaults.outlinedButtonColors(containerColor = JColors.CardHigh,
            contentColor = if (danger) JColors.Red else JColors.Text)) {
        if (icon != null) { icon(); Spacer(Modifier.width(8.dp)) }
        Text(text, style = JType.Label.copy(fontSize = 15.sp, lineHeight = 18.sp), maxLines = 3,
            overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
    }

/** A square-ish action tile: an icon in a rounded well, a label, and an optional one-line state. */
@Composable
fun ActionTile(label: String, onClick: () -> Unit, icon: @Composable () -> Unit, modifier: Modifier = Modifier,
               state: String? = null, stateTone: Tone = Tone.Neutral) =
    Surface(onClick, modifier, shape = RoundedCornerShape(12.dp), color = JColors.Card,
        border = BorderStroke(1.dp, JColors.Line)) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.size(40.dp).clip(RoundedCornerShape(10.dp)).background(JColors.CardHigh)
                .border(1.dp, JColors.Line, RoundedCornerShape(10.dp)), contentAlignment = Alignment.Center) { icon() }
            Text(label, style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text, maxLines = 2)
            if (state != null) Text(state, style = JType.BodySm, color = when (stateTone) {
                Tone.Ok -> JColors.Green; Tone.Warn -> JColors.Amber; Tone.Danger -> JColors.Red
                Tone.Info -> JColors.CyanSoft; Tone.Neutral -> JColors.TextFaint
            }, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }

/**
 * The screen header shared by every tab: the Iris eye, "IRIS Local", the full tagline (never truncated: the phone-name
 * chip shrinks first) and this phone's name, over a hairline. [onBack] adds a back arrow (standalone AI Hub).
 */
@Composable
fun IrisHeader(onBack: (() -> Unit)? = null) {
    val context = androidx.compose.ui.platform.LocalContext.current
    // With several PCs saved, every tab says which one it is about.
    val using = androidx.compose.runtime.remember {
        try { Iris.pcs(context).takeIf { it.size > 1 }?.firstOrNull { it.current }?.name } catch (_: Exception) { null }
    }
    Column {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (onBack != null) {
                androidx.compose.material3.IconButton(onClick = onBack) {
                    androidx.compose.material3.Icon(Icons.AutoMirrored.Filled.ArrowBack,
                        contentDescription = "Back", tint = JColors.TextFaint)
                }
            }
            IrisCore(30.dp)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("IRIS Local", style = JType.HeadlineMd, color = JColors.Text, maxLines = 1)
                Text(using?.let { "Using $it" } ?: "Private AI on your computer", style = JType.BodySm.copy(fontSize = 12.sp),
                    color = if (using != null) JColors.CyanSoft else JColors.TextMuted, maxLines = 1, softWrap = false, overflow = TextOverflow.Ellipsis)
            }
            Spacer(Modifier.width(8.dp))
            Surface(shape = CircleShape, color = JColors.Card, border = BorderStroke(1.dp, JColors.Line),
                modifier = Modifier.widthIn(max = if (onBack != null) 96.dp else 150.dp)) {
                Text(android.os.Build.MODEL, style = JType.BodySm.copy(fontSize = 12.sp), color = JColors.TextMuted,
                    maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp))
            }
        }
        HorizontalDivider(color = JColors.Line)
    }
}
