package com.jarvis.local

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge

/** The standalone AI Hub screen (the AI tab in the app shell shows the same hub); logic lives in [AiHubHost]. */
class AiHubActivity : ComponentActivity() {
    private val host by lazy { AiHubHost(this) { !isDestroyed && !isFinishing } }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        enableEdgeToEdge(
            statusBarStyle = androidx.activity.SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
        )
        setContent { AiHubContent(host, onBack = ::finish) }
    }

    override fun onResume() { super.onResume(); host.resume() }
    override fun onPause() { super.onPause(); host.pause() }
}

/** The AI Hub wired to its [host]; [onBack] null hides the back arrow (the AI tab has none). */
@androidx.compose.runtime.Composable
internal fun AiHubContent(host: AiHubHost, onBack: (() -> Unit)?, modifier: androidx.compose.ui.Modifier = androidx.compose.ui.Modifier) {
    AiHubScreen(
        state = host.ui,
        onBack = onBack,
        onRefresh = { host.loadHub() },
        onGet = host::askDownload,
        onCancelDownload = host::cancelDownload,
        onRetryDownload = host::retryDownload,
        onDelete = host::askDelete,
        onChoose = host::chooseModel,
        onUseCommunity = host::askUseCommunity,
        onConfirm = host::confirmed,
        onDismissConfirm = { host.confirm(null) },
        onOpenLink = host::openLink,
        modifier = modifier,
    )
}
