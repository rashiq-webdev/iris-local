package com.jarvis.local

import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Files on the PC as a native screen (it used to be a panel of the PC's web page): the folders the owner shared at the
 * PC, browse, preview and download. Read-only here: the PC decides what each folder allows, and sending files to the PC
 * stays the share sheet's job. Names are drawn as text only.
 */
@Composable
internal fun PcFilesScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var shares by remember { mutableStateOf<PcFilesClient.Result<List<PcFilesClient.Share>>?>(null) }
    var share by remember { mutableStateOf<PcFilesClient.Share?>(null) }
    var path by remember { mutableStateOf("") }
    var listing by remember { mutableStateOf<PcFilesClient.Result<PcFilesClient.Listing>?>(null) }
    var preview by remember { mutableStateOf<Pair<String, PcFilesClient.Result<PcFilesClient.Preview>>?>(null) }
    var reload by remember { mutableStateOf(0) }
    var downloading by remember { mutableStateOf(setOf<String>()) }  // files being fetched now: their button shows a spinner and rests

    LaunchedEffect(reload) {
        shares = withContext(Dispatchers.IO) { PcFilesClient.shares(context) }
        val ok = shares as? PcFilesClient.Result.Ok
        if (share == null && ok != null && ok.value.size == 1) share = ok.value.first()
    }
    LaunchedEffect(share, path, reload) {
        val current = share ?: return@LaunchedEffect
        listing = null
        listing = withContext(Dispatchers.IO) { PcFilesClient.list(context, current.id, path) }
    }

    val single = (shares as? PcFilesClient.Result.Ok)?.value?.size == 1
    val canGoUp = share != null && (path.isNotEmpty() || !single)
    BackHandler(enabled = preview != null || canGoUp) {
        when {
            preview != null -> preview = null
            path.isNotEmpty() -> path = path.substringBeforeLast('/', "")
            else -> share = null
        }
    }

    Column(modifier.fillMaxSize().background(JColors.Ground)) {
        IrisHeader(onBack = {
            when {
                preview != null -> preview = null
                path.isNotEmpty() -> path = path.substringBeforeLast('/', "")
                share != null && !single -> share = null
                else -> onBack()
            }
        })
        Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("Files on the PC", style = JType.HeadlineXl, color = JColors.Text, modifier = Modifier.semantics { heading() })
            Text(
                when {
                    share == null -> "Folders you shared at the PC."
                    path.isEmpty() -> share!!.name
                    else -> share!!.name + " / " + path.replace("/", " / ")
                },
                style = JType.BodyMd, color = JColors.TextMuted, maxLines = 2, overflow = TextOverflow.Ellipsis,
            )
            if (share == null) Text(
                "To send a file to the PC: open it in another app, tap Share, and choose ${Branding.ASSISTANT}.",
                style = JType.BodyMd, color = JColors.TextMuted,
            )
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            val sharesNow = shares
            val pv = preview
            when {
                pv != null -> PreviewPane(pv.first, pv.second) { preview = null }
                sharesNow == null -> Notice("Loading…")
                sharesNow is PcFilesClient.Result.Err -> ErrorPane(sharesNow.message) { reload++ }
                share == null -> {
                    val list = (sharesNow as PcFilesClient.Result.Ok).value
                    if (list.isEmpty()) Notice("No folders are shared with this phone yet. Share a folder in the desktop app: Devices > Files.")
                    else LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        items(list) { s ->
                            FileRow(Icons.Outlined.Folder, s.name, if (s.write) "Shared folder" else "Shared folder · read-only") { share = s; path = "" }
                        }
                    }
                }
                else -> when (val l = listing) {
                    null -> Notice("Loading…")
                    is PcFilesClient.Result.Err -> ErrorPane(l.message) { reload++ }
                    is PcFilesClient.Result.Ok -> if (l.value.items.isEmpty()) Notice("This folder is empty.") else LazyColumn(
                        Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        items(l.value.items) { item ->
                            val full = if (path.isEmpty()) item.name else path + "/" + item.name
                            if (item.dir) FileRow(Icons.Outlined.Folder, item.name, "Folder") { path = full }
                            else FileRow(
                                if (isImage(item.name)) Icons.Outlined.Image else Icons.Outlined.Description, item.name,
                                PcFilesClient.sizeText(item.size) + if (item.cloud) " · online-only (OneDrive fetches it first)" else "",
                                actions = {
                                    SmallAction(Icons.Outlined.Visibility, "Preview ${item.name}") {
                                        preview = full to PcFilesClient.Result.Ok(PcFilesClient.Preview.Text("Loading…", false))
                                        scope.launch {
                                            val result = withContext(Dispatchers.IO) { PcFilesClient.preview(context, share!!.id, full) }
                                            if (preview?.first == full) preview = full to result
                                        }
                                    }
                                    SmallAction(Icons.Outlined.Download, if (full in downloading) "Downloading ${item.name}" else "Download ${item.name}",
                                        busy = full in downloading) {
                                        Toast.makeText(context, "Downloading ${item.name}…", Toast.LENGTH_SHORT).show()
                                        downloading = downloading + full
                                        scope.launch {
                                            val message = try {
                                                withContext(Dispatchers.IO) { PcFilesClient.download(context, share!!.id, full, item.name, item.size) }
                                            } finally { downloading = downloading - full }
                                            Toast.makeText(context, message, Toast.LENGTH_LONG).show()
                                        }
                                    }
                                },
                            ) { }
                        }
                        if (l.value.truncated) item { Text("Showing the first 2000 items.", style = JType.BodySm, color = JColors.TextFaint) }
                    }
                }
            }
        }
    }
}

private fun isImage(name: String) = name.substringAfterLast('.', "").lowercase() in setOf("jpg", "jpeg", "png", "gif", "webp", "bmp")

@Composable
private fun FileRow(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, detail: String,
                    actions: (@Composable () -> Unit)? = null, onClick: () -> Unit) {
    Surface(
        Modifier.fillMaxWidth().then(if (actions == null) Modifier.clickable(onClick = onClick) else Modifier),
        shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line),
    ) {
        Row(Modifier.padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Icon(icon, null, tint = JColors.Cyan, modifier = Modifier.size(24.dp))
            Column(Modifier.weight(1f)) {
                Text(title, style = JType.BodyMd, color = JColors.Text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                if (detail.isNotEmpty()) Text(detail, style = JType.BodySm, color = JColors.TextMuted, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
            actions?.invoke()
        }
    }
}

@Composable
private fun SmallAction(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, busy: Boolean = false, onClick: () -> Unit) {
    Box(Modifier.size(48.dp).clip(CircleShape).clickable(enabled = !busy, role = Role.Button, onClick = onClick)
        .semantics { contentDescription = label }, contentAlignment = Alignment.Center) {
        // The spinner turns only while this one file is being fetched.
        if (busy) CircularProgressIndicator(Modifier.size(22.dp), color = JColors.Cyan, strokeWidth = 2.dp)
        else Icon(icon, contentDescription = null, tint = JColors.Text, modifier = Modifier.size(22.dp))
    }
}

@Composable
private fun Notice(text: String) {
    Box(Modifier.fillMaxSize().padding(24.dp), contentAlignment = Alignment.Center) {
        Text(text, style = JType.BodyMd, color = JColors.TextMuted, textAlign = TextAlign.Center)
    }
}

@Composable
private fun ErrorPane(message: String, onRetry: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(message, style = JType.BodyMd, color = JColors.Text, textAlign = TextAlign.Center)
        Spacer(Modifier.height(12.dp))
        SecondaryButton("Try again", onRetry)
    }
}

@Composable
private fun PreviewPane(name: String, result: PcFilesClient.Result<PcFilesClient.Preview>, onClose: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(name.substringAfterLast('/'), style = JType.HeadlineMd, color = JColors.Text, modifier = Modifier.weight(1f),
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            SmallAction(Icons.Outlined.Close, "Close preview", onClick = onClose)
        }
        Surface(Modifier.fillMaxWidth().weight(1f), shape = RoundedCornerShape(12.dp), color = JColors.Card, border = BorderStroke(1.dp, JColors.Line)) {
            when (result) {
                is PcFilesClient.Result.Err -> Notice(result.message)
                is PcFilesClient.Result.Ok -> when (val p = result.value) {
                    is PcFilesClient.Preview.Image -> {
                        val bitmap = remember(p) { android.graphics.BitmapFactory.decodeByteArray(p.jpeg, 0, p.jpeg.size) }
                        if (bitmap == null) Notice("No preview.")
                        else Image(bitmap.asImageBitmap(), name, Modifier.fillMaxSize().padding(8.dp), contentScale = ContentScale.Fit)
                    }
                    is PcFilesClient.Preview.Text -> Text(
                        p.text + if (p.truncated) "\n…" else "", style = JType.BodySm, color = JColors.Text,
                        modifier = Modifier.verticalScroll(rememberScrollState()).padding(12.dp),
                    )
                    PcFilesClient.Preview.None -> Notice("No preview for this kind of file.")
                }
            }
        }
    }
}
