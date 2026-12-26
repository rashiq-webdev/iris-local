package com.jarvis.local.help

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.sizeIn
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Shield
import androidx.compose.material3.HorizontalDivider
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.compose.material.icons.automirrored.outlined.HelpOutline
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.jarvis.local.Branding
import com.jarvis.local.JColors
import com.jarvis.local.JType
import com.jarvis.local.PrimaryButton
import com.jarvis.local.SecondaryButton
import com.jarvis.local.SectionLabel
import com.jarvis.local.StatusChip
import com.jarvis.local.Tone
import com.jarvis.local.companion.FeatureTarget
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** The IRIS primary colour (#22D3EE), kept here so the shared design file stays untouched by this lane. */
internal val HelpPrimary get() = JColors.Cyan
private val OnPrimary get() = JColors.OnCyan

/**
 * The floating in-app Help button: a small round button inside the app's own window (no overlay permission). The
 * shell passes it to `Scaffold(floatingActionButton = ...)`.
 */
@Composable
fun HelpFloatingButton(onClick: () -> Unit, modifier: Modifier = Modifier) {
    Surface(onClick, modifier.size(44.dp).semantics { contentDescription = Branding.HELP }, shape = CircleShape, color = HelpPrimary,
        contentColor = OnPrimary, shadowElevation = 4.dp) {
        Box(contentAlignment = Alignment.Center) { Icon(Icons.AutoMirrored.Outlined.HelpOutline, contentDescription = null, modifier = Modifier.size(24.dp)) }
    }
}

/**
 * The Help sheet. [tab] is the shell tab the reader came from (home, ai, devices, activity, settings) and only picks
 * the suggestions. [onNavigate] receives a [FeatureTarget] that came out of [HelpRegistry.resolve]: the shell opens it
 * with its own tab switch or [com.jarvis.local.companion.FeatureIntents]. Article text is shown as plain [Text].
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HelpSheet(tab: String?, onDismiss: () -> Unit, onNavigate: (FeatureTarget) -> Unit, onPrivacy: (() -> Unit)? = null) {
    val context = LocalContext.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val index by produceState<HelpSearchIndex?>(null) { value = withContext(Dispatchers.Default) { HelpKbLoader.load(context) } }
    var session by remember { mutableStateOf(HelpSession()) }
    var query by rememberSaveable { mutableStateOf("") }
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = sheetState, containerColor = JColors.Ground, contentColor = JColors.Text) {
        // Inside the sheet: it is its own window and handles Back itself, so a handler outside never ran (usability finding).
        BackHandler(enabled = session.canGoBack) { session = session.back() }
        Column(Modifier.fillMaxHeight(0.92f).navigationBarsPadding().padding(horizontal = 16.dp)) {
            HelpHeader(session, onBack = { session = session.back() }, onLang = { session = session.withLang(it) }, onClose = onDismiss)
            Spacer(Modifier.size(8.dp))
            SearchField(query, onChange = { query = it }, onSearch = { session = session.search(query) },
                onClear = { query = ""; session = session.search("") })
            Spacer(Modifier.size(8.dp))
            val ready = index
            if (ready == null) Text("Loading help...", style = JType.BodyMd, color = JColors.TextMuted)
            else Column(Modifier.weight(1f)) {
                Box(Modifier.weight(1f)) { HelpBody(ready, tab, session, onSession = { session = it }, onNavigate = onNavigate) }
                if (onPrivacy != null && session.page == HelpPage.Home) {
                    Spacer(Modifier.size(8.dp))
                    Surface(onPrivacy, Modifier.fillMaxWidth().padding(bottom = 12.dp), shape = RoundedCornerShape(12.dp), color = JColors.Card,
                        border = BorderStroke(1.dp, JColors.Line)) {
                        Row(Modifier.padding(horizontal = 16.dp, vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Filled.Shield, contentDescription = null, tint = JColors.Cyan, modifier = Modifier.size(20.dp))
                            Spacer(Modifier.width(12.dp))
                            Text("Privacy and troubleshooting", style = JType.BodyLg.copy(fontWeight = FontWeight.Medium), color = JColors.Text,
                                modifier = Modifier.weight(1f))
                            Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = JColors.TextMuted)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HelpHeader(session: HelpSession, onBack: () -> Unit, onLang: (String) -> Unit, onClose: () -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        if (session.canGoBack) {
            IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back", tint = JColors.Text) }
        }
        Column(Modifier.weight(1f)) {
            Text("Help and FAQ", style = JType.HeadlineMd.copy(fontSize = 20.sp, lineHeight = 28.sp), color = JColors.Text, maxLines = 1,
                overflow = TextOverflow.Ellipsis, modifier = Modifier.semantics { heading() })
            Text("Settings > Help and FAQ", style = JType.BodySm.copy(fontSize = 12.sp), color = JColors.TextMuted, maxLines = 1)
        }
        IconButton(onClose) { Icon(Icons.Filled.Close, contentDescription = "Close help", tint = JColors.TextMuted) }
    }
    // The state and language chips get their own row so the title and its breadcrumb are never squeezed.
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        StatusChip("Works offline", Tone.Info, dot = false)
        Spacer(Modifier.weight(1f))
        LangChip("EN", session.lang == "en") { onLang("en") }
        Spacer(Modifier.width(4.dp))
        LangChip("\u0BA4\u0BAE\u0BBF\u0BB4\u0BCD", session.lang == "ta") { onLang("ta") }
    }
}

@Composable
private fun LangChip(text: String, selected: Boolean, onClick: () -> Unit) {
    // The pill looks the same; the area that takes the tap around it is 48 dp, and a screen reader hears which one is chosen.
    Box(Modifier.sizeIn(minWidth = 48.dp, minHeight = 48.dp).clip(CircleShape)
        .selectable(selected, role = androidx.compose.ui.semantics.Role.RadioButton, onClick = onClick),
        contentAlignment = Alignment.Center) {
        Box(Modifier.clip(CircleShape).background(if (selected) HelpPrimary else JColors.CardHigh)
            .padding(horizontal = 10.dp, vertical = 6.dp)) {
            Text(text, style = JType.Label, color = if (selected) OnPrimary else JColors.TextMuted)
        }
    }
}

@Composable
private fun SearchField(value: String, onChange: (String) -> Unit, onSearch: () -> Unit, onClear: () -> Unit) {
    val keyboard = LocalSoftwareKeyboardController.current
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(JColors.Card).border(1.dp, JColors.Line, RoundedCornerShape(8.dp))
        .padding(horizontal = 12.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Filled.Search, contentDescription = null, tint = JColors.TextFaint)
        Spacer(Modifier.width(8.dp))
        Box(Modifier.weight(1f)) {
            if (value.isEmpty()) Text("Search help topics", style = JType.BodyLg, color = JColors.TextFaint)
            BasicTextField(value, { onChange(it.take(HelpText.MAX_QUERY_CHARS)) }, singleLine = true,
                textStyle = JType.BodyLg.copy(color = JColors.Text), cursorBrush = SolidColor(HelpPrimary),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { keyboard?.hide(); onSearch() }), modifier = Modifier.fillMaxWidth())
        }
        if (value.isNotEmpty()) IconButton(onClear, Modifier.size(24.dp)) { Icon(Icons.Filled.Close, contentDescription = "Clear search", tint = JColors.TextMuted) }
    }
}

@Composable
private fun HelpBody(index: HelpSearchIndex, tab: String?, session: HelpSession, onSession: (HelpSession) -> Unit, onNavigate: (FeatureTarget) -> Unit) {
    val open: (String) -> Unit = { onSession(session.push(HelpPage.Article(it))) }
    when (val page = session.page) {
        HelpPage.Home -> HomePage(index, tab, session.lang, open, onCheck = { onSession(session.push(HelpPage.Check(it))) },
            onCategory = { onSession(session.push(HelpPage.Results("", it))) })
        is HelpPage.Results -> ResultsPage(index, page, session.lang, open)
        is HelpPage.Article -> ArticlePage(index, page.id, session.lang, open,
            onCheck = { onSession(session.push(HelpPage.Check(it))) }, onNavigate = onNavigate)
        is HelpPage.Check -> CheckPage(page, onChange = { onSession(session.replaceTop(it)) }, onOpenArticle = open, onNavigate = onNavigate)
    }
}

@Composable
private fun HomePage(index: HelpSearchIndex, tab: String?, lang: String, open: (String) -> Unit, onCheck: (String) -> Unit, onCategory: (String) -> Unit) {
    val suggestions = remember(index, tab, lang) { HelpHome.suggestions(index, tab, lang) }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        // Found by the usability personas: nothing on Help home said how to connect the phone in the first place.
        if (index.kb["con.pair-phone"] != null) {
            item { SectionLabel("Start here") }
            item { Group { RowCard("Connect your phone to your PC", "Step by step", onClick = { open("con.pair-phone") }) } }
        }
        item { SectionLabel("On this screen") }
        item { Group { suggestions.forEachIndexed { i, h -> if (i > 0) RowDivider(); HitCard(h, open) } } }
        item { SectionLabel("Fix a problem") }
        item {
            Group {
                HelpFlows.FLOW_IDS.forEachIndexed { i, id ->
                    if (i > 0) RowDivider()
                    RowCard(HelpFlows.titleOf(id).orEmpty(), "Check this phone", onClick = { onCheck(id) })
                }
            }
        }
        item { SectionLabel("Browse") }
        item {
            Group {
                HelpHome.categories(index).forEachIndexed { i, c ->
                    if (i > 0) RowDivider()
                    RowCard(HelpHome.CATEGORY_LABELS[c] ?: c, null, onClick = { onCategory(c) })
                }
            }
        }
        item { Spacer(Modifier.size(24.dp)) }
    }
}

@Composable
private fun ResultsPage(index: HelpSearchIndex, page: HelpPage.Results, lang: String, open: (String) -> Unit) {
    val hits = remember(index, page, lang) {
        if (page.category != null) HelpHome.browse(index, page.category, lang)
        else index.search(page.query, lang, HelpContext(platform = "android"), HelpFilters(platform = "android"), limit = 12)
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { SectionLabel(if (page.category != null) HelpHome.CATEGORY_LABELS[page.category] ?: "Articles" else "Results") }
        if (hits.isEmpty()) item {
            Text("Nothing found. Try other words, for example what you see or what you wanted to do.", style = JType.BodyMd, color = JColors.TextMuted)
        }
        if (hits.isNotEmpty()) item { Group { hits.forEachIndexed { i, h -> if (i > 0) RowDivider(); HitCard(h, open) } } }
        item { Spacer(Modifier.size(24.dp)) }
    }
}

@Composable
private fun HitCard(hit: HelpHit, open: (String) -> Unit) {
    val note = when {
        hit.tamilFallback -> "Tamil version not available, showing English"
        hit.languageShown != "en" && !hit.tamilReviewed -> "Tamil text not yet reviewed"
        else -> null
    }
    RowCard(hit.title, hit.summary, onClick = { open(hit.id) }, badge = if (hit.experimental) "Experimental" else null, note = note)
}

/** One hairline card holding a list of rows, like the FAQ list of the design. */
@Composable
private fun Group(content: @Composable () -> Unit) {
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
        Column { content() }
    }
}

@Composable
private fun RowDivider() = HorizontalDivider(color = JColors.Line)

/** One row of a [Group]: title (and a short line under it), a chevron on the right. */
@Composable
private fun RowCard(title: String, subtitle: String?, onClick: () -> Unit, badge: String? = null, note: String? = null) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, style = JType.BodyMd.copy(fontWeight = FontWeight.Medium), color = JColors.Text, maxLines = 3)
            if (!subtitle.isNullOrEmpty()) Text(subtitle, style = JType.BodySm, color = JColors.TextMuted, maxLines = 3, overflow = TextOverflow.Ellipsis)
            if (badge != null) StatusChip(badge, Tone.Warn)
            if (note != null) Text(note, style = JType.BodySm, color = JColors.Amber)
        }
        Spacer(Modifier.width(8.dp))
        Icon(Icons.Filled.KeyboardArrowDown, contentDescription = null, tint = JColors.TextMuted)
    }
}

@Composable
private fun ArticlePage(index: HelpSearchIndex, id: String, lang: String, open: (String) -> Unit, onCheck: (String) -> Unit, onNavigate: (FeatureTarget) -> Unit) {
    val article = index.kb[id]
    if (article == null) { Text("This article is not available.", style = JType.BodyMd, color = JColors.TextMuted); return }
    val view = remember(article, lang) { article.render(lang) }
    val related = remember(index, id, lang) { index.related(id, lang, 4, HelpFilters(platform = "android")) }
    val actions = remember(article) { article.navActions.mapNotNull { e -> HelpRegistry.resolve(e)?.let { e to it } } }
    val flow = HelpFlows.flowForArticle(view.flowId)
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Text(view.part.title, style = JType.HeadlineMd, color = JColors.Text) }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (view.experimental) StatusChip("Experimental", Tone.Warn)
                view.notice?.let { StatusChip(if (it == HelpNotice.TAMIL_UNAVAILABLE) "Showing English" else "Tamil not yet reviewed", Tone.Warn, dot = false) }
            }
        }
        view.notice?.let { notice ->
            item {
                Text(if (notice == HelpNotice.TAMIL_UNAVAILABLE) "There is no Tamil version of this article yet, so the English text is shown."
                else "This Tamil text has not been reviewed by a native speaker yet. The English text is the reference.",
                    style = JType.BodySm, color = JColors.Amber)
            }
        }
        if (view.part.summary.isNotEmpty()) item { Text(view.part.summary, style = JType.BodyLg, color = JColors.TextMuted) }
        if (view.part.body.isNotEmpty()) item { Text(view.part.body, style = JType.BodyMd, color = JColors.Text) }
        if (view.part.steps.isNotEmpty()) {
            item { SectionLabel("Steps") }
            items(view.part.steps.withIndex().toList(), key = { "s${it.index}" }) { (i, step) ->
                Row { Text("${i + 1}.", style = JType.BodyMd, color = HelpPrimary, modifier = Modifier.width(26.dp)); Text(step, style = JType.BodyMd, color = JColors.Text) }
            }
        }
        if (view.part.troubleshooting.isNotEmpty()) {
            item { SectionLabel("If it still does not work") }
            items(view.part.troubleshooting.withIndex().toList(), key = { "t${it.index}" }) { (_, tip) ->
                Row { Text("\u2022", style = JType.BodyMd, color = HelpPrimary, modifier = Modifier.width(18.dp)); Text(tip, style = JType.BodyMd, color = JColors.Text) }
            }
        }
        if (actions.isNotEmpty() || flow != null) {
            item { SectionLabel("Do it now") }
            items(actions.map { it.first to it.second }, key = { "a-${it.first.action}-${it.first.params}" }) { (entry, target) ->
                SecondaryButton(HelpRegistry.label(entry, if (view.languageShown == "ta") "ta" else "en"), { onNavigate(target) }, Modifier.fillMaxWidth())
            }
            if (flow != null) item { PrimaryButton("Check this phone", { onCheck(flow) }, Modifier.fillMaxWidth()) }
        }
        if (related.isNotEmpty()) {
            item { SectionLabel("Related") }
            items(related, key = { "r-${it.id}" }) { HitCard(it, open) }
        }
        item { Spacer(Modifier.size(24.dp)) }
    }
}

@Composable
private fun CheckPage(page: HelpPage.Check, onChange: (HelpPage.Check) -> Unit, onOpenArticle: (String) -> Unit, onNavigate: (FeatureTarget) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val title = HelpFlows.titleOf(page.flowId).orEmpty()
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Text(title, style = JType.HeadlineMd, color = JColors.Text) }
        when (page.phase) {
            HelpPage.Check.Phase.ASK -> {
                item {
                    Text("This looks at a few settings of this phone: the microphone permission, \"Display over other apps\", battery " +
                        "optimisation and whether the phone has a network. It reads nothing else and sends nothing anywhere. " +
                        "Facts it cannot see here are shown as unknown.", style = JType.BodyMd, color = JColors.TextMuted)
                }
                item {
                    PrimaryButton("Look at this phone", {
                        scope.launch {
                            val snapshot = withContext(Dispatchers.Default) { HelpDiagnostics.collect(context) }
                            onChange(page.copy(phase = HelpPage.Check.Phase.PREVIEW, snapshot = snapshot))
                        }
                    }, Modifier.fillMaxWidth())
                }
            }
            HelpPage.Check.Phase.PREVIEW -> {
                item { Text("This is everything the check will use:", style = JType.BodyMd, color = JColors.TextMuted) }
                val entries = page.snapshot?.entries().orEmpty()
                if (entries.isEmpty()) item { Text("Nothing could be read.", style = JType.BodyMd, color = JColors.Text) }
                items(entries, key = { it.first }) { (name, value) ->
                    Row(Modifier.fillMaxWidth()) {
                        Text(name, style = JType.BodyMd, color = JColors.TextMuted, modifier = Modifier.weight(1f))
                        Text(value, style = JType.BodyMd, color = JColors.Text)
                    }
                }
                item { PrimaryButton("Run the checks", { onChange(page.copy(phase = HelpPage.Check.Phase.RESULT)) }, Modifier.fillMaxWidth()) }
                item { SecondaryButton("Cancel", { onChange(page.copy(phase = HelpPage.Check.Phase.ASK, snapshot = null)) }, Modifier.fillMaxWidth()) }
            }
            HelpPage.Check.Phase.RESULT -> {
                val result = HelpFlows.run(page.flowId, page.snapshot ?: HelpSnapshot.from(null))
                item {
                    val (text, tone) = when (result.outcome) {
                        "problem_found" -> "Found something" to Tone.Danger
                        "expected_behavior" -> "This is expected" to Tone.Info
                        "all_checks_passed" -> "All checks passed" to Tone.Ok
                        else -> "Could not tell" to Tone.Warn
                    }
                    StatusChip(text, tone)
                }
                items(result.steps, key = { it.id }) { step ->
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(step.question, style = JType.Label, color = JColors.Text)
                        Text(step.explanation, style = JType.BodySm, color = when (step.status) {
                            HelpStatus.OK -> JColors.Green; HelpStatus.PROBLEM -> JColors.Red
                            HelpStatus.EXPECTED -> JColors.CyanSoft; HelpStatus.UNKNOWN -> JColors.TextFaint
                        })
                    }
                }
                if (result.nextActions.isNotEmpty()) {
                    item { SectionLabel("What to do") }
                    items(result.nextActions.withIndex().toList(), key = { "n${it.index}" }) { (_, action) ->
                        when (action) {
                            is HelpAction.Say -> Text(action.text, style = JType.BodyMd, color = JColors.Text)
                            is HelpAction.Nav -> HelpRegistry.resolve(action.entry)?.let { target ->
                                SecondaryButton(HelpRegistry.label(action.entry, "en"), { onNavigate(target) }, Modifier.fillMaxWidth())
                            }
                        }
                    }
                }
                result.notes.forEach { note -> item { Text(note, style = JType.BodySm, color = JColors.TextFaint) } }
                item { SecondaryButton("Read the article", { onOpenArticle(result.articleId) }, Modifier.fillMaxWidth()) }
            }
        }
        item { Spacer(Modifier.size(24.dp)) }
    }
}
