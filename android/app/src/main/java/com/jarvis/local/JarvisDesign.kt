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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp

/**
 * The Jarvis look from the Stitch redesign ("Obsidian Cyan Precision", 2026-12-01): a deep navy canvas, cards set
 * apart by a 1 px hairline instead of shadows, ONE cyan accent (the main action and the Jarvis core), and green /
 * amber / red only for status. Inter throughout. Every screen takes its colours and type from here.
 */
object JColors {
    val Ground = Color(0xFF0B1220)        // the canvas
    val Card = Color(0xFF121A2B)          // cards
    val CardHigh = Color(0xFF19202E)      // a card inside a card, tiles, inputs
    val CardHighest = Color(0xFF232A39)   // pressed / selected surfaces
    val Line = Color(0xFF1F2A40)          // the 1 px hairline
    val LineStrong = Color(0xFF2D3B59)    // overlays and focused fields
    val Text = Color(0xFFDCE2F6)
    val TextMuted = Color(0xFFBDC8D1)
    val TextFaint = Color(0xFF87929A)
    val Cyan = Color(0xFF38BDF8)          // the one accent: primary buttons, active state, the core
    val CyanSoft = Color(0xFF8ED5FF)      // accent text and links on dark
    val OnCyan = Color(0xFF04202F)        // text on a cyan fill
    val CyanTint = Color(0x1F38BDF8)      // selected tab pill, info chips
    val Green = Color(0xFF52E87C)
    val GreenTint = Color(0x1F52E87C)
    val Amber = Color(0xFFF5B942)
    val AmberTint = Color(0x1FF5B942)
    val Red = Color(0xFFFFB4AB)           // danger text
    val RedFill = Color(0xFFE11D48)       // End call, destructive fills
    val RedTint = Color(0x1FFF6B6B)
}

val InterFamily = FontFamily(
    Font(R.font.inter_regular, FontWeight.Normal),
    Font(R.font.inter_medium, FontWeight.Medium),
    Font(R.font.inter_semibold, FontWeight.SemiBold),
)

/** Stitch's type scale (sizes in sp, letter spacing in em). */
object JType {
    val HeadlineXl = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.SemiBold, fontSize = 28.sp, lineHeight = 36.sp, letterSpacing = (-0.02).em)
    val HeadlineLg = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.SemiBold, fontSize = 24.sp, lineHeight = 32.sp, letterSpacing = (-0.02).em)
    val HeadlineMd = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Medium, fontSize = 18.sp, lineHeight = 26.sp, letterSpacing = (-0.015).em)
    val BodyLg = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Normal, fontSize = 15.sp, lineHeight = 24.sp, letterSpacing = (-0.01).em)
    val BodyMd = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Normal, fontSize = 14.sp, lineHeight = 20.sp, letterSpacing = (-0.005).em)
    val BodySm = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Normal, fontSize = 13.sp, lineHeight = 18.sp)
    val Label = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Medium, fontSize = 13.sp, lineHeight = 16.sp, letterSpacing = (-0.01).em)
    val Section = TextStyle(fontFamily = InterFamily, fontWeight = FontWeight.Medium, fontSize = 11.sp, lineHeight = 16.sp, letterSpacing = 0.04.em)
}

private val JarvisColorScheme = darkColorScheme(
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

private val JarvisTypography = Typography(
    displaySmall = JType.HeadlineXl, headlineLarge = JType.HeadlineXl, headlineMedium = JType.HeadlineLg,
    headlineSmall = JType.HeadlineMd, titleLarge = JType.HeadlineMd, titleMedium = JType.BodyLg.copy(fontWeight = FontWeight.Medium),
    titleSmall = JType.Label, bodyLarge = JType.BodyLg, bodyMedium = JType.BodyMd, bodySmall = JType.BodySm,
    labelLarge = JType.Label, labelMedium = JType.Section, labelSmall = JType.Section,
)

/** The app is dark by design (the redesign has one theme, like the Jarvis HUD). */
@Composable
fun JarvisTheme(content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = JarvisColorScheme, typography = JarvisTypography, content = content)

/** The Iris mark (the logo), and the state of the voice: full colour when [active], muted grey when not. */
@Composable
fun JarvisCore(size: Dp = 28.dp, active: Boolean = true, modifier: Modifier = Modifier) {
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
        JarvisCore(30.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = JType.HeadlineXl, color = JColors.Text, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (subtitle != null) Text(subtitle, style = JType.BodySm, color = JColors.TextMuted, maxLines = 2)
        }
        trailing?.invoke(this)
    }
}

/** Primary (cyan fill), secondary (card fill) and danger buttons, 8 dp corners, 48 dp tall. */
@Composable
fun PrimaryButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true,
                  icon: (@Composable () -> Unit)? = null) =
    Button(onClick, modifier.height(48.dp), enabled = enabled, shape = RoundedCornerShape(8.dp),
        colors = ButtonDefaults.buttonColors(containerColor = JColors.Cyan, contentColor = JColors.OnCyan,
            disabledContainerColor = JColors.CardHighest, disabledContentColor = JColors.TextFaint)) {
        if (icon != null) { icon(); Spacer(Modifier.width(8.dp)) }
        Text(text, style = JType.Label.copy(fontSize = 15.sp))
    }

@Composable
fun SecondaryButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true,
                    danger: Boolean = false, icon: (@Composable () -> Unit)? = null) =
    OutlinedButton(onClick, modifier.height(48.dp), enabled = enabled, shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, JColors.Line),
        colors = ButtonDefaults.outlinedButtonColors(containerColor = JColors.CardHigh,
            contentColor = if (danger) JColors.Red else JColors.Text)) {
        if (icon != null) { icon(); Spacer(Modifier.width(8.dp)) }
        Text(text, style = JType.Label.copy(fontSize = 15.sp))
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
