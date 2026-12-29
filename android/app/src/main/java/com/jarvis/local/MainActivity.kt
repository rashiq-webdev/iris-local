package com.jarvis.local

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.core.content.ContextCompat
import org.json.JSONObject
import kotlin.concurrent.thread

internal object NativeDefault {
    /** The redesigned native screens are the app (owner, 2026-12-02: "always use this new design"). This HUD page opens
     *  only for what it alone does: a link (pairing), a panel the native screens ask for (PC screen, PC tools, Iris
     *  Live), or pairing a phone that isn't paired yet. Launcher taps and notification taps go to the native screens. */
    fun shouldOpen(paired: Boolean, hasData: Boolean, tab: String?) = paired && !hasData && tab == null
}

/** What a scanned (or pasted) pairing link leads to, after the owner confirms it. */
internal object ScanPlan {
    enum class Next {
        /** The link holds the secret: pair with it at the link's own addresses (their certificate is in the link too). */
        PAIR_THERE,
        /** The secret alone: pair at the address the app has. */
        PAIR_HERE,
        /** The secret alone and no address: this phone can't know where the PC is. */
        NO_ADDRESS,
        /** An address only: the 6 digits are typed next. */
        TYPE_CODE,
    }

    fun of(link: PairLink, hasAddress: Boolean): Next = when {
        link.isV2 -> if (link.secret.isNotEmpty()) Next.PAIR_THERE else Next.TYPE_CODE
        hasAddress -> Next.PAIR_HERE
        else -> Next.NO_ADDRESS
    }
}

/**
 * The Iris window: the same HUD as the call page, full screen. Sign in once with the call PIN; the app then gets
 * its own device key and signs itself in with it (web sign-ins end whenever the PC's server restarts).
 */
class MainActivity : Activity() {
    companion object {
        private const val SPEECH_REQUEST = 41; private const val FILE_REQUEST = 42; private const val MIRROR_REQUEST = 43
        private const val BLUETOOTH_REQUEST = 46

        /** A tab asked for by this app's own native screens. In memory, never an intent extra: MainActivity is the
         *  exported launcher, so another app could add an extra (e.g. "screen" would start live viewing). */
        @Volatile internal var internalTab: String? = null

        internal fun takeTab(): String? = internalTab.also { internalTab = null }
            ?.takeIf { it == "screen" || it == "pc" || it == "home" || it == "live" }
    }
    private var fileCallback: android.webkit.ValueCallback<Array<android.net.Uri>>? = null
    private lateinit var web: WebView
    private val callAudio by lazy { CallAudio(this) }
    private var registering = false
    private var feedFullscreen = false
    private var pendingTab: String? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingTab = takeTab()
        if (savedInstanceState == null && openNativeFirst(intent, pendingTab)) return
        // Test builds only: lets the PC inspect this page (chrome://inspect) to check touch gestures.
        if (BuildConfig.DEBUG) WebView.setWebContentsDebuggingEnabled(true)
        web = WebView(this)
        // Android 15 draws apps edge to edge: keep the HUD clear of the status bar, the camera notch and the
        // navigation bar by padding a dark container by exactly those areas.
        val frame = android.widget.FrameLayout(this).apply { setBackgroundColor(if ((resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK) == android.content.res.Configuration.UI_MODE_NIGHT_YES) 0xFF080F1D.toInt() else 0xFFF1F5F9.toInt()) }
        frame.addView(web, android.widget.FrameLayout.LayoutParams(
            android.widget.FrameLayout.LayoutParams.MATCH_PARENT, android.widget.FrameLayout.LayoutParams.MATCH_PARENT))
        androidx.core.view.ViewCompat.setOnApplyWindowInsetsListener(frame) { view, insets ->
            val safe = insets.getInsets(androidx.core.view.WindowInsetsCompat.Type.systemBars()
                    or androidx.core.view.WindowInsetsCompat.Type.displayCutout()
                    or androidx.core.view.WindowInsetsCompat.Type.ime())
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom)
            androidx.core.view.WindowInsetsCompat.CONSUMED
        }
        setContentView(frame)
        CookieManager.getInstance().setAcceptCookie(true)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
        }
        web.webChromeClient = object : WebChromeClient() {
            // The page's "Upload" button (PC files, Connect C5): the system file picker; only the PC's own pages.
            override fun onShowFileChooser(view: WebView, callback: android.webkit.ValueCallback<Array<android.net.Uri>>,
                                           params: FileChooserParams): Boolean {
                if (!Iris.trustedPage(view.url)) return false
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                val pick = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
                return try {
                    startActivityForResult(pick, FILE_REQUEST)
                    true
                } catch (_: Exception) {
                    fileCallback = null
                    false
                }
            }

            override fun onPermissionRequest(request: PermissionRequest) {
                // The HUD's own call button uses the microphone too.
                if (hasPermission(Manifest.permission.RECORD_AUDIO)) request.grant(request.resources) else request.deny()
            }
        }
        web.webViewClient = object : WebViewClient() {
            // Only the PC's pages (and the app's own) load here, because they get the JarvisApp / JarvisPhone
            // bridges (ask, keys, contacts, phone control). Any other link opens in the phone's browser (v2 2.8).
            override fun shouldOverrideUrlLoading(view: WebView, request: android.webkit.WebResourceRequest): Boolean {
                val url = request.url.toString()
                if (Iris.trustedPage(url)) return false
                val host = request.url.host
                if (host == "127.0.0.1" || host == "localhost" || host == "::1" || host == "[::1]") return true  // never another local server
                if (request.isForMainFrame && (url.startsWith("https://") || url.startsWith("http://"))) {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url)))
                    } catch (_: Exception) { }
                }
                return true
            }

            // Cleartext is allowed to 127.0.0.1 for the proxy and nothing else may use it: a request to any other plain-http
            // address (another app's local server) is blocked, so the proxy's secret cookie is never sent to it.
            override fun shouldInterceptRequest(view: WebView, request: android.webkit.WebResourceRequest):
                android.webkit.WebResourceResponse? {
                val url = request.url
                if (url.scheme.equals("http", ignoreCase = true) && !LanWeb.owns(url.toString())) {
                    return android.webkit.WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(),
                        java.io.ByteArrayInputStream(ByteArray(0)))
                }
                return null
            }

            override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
                if (!Iris.trustedPage(url)) {  // a navigation that slipped past the check above: never keep it
                    view.stopLoading()
                    openIris()
                }
            }

            override fun onReceivedHttpError(view: WebView, request: android.webkit.WebResourceRequest,
                                             errorResponse: android.webkit.WebResourceResponse) {
                if (request.isForMainFrame && LanWeb.owns(request.url.toString()) &&
                    errorResponse.statusCode in listOf(401, 403, 502, 503, 504)) {
                    runOnUiThread { lanFallback("the home network answered ${errorResponse.statusCode}") }
                }
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (url.startsWith("http")) retryDelay = 3_000L  // reached the PC: next outage starts fresh
                if (LanWeb.owns(url)) checkLanPageStarted()
                if (Iris.deviceKey(this@MainActivity) == null) registerDevice()
                openPendingTab()
            }

            // The PC can't be reached (Tailscale reconnecting, PC asleep, Wi-Fi switching): instead of the browser's
            // "Web page not available", say so and keep retrying until it answers.
            override fun onReceivedError(view: WebView, request: android.webkit.WebResourceRequest,
                                         error: android.webkit.WebResourceError) {
                if (!request.isForMainFrame) return
                if (LanWeb.owns(request.url.toString())) {  // the home route is not working: the usual address, not a retry loop
                    runOnUiThread { lanFallback("the page could not be loaded over the home network") }
                    return
                }
                showReconnecting(error.description?.toString() ?: "")
            }
        }
        web.addJavascriptInterface(object {
            /** Iris Live: "earpiece" (default, like a phone call), "speaker", or "off" when the call ends. */
            @android.webkit.JavascriptInterface
            fun callAudio(route: String) = runOnUiThread {
                when (route) {
                    "earpiece" -> { callAudio.start(CallAudio.Route.EARPIECE); askBluetoothForCalls() }
                    "speaker" -> callAudio.start(CallAudio.Route.SPEAKER)
                    else -> callAudio.stop()
                }
            }

            /** What the call uses now: "headset:<name>", "earpiece", "speaker" or "" (shown on the Live page). */
            @android.webkit.JavascriptInterface
            fun callAudioDevice(): String = callAudio.current()

            @android.webkit.JavascriptInterface
            fun micInUse(inUse: Boolean) =
                sendToService(if (inUse) JarvisService.PAGE_MIC_ON else JarvisService.PAGE_MIC_OFF)

            /** This phone: the native overview of switches and permissions (launch brief C5). */
            @android.webkit.JavascriptInterface
            fun openThisPhone() = runOnUiThread {
                startActivity(Intent(this@MainActivity, ThisPhoneActivity::class.java))
            }

            @android.webkit.JavascriptInterface
            fun openNativeApp() = runOnUiThread {
                if (Iris.trustedPage(web.url) && !isFinishing && !isDestroyed) {
                    startActivity(Intent(this@MainActivity, AppShellActivity::class.java))
                }
            }

            /** Phone notifications on the PC (Connect C6): the owner's switch (default off) and Android's access. */
            @android.webkit.JavascriptInterface
            fun notificationState(): String = JSONObject()
                .put("on", JarvisNotifications.enabled(this@MainActivity))
                .put("access", JarvisNotifications.accessGranted(this@MainActivity)).toString()

            @android.webkit.JavascriptInterface
            fun setNotificationSync(on: Boolean) = JarvisNotifications.setEnabled(this@MainActivity, on)

            /** Phone screen on the PC (C8): Android asks for screen-capture consent each time. */
            @android.webkit.JavascriptInterface
            fun startMirror() = runOnUiThread {
                val manager = getSystemService(android.media.projection.MediaProjectionManager::class.java)
                startActivityForResult(manager.createScreenCaptureIntent(), MIRROR_REQUEST)
            }

            @android.webkit.JavascriptInterface
            fun stopMirror() = runOnUiThread {
                startService(Intent(this@MainActivity, MirrorService::class.java).setAction(MirrorService.STOP))
            }

            @android.webkit.JavascriptInterface
            fun mirrorState(): String = JSONObject().put("control", MirrorService.controlAllowed(this@MainActivity))
                .put("phoneControl", PhoneControl.on()).toString()

            @android.webkit.JavascriptInterface
            fun setMirrorControl(on: Boolean) = MirrorService.setControlAllowed(this@MainActivity, on)

            /** Calls and replies from the PC (C10): the owner's switch; turning it on asks for Android's permissions. */
            @android.webkit.JavascriptInterface
            fun callsState(): String = JSONObject().put("on", Calls.allowed(this@MainActivity))
                .put("missing", Calls.permissionsMissing(this@MainActivity).size).toString()

            @android.webkit.JavascriptInterface
            fun setCallsFromPc(on: Boolean) = runOnUiThread {
                Calls.setAllowed(this@MainActivity, on)
                val missing = Calls.permissionsMissing(this@MainActivity)
                if (on && missing.isNotEmpty()) requestPermissions(missing.toTypedArray(), 44)
            }

            /** Continuity (C9): the owner's switch for ringing and music control from the PC (default off). */
            @android.webkit.JavascriptInterface
            fun continuityState(): String = JSONObject().put("ringMedia", Continuity.ringAndMediaAllowed(this@MainActivity))
                .put("access", JarvisNotifications.accessGranted(this@MainActivity)).toString()

            @android.webkit.JavascriptInterface
            fun setRingAndMedia(on: Boolean) = Continuity.setRingAndMediaAllowed(this@MainActivity, on)

            /** The PC's media keys from the phone (a fixed set, checked again on the PC). */
            @android.webkit.JavascriptInterface
            fun pcMedia(action: String) {
                if (action !in setOf("play_pause", "next", "previous", "volume_up", "volume_down", "mute")) return
                thread {
                    val status = try { Continuity.toPc(this@MainActivity, JSONObject().put("kind", "media").put("action", action)) }
                        catch (_: Exception) { "Couldn't reach the PC." }
                    if (status != "Done on the PC.") runOnUiThread {
                        android.widget.Toast.makeText(this@MainActivity, status, android.widget.Toast.LENGTH_SHORT).show()
                    }
                }
            }

            /** Clipboard (C7): read and send natively; the page never sees the text, only a short status toast. */
            @android.webkit.JavascriptInterface
            fun sendClipboardToPc() = runOnUiThread {
                val text = PhoneClipboard.read(this@MainActivity)
                if (text == null) {
                    android.widget.Toast.makeText(this@MainActivity, "The phone's clipboard is empty.", android.widget.Toast.LENGTH_SHORT).show()
                    return@runOnUiThread
                }
                thread {
                    val status = try { PhoneClipboard.sendToPc(this@MainActivity, text) }
                        catch (e: java.io.IOException) { "Couldn't reach the PC." }
                        catch (e: Exception) { "Couldn't send the clipboard: ${e.message ?: "unknown error"}" }
                    runOnUiThread { android.widget.Toast.makeText(this@MainActivity, status, android.widget.Toast.LENGTH_SHORT).show() }
                }
            }

            @android.webkit.JavascriptInterface
            fun getPcClipboard() {
                thread {
                    val status = try { PhoneClipboard.getFromPc(this@MainActivity) }
                        catch (e: java.io.IOException) { "Couldn't reach the PC." }
                        catch (e: Exception) { "Couldn't get the PC's clipboard: ${e.message ?: "unknown error"}" }
                    runOnUiThread { android.widget.Toast.makeText(this@MainActivity, status, android.widget.Toast.LENGTH_LONG).show() }
                }
            }

            /** The page's Download button (Connect C5): a link's download attribute does nothing in a WebView, so the
             *  page asks here. Only the PC's own file-download address. */
            @android.webkit.JavascriptInterface
            fun download(relative: String, name: String) {
                if (!relative.startsWith("api/v1/connect/files/download?")) return
                val url = Iris.base + "/" + relative
                runOnUiThread { startDownload(url, name, web.settings.userAgentString) }
            }

            @android.webkit.JavascriptInterface
            fun openNotificationAccess() = runOnUiThread {
                try {
                    startActivity(Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                } catch (_: Exception) { }
            }

            /** The live view's full screen: hide the phone's bars and let it turn sideways (landscape). */
            @android.webkit.JavascriptInterface
            fun fullscreen(on: Boolean) = runOnUiThread {
                feedFullscreen = on
                val bars = androidx.core.view.WindowCompat.getInsetsController(window, window.decorView)
                if (on) {
                    bars.hide(androidx.core.view.WindowInsetsCompat.Type.systemBars())
                    bars.systemBarsBehavior =
                        androidx.core.view.WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                    requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_FULL_USER
                } else {
                    bars.show(androidx.core.view.WindowInsetsCompat.Type.systemBars())
                    requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                }
            }
        }, "JarvisApp")
        web.addJavascriptInterface(phoneBridge, "JarvisPhone")
        // Downloads from the PC files panel (Connect C5): only from the PC's own address, handed to Android's
        // Download Manager with this window's sign-in, saved to Downloads.
        web.setDownloadListener { url, userAgent, disposition, mime, _ ->
            if (LanWeb.owns(url)) {  // the loopback URL and its cookie must never go to the Download Manager
                android.widget.Toast.makeText(this, "Downloads aren't available over the home network yet.",
                    android.widget.Toast.LENGTH_LONG).show()
                return@setDownloadListener
            }
            if (!Iris.trustedPage(url)) return@setDownloadListener
            startDownload(url, android.webkit.URLUtil.guessFileName(url, disposition, mime), userAgent)
        }
        prepareIrisLaunch()
        // A new phone has no address yet: the scanned QR code is what brings it, so it is read before setup asks for one.
        if (!Iris.hasAddress) handlePairIntent(intent) else openAndOfferPairing()
        if (BuildConfig.DEBUG && intent?.getStringExtra("card_test") == "1") sendToService(JarvisService.CARD_TEST)
        // The PIN sign-in happens inside the page without loading a new one, so keep checking until registered.
        val handler = android.os.Handler(mainLooper)
        handler.post(object : Runnable {
            override fun run() {
                if (isFinishing || isDestroyed) return
                if (Iris.hasAddress && Iris.deviceKey(this@MainActivity) == null) {
                    registerDevice()
                }
                handler.postDelayed(this, 3_000)
            }
        })
    }

    private var retryDelay = 3_000L
    private val retryHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private val retryTask = Runnable { openIris() }

    /** The PC can't be reached: Iris's own phone mode (assets/offline.html: the phone brain, its key, phone
     *  control), while the PC is checked quietly in the background (no reloads that would wipe what's typed). */
    private fun showReconnecting(@Suppress("UNUSED_PARAMETER") reason: String) {
        if (web.url?.startsWith("file:///android_asset/offline.html") != true) {
            web.loadUrl("file:///android_asset/offline.html")
        }
        retryHandler.removeCallbacks(retryTask)
        retryHandler.postDelayed(probeTask, retryDelay)
        nextRetryAt = System.currentTimeMillis() + retryDelay
        retryDelay = minOf(retryDelay * 2, 30_000L)  // 3, 6, 12, 24, 30, 30 ... seconds
    }

    @Volatile private var nextRetryAt = 0L
    private val probeTask = object : Runnable {
        override fun run() {
            thread(name = "iris-pc-probe") {
                // The window can only show the saved address (or the home proxy): fallback addresses are for native calls.
                val pc = Iris.base
                val reachable = try {
                    if (LanClient.pinFor(pc) != null) { ConnectSync.probe(this@MainActivity); LanClient.current(this@MainActivity) != null }
                    else Iris.call("/", timeoutMs = 5_000, alternates = false).status in 200..499
                } catch (_: Exception) { false }
                if (!reachable) SelfHeal.request(this@MainActivity, "the window cannot reach the PC")
                runOnUiThread { if (reachable) openIris() else showReconnecting("") }
            }
        }
    }

    /** What the phone-mode page needs (it runs in this window; the brain runs in the listener's process). */
    private val phoneBridge = object {
        @android.webkit.JavascriptInterface
        fun state(): String {
            val last = try { JSONObject(java.io.File(filesDir, "phone-brain-last.json").readText()) } catch (_: Exception) { null }
            return JSONObject().put("hasKey", Secrets.hasApiKey(this@MainActivity))
                .put("hasGoogle", Secrets.has(this@MainActivity, Secrets.GOOGLE))
                .put("modelReady", LocalModel.downloaded(this@MainActivity))
                .put("wakeModel", HeyIrisModel.present(this@MainActivity))
                .put("model_status", LocalModel.status(this@MainActivity))
                .put("contacts", hasPermission(Manifest.permission.READ_CONTACTS) && hasPermission(Manifest.permission.CALL_PHONE))
                .put("control", phoneControlOn()).put("model", PhoneBrain.model(this@MainActivity))
                .put("retryIn", maxOf(0L, (nextRetryAt - System.currentTimeMillis()) / 1000)).put("last", last).toString()
        }

        @android.webkit.JavascriptInterface
        fun ask(text: String) {
            if (!hasPermission(Manifest.permission.RECORD_AUDIO)) return
            ContextCompat.startForegroundService(this@MainActivity, Intent(this@MainActivity, JarvisService::class.java)
                .setAction(JarvisService.ASK).putExtra("text", text.take(2000)))
        }

        @android.webkit.JavascriptInterface
        fun listen() = runOnUiThread {
            try {
                startActivityForResult(Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                    .putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                        android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    .putExtra(android.speech.RecognizerIntent.EXTRA_PROMPT, "Ask ${Branding.ASSISTANT}"), SPEECH_REQUEST)
            } catch (_: Exception) {
                android.widget.Toast.makeText(this@MainActivity, "Speech input isn't available on this phone.",
                    android.widget.Toast.LENGTH_LONG).show()
            }
        }

        @android.webkit.JavascriptInterface
        fun saveKey(key: String) { if (key.trim().startsWith("sk-ant-")) Secrets.saveApiKey(this@MainActivity, key) }

        @android.webkit.JavascriptInterface
        fun forgetKey() = Secrets.forgetApiKey(this@MainActivity)

        /** Copy the PC's Google (Gemini) key to this phone (encrypted), for the brain when the PC is off. */
        @android.webkit.JavascriptInterface
        fun fetchGoogleKey() {
            val device = Iris.deviceKey(this@MainActivity)
            thread(name = "iris-google-key") {
                val message = try {
                    if (device == null) "This phone isn't paired with the PC yet."
                    else {
                        val reply = Iris.call("/app/google-key", "POST", "{}".toByteArray(), "application/json",
                            deviceKey = device, timeoutMs = 10_000)
                        if (reply.status == 200) {
                            Secrets.save(this@MainActivity, Secrets.GOOGLE, JSONObject(reply.body).getString("key"))
                            "ok"
                        } else try { JSONObject(reply.body).optString("error") } catch (_: Exception) { "" }
                            .ifBlank { PcProblem.of(reply.status) }
                    }
                } catch (_: Exception) { "Couldn't reach the PC: turn it on (and Tailscale), then try again." }
                runOnUiThread { web.evaluateJavascript("window.onGoogleKey && window.onGoogleKey(${JSONObject.quote(message)})", null) }
            }
        }

        @android.webkit.JavascriptInterface
        fun forgetGoogleKey() = Secrets.forget(this@MainActivity, Secrets.GOOGLE)

        /** The on-phone model (Qwen3 1.7B, ~1 GB): downloaded and loaded by the listener's service. */
        @android.webkit.JavascriptInterface
        fun downloadModel() {
            if (!hasPermission(Manifest.permission.RECORD_AUDIO)) return
            ContextCompat.startForegroundService(this@MainActivity, Intent(this@MainActivity, JarvisService::class.java)
                .setAction(JarvisService.DOWNLOAD_MODEL))
        }

        /** Contacts (to find who to call or message) and direct calling, for the on-phone commands. */
        @android.webkit.JavascriptInterface
        fun allowContacts() = runOnUiThread {
            requestPermissions(arrayOf(Manifest.permission.READ_CONTACTS, Manifest.permission.CALL_PHONE), 2)
        }

        @android.webkit.JavascriptInterface
        fun setModel(model: String) = PhoneBrain.setModel(this@MainActivity, model)

        @android.webkit.JavascriptInterface
        fun openControlSettings() = runOnUiThread {
            android.widget.Toast.makeText(this@MainActivity, "Find \"${Branding.ASSISTANT} phone control\" (under Installed or Downloaded apps) and turn it on.",
                android.widget.Toast.LENGTH_LONG).show()
            startActivity(Intent(android.provider.Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }

        /** From the PC page's Settings: show phone mode now (to set the key and phone control). */
        @android.webkit.JavascriptInterface
        fun openPhoneMode() = runOnUiThread { web.loadUrl("file:///android_asset/offline.html") }

        @android.webkit.JavascriptInterface
        fun retryPc() = runOnUiThread { retryDelay = 3_000L; retryHandler.removeCallbacks(probeTask); probeTask.run() }
    }

    private fun phoneControlOn(): Boolean {
        val enabled = android.provider.Settings.Secure.getString(contentResolver,
            android.provider.Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES) ?: return false
        return enabled.split(':').any { it.equals("$packageName/${PhoneControl::class.java.name}", ignoreCase = true)
            || it.equals("$packageName/.PhoneControl", ignoreCase = true) }
    }

    @Deprecated("Speech result for the phone-mode page")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == MIRROR_REQUEST) {  // consent given: the service starts in the foreground, then captures
            if (resultCode == RESULT_OK && data != null) {
                ContextCompat.startForegroundService(this, Intent(this, MirrorService::class.java)
                    .setAction(MirrorService.START).putExtra(MirrorService.EXTRA_RESULT, resultCode)
                    .putExtra(MirrorService.EXTRA_DATA, data))
            }
            return
        }
        if (requestCode == FILE_REQUEST) {
            val picked = if (resultCode != RESULT_OK || data == null) null else {
                val clip = data.clipData
                if (clip != null) Array(clip.itemCount) { clip.getItemAt(it).uri }
                else data.data?.let { arrayOf(it) }
            }
            fileCallback?.onReceiveValue(picked)
            fileCallback = null
            return
        }
        if (requestCode != SPEECH_REQUEST || resultCode != RESULT_OK) return
        val heard = data?.getStringArrayListExtra(android.speech.RecognizerIntent.EXTRA_RESULTS)?.firstOrNull() ?: return
        web.evaluateJavascript("window.onHeard && window.onHeard(${JSONObject.quote(heard)})", null)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        requestedAddress = false  // opened again (from the icon, or by a scan) while setup was on top: Android closed setup, so ask again
        val tab = takeTab()
        if (openNativeFirst(intent, tab)) return
        handlePairIntent(intent)
        tab?.let {
            pendingTab = it
            // Live uses a device-bound web session. Classic tabs need the HUD document.
            if (it == "live" || web.url == "$openedPc/app/live") openIris() else openPendingTab()
        }
    }


    private fun openNativeFirst(launch: Intent, tab: String?): Boolean {
        Iris.appContext = applicationContext
        if (launch.data == null) Iris.resumePrevious(this)  // "Add another PC" was left unfinished: the last PC again
        val open = NativeDefault.shouldOpen(Iris.deviceKey(this) != null, launch.data != null, tab)
        if (!open) return false
        startActivity(Intent(this, AppShellActivity::class.java).setAction(Intent.ACTION_MAIN))
        finish()
        return true
    }

    private fun openPendingTab() {
        val tab = pendingTab ?: return
        val url = web.url ?: return
        if (openedPc != Iris.base || !(url.startsWith("https://") || LanWeb.owns(url)) || !Iris.trustedPage(url)) return
        if (tab == "live") {
            // Wait for /app/login to finish redirecting to the HUD with the phone's session cookie.
            if (Iris.deviceKey(this) == null || android.net.Uri.parse(url).path != "/") return
            pendingTab = null
            LanWeb.stop()
            web.loadUrl("$openedPc/app/live")
            return
        }
        val script = "typeof window.openJarvisTab === 'function' && window.openJarvisTab(${JSONObject.quote(tab)}) === true"
        web.evaluateJavascript(script) { result ->
            if (result == "true" && pendingTab == tab) pendingTab = null
        }
    }

    /** A scanned pairing link is being answered (a question, the code, or the pairing itself): coming back to this window then
     *  neither closes it nor puts setup or a second question over it. */
    private var pairingOpen = false

    /** The scanned link was answered (paired, cancelled or failed): carry on as a normal opening of the app. */
    private fun leavePairing() {
        val scanned = pairingOpen
        pairingOpen = false
        requestedAddress = false
        if (isFinishing || isDestroyed) return
        if (scanned && setupUnfinished()) {
            requestedAddress = !Iris.hasAddress  // leaving setup without an address closes the app, as when setup opened first
            SetupActivity.launch(this)
            return
        }
        if (openedPc != Iris.base) openIris()  // the question was just answered: the window opens without asking it again
        resumeWindow()
    }

    private fun setupUnfinished() = !SetupStore.load(this).done

    /** A jarvis-connect://pair link (the QR code in Iris Desktop): checked, then the owner confirms. */
    private fun handlePairIntent(intent: Intent?): Boolean {
        val uri = intent?.data ?: return false
        val data = uri.toString()
        if (!data.startsWith("jarvis-connect:")) return false
        setIntent(Intent(this, MainActivity::class.java))  // answered once, not again when the window is recreated or reopened
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return false  // an old scan, its code is long gone
        val link = PairLink.parse(data)
        if (link == null) {
            android.widget.Toast.makeText(this, "That isn't a valid ${Branding.ASSISTANT} pairing code.",
                android.widget.Toast.LENGTH_LONG).show()
            return true
        }
        // The QR names the PC by its Windows name, which needn't match its Tailscale name, so it can't be checked
        // against the address. Redemption is bound to the address configured now (the owner's own PC) and goes
        // only there; a link whose PC name is given twice is refused.
        if (uri.getQueryParameters("pc").size > 1) {
            android.widget.Toast.makeText(this, "That isn't a valid ${Branding.ASSISTANT} pairing code.", android.widget.Toast.LENGTH_LONG).show()
            return true
        }
        pairingOpen = true
        when (ScanPlan.of(link, Iris.hasAddress)) {
            ScanPlan.Next.PAIR_THERE, ScanPlan.Next.TYPE_CODE -> confirmPairV2(link)
            ScanPlan.Next.PAIR_HERE -> {
                val pc = Iris.base
                confirmPair(link.pc) { redeem(pc, secret = link.secret) }
            }
            ScanPlan.Next.NO_ADDRESS -> android.app.AlertDialog.Builder(this)
                .setTitle("This code has no address")
                .setMessage("This phone doesn't know yet where your PC is. On the PC, open ${Branding.DESKTOP_APP} > My devices > Pair and " +
                    "choose Set up phone access. Then choose Pair a new device and scan the new QR code.")
                .setPositiveButton("OK") { _, _ -> leavePairing() }
                .setOnCancelListener { leavePairing() }
                .show()
        }
        return true
    }

    /** A v=2 link (the QR code of My devices with the home-network listener on, or an address QR of Phone addresses): the
     *  owner sees the PC, the addresses and the check code, and says yes. The fingerprint came from the owner's own screen,
     *  so it is what the phone pins: nothing in between can pose as the PC at these addresses. */
    private fun confirmPairV2(link: PairLink) {
        val already = Iris.deviceKey(this) != null
        val shown = link.addresses.joinToString("\n") { it.removePrefix("https://") }
        val canPair = link.secret.isNotEmpty()
        scannedName = link.pc
        val current = Iris.pcs(this).firstOrNull()?.name
        val pinned = link.fingerprint.isNotEmpty()
        // Any app or web page can fire this link, so the owner compares the check code with the PC's own screen: a link made
        // by someone else carries another PC's certificate and the codes differ. (A normal-certificate link has none: the
        // system store checks that address.)
        val compare = if (pinned) "\n\nCompare with ${Branding.DESKTOP_APP} on your PC (My devices, Pair a device or Phone addresses). " +
            "Continue only if the check code there is exactly:\n${PairingProof.checkCode(link.fingerprint)}\n" else "\n"
        android.app.AlertDialog.Builder(this)
            .setTitle("Pair with ${link.pc}?")
            .setMessage((if (canPair) "This phone gets its own key for ${Branding.ASSISTANT} on that PC, at:\n" else
                "Use this address for your PC, then type the 6-digit code:\n") + shown + compare +
                (if (already && Iris.book(this).knowsPrint(link.fingerprint)) "\nThis phone is already paired with this PC. Pairing again replaces that pairing (remove the old entry in ${Branding.DESKTOP_APP} > My devices afterwards). "
                else if (already) "\nThis adds another PC. $current stays saved: switch in Devices > Your PCs. "
                else "") + "\nOnly pair with your own PC.")
            .setPositiveButton(if (pinned) "They match" else if (canPair) "Pair" else "Use this address") { _, _ ->
                val addresses = link.addresses.map { if (it.startsWith("https://")) it else "https://$it" }
                if (canPair) {
                    pairAt(addresses.first(), PairingFlow.SECRET, link.secret, link.fingerprint, adopt = true, fallbacks = addresses.drop(1))
                } else if (already) {
                    // The old pairing (which the PC may have removed) stays until the new one worked.
                    askForCode(addresses.first(), link.fingerprint.ifEmpty { null }, adopt = true)
                } else {
                    Iris.setAddress(this, addresses.first())
                    if (pinned) LanClient.authorityOf(addresses.first())?.let { LanClient.setPin(this, it, link.fingerprint) }
                    askForCode()
                }
            }
            .setNegativeButton("Cancel") { _, _ -> leavePairing() }
            .setOnCancelListener { leavePairing() }
            .show()
    }

    /** Never pair without the owner saying so, and say plainly when this replaces an existing pairing. */
    private fun confirmPair(pc: String, go: () -> Unit) {
        val already = Iris.deviceKey(this) != null
        android.app.AlertDialog.Builder(this)
            .setTitle("Pair with $pc?")
            .setMessage(if (already) "This phone is already paired with ${Branding.ASSISTANT}. Pairing again gives it a new key; " +
                "remove the old entry in ${Branding.DESKTOP_APP} > My devices afterwards." else
                "This phone gets its own key for ${Branding.ASSISTANT} on that PC. Only pair with your own PC.")
            .setPositiveButton("Pair") { _, _ -> go() }
            .setNegativeButton("Cancel") { _, _ -> leavePairing() }
            .setOnCancelListener { leavePairing() }
            .show()
    }

    /** Not paired yet: the 6-digit code from Iris Desktop (or the PIN sign-in in the window, as before). */
    private fun askForCode(pc: String = Iris.base, pin: String? = null, adopt: Boolean = false) {
        val teal = 0xFF0E7490.toInt(); val ink = 0xFF0F172A.toInt(); val muted = 0xFF475569.toInt()
        fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
        fun label(text: String, size: Float, color: Int, bold: Boolean = false) = android.widget.TextView(this).apply {
            this.text = text; textSize = size; setTextColor(color)
            if (bold) typeface = android.graphics.Typeface.DEFAULT_BOLD
        }
        val field = android.widget.EditText(this).apply {
            inputType = android.text.InputType.TYPE_CLASS_NUMBER
            filters = arrayOf(android.text.InputFilter.LengthFilter(6))
            hint = "000000"; textSize = 28f; gravity = android.view.Gravity.CENTER; letterSpacing = 0.3f
            setTextColor(ink); setHintTextColor(0xFFCBD5E1.toInt())
            background = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = dp(12).toFloat(); setColor(0xFFF1F5F9.toInt()); setStroke(dp(1), 0xFFCBD5E1.toInt())
            }
            setPadding(dp(12), dp(14), dp(12), dp(14))
            contentDescription = "6-digit pairing code"
        }
        fun button(text: String, filled: Boolean, onClick: () -> Unit) = android.widget.Button(this).apply {
            this.text = text; isAllCaps = false; textSize = 15f; minHeight = dp(48)
            setTextColor(if (filled) 0xFFFFFFFF.toInt() else teal)
            background = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = dp(12).toFloat()
                if (filled) setColor(teal) else { setColor(0x00000000); setStroke(dp(1), teal) }
            }
            setOnClickListener { onClick() }
        }
        var dialog: android.app.AlertDialog? = null
        val column = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            setPadding(dp(24), dp(24), dp(24), dp(16))
            addView(label("Pair with ${Branding.ASSISTANT}", 22f, ink, bold = true))
            addView(label("Connect this phone to your PC", 14f, muted).apply { setPadding(0, dp(2), 0, dp(14)) })
            addView(label("1.  On the PC open ${Branding.ASSISTANT} > My devices > Pair a new device.", 15f, ink).apply { setPadding(0, 0, 0, dp(6)) })
            addView(label("2.  Scan its QR code with the camera, or type the 6-digit code below.", 15f, ink).apply { setPadding(0, 0, 0, dp(14)) })
            addView(field, android.widget.LinearLayout.LayoutParams(-1, -2))
            addView(label("PC address: $pc", 12f, muted).apply { setPadding(0, dp(10), 0, dp(14)) })
            addView(button("Pair", true) {
                val code = field.text.toString().trim()
                if (code.length == 6) { dialog?.dismiss(); pairAt(pc, PairingFlow.CODE, code, pin, adopt) } else field.error = "Enter the 6 digits shown on your PC"
            }, android.widget.LinearLayout.LayoutParams(-1, -2))
            addView(android.widget.LinearLayout(this@MainActivity).apply {
                orientation = android.widget.LinearLayout.HORIZONTAL
                setPadding(0, dp(10), 0, 0)
                // Close: the window behind it can still sign in with the PIN, where the owner turned that on (it is off by default).
                // Change address: a phone stuck on an address that can't pair (e.g. the VPN name, where pairing is closed by
                // design) needs a way out; only offered while unpaired.
                addView(button("Close", false) { dialog?.dismiss(); leavePairing() }, android.widget.LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = dp(6) })
                if (!adopt) addView(button("Change address", false) { dialog?.dismiss(); askForAddress() }, android.widget.LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(6) })
            })
        }
        dialog = android.app.AlertDialog.Builder(this).setView(android.widget.ScrollView(this).apply { addView(column) }).create().also {
            it.setOnCancelListener { leavePairing() }
            it.window?.setBackgroundDrawable(android.graphics.drawable.GradientDrawable().apply { cornerRadius = dp(20).toFloat(); setColor(0xFFFFFFFF.toInt()) })
            it.show()
        }
    }

    /** Unpaired only: type the PC's address (the same check as Settings), save it and offer the code again. */
    private fun askForAddress() {
        val field = android.widget.EditText(this).apply {
            inputType = android.text.InputType.TYPE_TEXT_VARIATION_URI
            setText(Iris.base)
            setSelection(text.length)
            hint = "https://your-pc.your-tailnet.ts.net"
        }
        val dialog = android.app.AlertDialog.Builder(this)
            .setTitle("PC address")
            .setMessage("Where ${Branding.ASSISTANT} runs: your Tailscale address (https://<pc>.<tailnet>.ts.net), or the home " +
                "Wi-Fi address from ${Branding.DESKTOP_APP} > Phone addresses (like 192.168.1.20:8766). Pairing is closed on the " +
                "private VPN address.")
            .setView(field)
            .setPositiveButton("Save", null)  // set below, so a wrong address keeps the dialog open
            .setNegativeButton("Cancel") { _, _ -> if (Iris.deviceKey(this) == null) askForCode() else leavePairing() }
            .setOnCancelListener { leavePairing() }
            .create()
        dialog.setOnShowListener {
            dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val address = PcAddress.normalize(field.text.toString())
                when {
                    address == null -> field.error = "Enter an address like https://pc.example.ts.net or a home address like 192.168.1.20:8766"
                    Iris.deviceKey(this) != null -> {  // paired meanwhile: Settings handles this, with its warning
                        dialog.dismiss()
                        android.widget.Toast.makeText(this, "Change the address in Settings while paired.",
                            android.widget.Toast.LENGTH_LONG).show()
                        leavePairing()
                    }
                    else -> {
                        Iris.setAddress(this, address)
                        dialog.dismiss()
                        openIris()
                        askForCode()
                    }
                }
            }
        }
        dialog.show()
    }

    /** Redeem at the app's own address (a v=1 link or the typed code). Everything else the phone needs to know about the PC
     *  (its other addresses, the home endpoint) comes later from /app/connect-info over the authenticated connection. */
    private fun redeem(pc: String, code: String = "", secret: String = "") =
        pairAt(pc, if (secret.isNotEmpty()) PairingFlow.SECRET else PairingFlow.CODE, secret.ifEmpty { code }, null, false)

    /**
     * Pair at [address] (PairingFlow has the rules). [pin]: a certificate fingerprint known out of band (a scanned v=2 QR code);
     * [adopt]: the address may become the app's address (a scanned QR code the owner confirmed). [fallbacks]: other addresses
     * from the same QR code, tried only when the PC cannot be reached at the first.
     */
    private var scannedName: String? = null  // the PC's name in the QR code being used

    private fun pairAt(address: String, kind: String, credential: String, pin: String?, adopt: Boolean,
                       fallbacks: List<String> = emptyList()) {
        if (!adopt && address != Iris.base) {
            val message = if (kind == PairingFlow.SECRET) "This code is for another PC" else "The PC address changed while pairing. Pair again."
            android.widget.Toast.makeText(this, message, android.widget.Toast.LENGTH_LONG).show()
            leavePairing()
            return
        }
        // Reaching the PC can take up to a minute (the first connection, or a PC that doesn't answer): never a silent wait.
        val working = android.app.AlertDialog.Builder(this).setMessage("Connecting to your PC\u2026").setCancelable(false).show()
        val name = scannedName.takeIf { adopt }
        thread {
            var used = address
            var result = PairingFlow.redeem(this, address, kind, credential, pin, adopt, name)
            for (next in fallbacks) {
                if (result.status != PairingFlow.Status.UNREACHABLE) break
                used = next
                result = PairingFlow.redeem(this, next, kind, credential, pin, adopt, name)
            }
            runOnUiThread {
                if (!isDestroyed) working.dismiss()
                showPairResult(result, used, kind, credential, pin, adopt)
            }
        }
    }

    private fun showPairResult(result: PairingFlow.Result, address: String, kind: String, credential: String, pin: String?, adopt: Boolean) {
        if (isFinishing || isDestroyed) return
        val toast = { text: String -> android.widget.Toast.makeText(this, text, android.widget.Toast.LENGTH_LONG).show() }
        when (result.status) {
            PairingFlow.Status.PAIRED -> {
                pairingOpen = false
                if (setupUnfinished()) SetupActivity.launch(this)  // a new phone: on with the permissions, which it asks one by one
                else if (!openNativeFirst(Intent(), null)) openIris()
                toast("Paired. This phone's security key: ${DeviceIdentity.myFingerprint()}")
                toast("It can only talk to ${Branding.ASSISTANT} for now. To see or control the PC, switch that on in ${Branding.DESKTOP_APP} > My devices.")
            }
            PairingFlow.Status.CONFIRM_CERT -> confirmCertificate(address, result) {
                pairAt(address, kind, credential, result.fingerprint, adopt)
            }
            PairingFlow.Status.PIN_MISMATCH, PairingFlow.Status.BAD_CERTIFICATE -> {
                val builder = android.app.AlertDialog.Builder(this).setTitle("Not your PC's certificate")
                    .setMessage(result.message).setPositiveButton("OK") { _, _ -> leavePairing() }
                    .setOnCancelListener { leavePairing() }
                val authority = LanClient.authorityOf(address)
                if (result.status == PairingFlow.Status.PIN_MISMATCH && authority != null && Iris.deviceKey(this) == null) {
                    // Not paired yet, so there is nothing to protect: the owner may forget the saved certificate and compare again.
                    builder.setNeutralButton("Forget saved certificate") { _, _ -> LanClient.clearPin(this, authority); askForCode(address, null, adopt) }
                }
                builder.show()
            }
            else -> pairFailed(result, address, kind, credential, pin, adopt)
        }
    }

    /** What went wrong and what to do, in a dialog that stays until it is read, with the way to try again. */
    private fun pairFailed(result: PairingFlow.Result, address: String, kind: String, credential: String, pin: String?, adopt: Boolean) {
        val outcome = SetupPairing.outcome(result)
        val text = outcome.message.ifBlank {
            getString(SetupPairing.text(outcome), Branding.ASSISTANT, Branding.WAKE_PHRASE, Branding.DESKTOP_APP)
        }
        val dialog = android.app.AlertDialog.Builder(this).setTitle("Couldn't pair").setMessage(text)
            .setNegativeButton("Close") { _, _ -> leavePairing() }
            .setOnCancelListener { leavePairing() }
        // The secret of a scanned code is worth another try only when the PC did not look at it; the digits can be typed again.
        if (kind == PairingFlow.CODE) dialog.setPositiveButton("Try again") { _, _ -> askForCode(address, pin, adopt) }
        else if (result.status == PairingFlow.Status.UNREACHABLE || result.status == PairingFlow.Status.WRONG_ACCOUNT)
            dialog.setPositiveButton("Try again") { _, _ -> pairAt(address, kind, credential, pin, adopt) }
        val trouble = outcome.trouble
        if (trouble == PairTrouble.TAILSCALE_MISSING || trouble == PairTrouble.TAILSCALE_OFF ||
            trouble == PairTrouble.OTHER_ACCOUNT || result.status == PairingFlow.Status.WRONG_ACCOUNT)
            dialog.setNeutralButton(if (trouble == PairTrouble.TAILSCALE_MISSING) R.string.setup_tailscale_get else R.string.setup_tailscale_open) { _, _ ->
                pairFailed(result, address, kind, credential, pin, adopt)  // what they come back to, with Try again
                TailscaleApp.open(this)
            }
        dialog.show()
    }

    /** The certificate at this address isn't from an authority: the owner compares the check code with the PC's screen. */
    private fun confirmCertificate(address: String, result: PairingFlow.Result, onMatch: () -> Unit) {
        android.app.AlertDialog.Builder(this)
            .setTitle("Compare this code with your PC")
            .setMessage("$address uses its own certificate, not one from an authority. On the PC, ${Branding.DESKTOP_APP} > " +
                "My devices shows a check code next to the pairing code. Continue only if it is exactly:\n\n${result.checkCode}\n\n" +
                "If it differs, or the PC shows none, someone may be between this phone and your PC. Scanning the PC's QR code " +
                "instead avoids this check.")
            .setPositiveButton("They match") { _, _ -> onMatch() }
            .setNegativeButton("Cancel") { _, _ -> leavePairing() }
            .setOnCancelListener { leavePairing() }
            .show()
    }

    /** A file from the PC's shared folders into the phone's Downloads, with this window's sign-in (Connect C5). */
    private fun startDownload(url: String, rawName: String, userAgent: String) {
        try {
            val name = ShareUpload.safeName(rawName)
            val request = android.app.DownloadManager.Request(android.net.Uri.parse(url))
                .addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url) ?: "")
                .addRequestHeader("User-Agent", userAgent)
                .setTitle(name)
                .setNotificationVisibility(android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(android.os.Environment.DIRECTORY_DOWNLOADS, name)
            getSystemService(android.app.DownloadManager::class.java).enqueue(request)
            android.widget.Toast.makeText(this, "Downloading $name", android.widget.Toast.LENGTH_SHORT).show()
        } catch (error: Exception) {
            android.widget.Toast.makeText(this, "Download failed: ${error.message}", android.widget.Toast.LENGTH_LONG).show()
        }
    }

    private var openedPc = ""
    private var requestedAddress = false

    private fun openAndOfferPairing() {
        openIris()
        // Iris Connect C2: a pairing QR code opened this window, or offer the 6-digit code when not paired yet.
        if (!handlePairIntent(intent) && Iris.deviceKey(this) == null) askForCode()
    }

    /** One per call of openIris (on the main thread): work started by an older call never acts after a newer one began. */
    @Volatile private var openGeneration = 0
    private var lanCheckedGeneration = -1
    /** The window wants the home route (the PC screen, or a PC address that is only reachable that way). */
    @Volatile private var wantsHomeRoute = false
    /** The last tab opened was the PC screen: when the home route returns, that is what comes back (not the saved address). */
    @Volatile private var screenWanted = false
    @Volatile private var lanOpenInFlight = false

    private fun openIris() {
        val (pc, key) = synchronized(Iris) { Iris.base to Iris.deviceKey(this) }
        if (pc.isEmpty()) return
        openedPc = pc
        val generation = ++openGeneration
        // An address pinned to its own certificate (the home address) can't load in this window directly (the window uses the
        // system certificate store): it goes through the pinned, signed proxy or not at all.
        val pinnedBase = LanClient.pinFor(pc) != null
        if (pendingTab != null) screenWanted = pendingTab == "screen"
        wantsHomeRoute = key != null && (screenWanted || pinnedBase)
        if (key != null && (pendingTab == "screen" || pinnedBase) && !LanWeb.disabled()) {
            lanOpenInFlight = true
            // The PC screen is video: over the home network (a signed, pinned connection through a local proxy) when this
            // phone is on the home Wi-Fi and the PC answers there; otherwise the usual address (VPN or Tailscale).
            thread(name = "iris-lan-open") {
                val url = try {
                    LanClient.load(this)
                    ConnectSync.probe(this)  // a signed request to the PC's home address, on this process too
                    LanWeb.start(this, { generation == openGeneration }) {
                        runOnUiThread { if (generation == openGeneration) lanFallback("the PC did not answer on the home network") }
                    }
                } catch (_: Exception) { null }
                runOnUiThread {
                    if (generation == openGeneration) lanOpenInFlight = false
                    if (generation != openGeneration || isFinishing || isDestroyed) return@runOnUiThread  // a newer open owns the window
                    if (url != null) {
                        web.loadUrl(url)
                        startPairedListener()
                    } else {
                        openOverPc(pc, key)
                    }
                }
            }
            return
        }
        openOverPc(pc, key)
    }

    /** The home route failed: back to the usual address, and no new attempt for ten minutes. */
    private fun lanFallback(reason: String) {
        if (isFinishing || isDestroyed) return
        if (LanWeb.disabled() && !LanWeb.owns(web.url)) return  // already back on the usual address
        // A network failure pauses the home route only briefly (SelfHeal ends the pause when it works again); a refusal or a page that
        // did not start keeps the long pause, which a good probe does not end.
        if (reason.startsWith("the PC did not answer")) LanWeb.disableSoftFor(60_000L) else LanWeb.disableFor(10 * 60_000L)
        SelfHeal.request(this, "the home route failed in the window")
        val (pc, key) = synchronized(Iris) { Iris.base to Iris.deviceKey(this) }
        if (pc.isNotEmpty()) openOverPc(pc, key)
    }

    /** The page loaded through the proxy must really start (its scripts need routes the home network may close). */
    private fun checkLanPageStarted() {
        val generation = openGeneration
        if (lanCheckedGeneration == generation) return  // once per open, not on every page event
        lanCheckedGeneration = generation
        web.postDelayed({
            if (generation != openGeneration || !LanWeb.owns(web.url)) return@postDelayed
            web.evaluateJavascript("typeof window.openJarvisTab") { result ->
                if (result != "\"function\"") lanFallback("the page did not start over the home network")
            }
        }, 9_000L)
    }

    private fun openOverPc(pc: String, key: String?) {
        LanWeb.stop()
        if (LanClient.pinFor(pc) != null) {
            android.widget.Toast.makeText(this, "This window can't show the PC at its home address right now. Join the PC's " +
                "Wi-Fi, or switch the PC address to the Tailscale one in Settings (no new pairing needed).",
                android.widget.Toast.LENGTH_LONG).show()
            if (key != null) startPairedListener()  // notifications and calls still work: they go through the pinned connection
            return
        }
        if (key != null) {
            val headers = mutableMapOf("X-Jarvis-Device" to key)
            // Over the VPN the PC wants a fresh signature with the device key (the window then lives on its cookie).
            try { headers.putAll(Iris.vpnSignature(pc, "GET", "/app/login")) } catch (_: Exception) {}
            web.loadUrl("$pc/app/login", headers)
            startPairedListener()
        } else {
            web.loadUrl("$pc/")
        }
    }

    /** After the PIN sign-in in the window, ask the PC for this phone's device key. */
    private fun registerDevice() {
        val pc = Iris.base
        if (pc.isEmpty() || pc != openedPc) return
        val cookie = CookieManager.getInstance().getCookie(pc) ?: return
        if (!cookie.contains("jarvis_call=") || registering) return
        registering = true
        thread {
            try {
                val request = JSONObject().put("name", "${Build.MANUFACTURER} ${Build.MODEL}")
                // Connect C2: the PC pins this phone's Keystore key now (no key if the Keystore fails: old behaviour)
                val publicKey = try { DeviceIdentity.publicKey() } catch (_: Exception) { null }
                if (publicKey != null) request.put("public_key", publicKey)
                val path = "/app/register"
                val reply = Iris.send("$pc$path", "POST", request.toString().toByteArray(),
                    "application/json", null, cookie, 30_000, null, path)
                if (reply.status == 200) {
                    synchronized(Iris) {
                        if (pc == Iris.base && Iris.deviceKey(this) == null) {
                            Iris.saveDeviceKey(this, JSONObject(reply.body).getString("device_key"))
                            if (publicKey != null) LanClient.update(this) { it.put("identity", "pinned") }
                            runOnUiThread {
                                if (pc == Iris.base && Iris.deviceKey(this) != null) {
                                    if (pendingTab == "live") openIris() else startPairedListener()
                                }
                            }
                        }
                    }
                }
            } catch (_: Exception) {
                // not signed in yet, or the PC is unreachable: try again on the next page load
            } finally {
                registering = false
            }
        }
    }

    override fun onResume() {
        super.onResume()
        if (isFinishing || pairingOpen) return  // leavePairing carries on from here
        resumeWindow()
    }

    private fun resumeWindow() {
        if (!Iris.hasAddress) {
            when {
                // Setup finished with "no computer yet": open the app as it is, never the address screen again.
                !SetupGuide.needsAddressSetup(SetupStore.load(this), hasAddress = false) -> {
                    startActivity(Intent(this, AppShellActivity::class.java))
                    finish()
                }
                requestedAddress -> finish()
                else -> {
                    requestedAddress = true
                    SetupActivity.launch(this)
                }
            }
            return
        }
        if (openedPc.isEmpty() && pendingTab == null && openNativeFirst(Intent(), null)) return  // setup paired this phone meanwhile
        if (openedPc != Iris.base) {
            retryHandler.removeCallbacks(retryTask)
            retryHandler.removeCallbacks(probeTask)
            if (openedPc.isEmpty()) openAndOfferPairing() else openIris()
        }
        // While this window is open, the HUD itself handles calls: the background listener steps aside.
        sendToService(JarvisService.APP_OPEN)
        // The app was opened: re-check the route to the PC now (debounced), and come back to the home route if it returns.
        SelfHeal.watchNetwork(this)
        SelfHeal.request(this, "app opened")
        SelfHeal.onHomeRestored = {
            runOnUiThread {
                if (wantsHomeRoute && !lanOpenInFlight && !isFinishing && !isDestroyed && !LanWeb.owns(web.url) &&
                    openedPc == Iris.base) {
                    if (screenWanted) pendingTab = "screen"  // the tab the home route was for, not the saved address's page
                    openIris()
                }
            }
        }
    }

    override fun onDestroy() {
        LanWeb.stop()
        callAudio.stop()  // never leave the phone in call mode or holding the proximity sensor
        super.onDestroy()
    }

    override fun onPause() {
        super.onPause()
        SelfHeal.onHomeRestored = null
        if (::web.isInitialized) sendToService(JarvisService.APP_CLOSED)
    }

    private fun sendToService(action: String) {
        if (Iris.deviceKey(this) == null || !hasPermission(Manifest.permission.RECORD_AUDIO)) return
        ContextCompat.startForegroundService(this, Intent(this, JarvisService::class.java).setAction(action))
    }

    /** A Bluetooth headset is around but Iris may not use it yet (Android 12+): ask once per app run, when a Live
     *  call starts. Without it the WebView's own call audio leaves Bluetooth headsets out. */
    private fun askBluetoothForCalls() {
        if (Build.VERSION.SDK_INT < 31 || askedBluetooth || !callAudio.bluetoothNearby()) return
        if (checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED) return
        askedBluetooth = true
        requestPermissions(arrayOf(Manifest.permission.BLUETOOTH_CONNECT), BLUETOOTH_REQUEST)
    }

    private var askedBluetooth = false

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, results)
        if (requestCode == BLUETOOTH_REQUEST) callAudio.refresh()  // the headset can be chosen now
        if (Iris.deviceKey(this) != null) startPairedListener()
    }

    @Deprecated("Back goes back inside the HUD first")
    override fun onBackPressed() {
        if (feedFullscreen) {  // Back leaves the live view's full screen first
            web.evaluateJavascript("window.exitFull && window.exitFull()", null)
            return
        }
        // The native screens are the app: Back returns to them (live view stops; an Iris Live call carries on).
        if (Iris.deviceKey(this) == null) { if (web.canGoBack()) web.goBack() else moveTaskToBack(true); return }
        web.evaluateJavascript("window.leaveFocus && window.leaveFocus()", null)
        startActivity(Intent(this, AppShellActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
    }
}

internal fun Activity.prepareIrisLaunch() {
    // The setup (SetupGuide / SetupActivity) opens on a fresh install and resumes where it was left; a phone that was
    // used before the versioned setup state existed is marked complete and keeps the old first-run prompts.
    Iris.appContext = applicationContext
    val decision = SetupStore.decide(this)
    val pairLink = intent?.data?.scheme == "jarvis-connect"  // a pairing QR link is handled first, setup waits
    if (decision.show) {
        if (!pairLink) SetupActivity.launch(this)
    } else if (decision.state.legacy) {
        askPermissions()
    }
    LanClient.load(this)
}

private fun Activity.askPermissions() {
    // Once: "Display over other apps", for the card that shows "Hey Iris" requests over any app.
    val prefs = getSharedPreferences("jarvis", Activity.MODE_PRIVATE)
    if (!android.provider.Settings.canDrawOverlays(this) && !prefs.getBoolean("asked_overlay", false)) {
        prefs.edit().putBoolean("asked_overlay", true).apply()
        android.widget.Toast.makeText(this, "Allow ${Branding.ASSISTANT} to display over other apps, to see your requests on screen.",
            android.widget.Toast.LENGTH_LONG).show()
        startActivity(Intent(android.provider.Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
            android.net.Uri.parse("package:$packageName")))
    }
    val wanted = mutableListOf(Manifest.permission.RECORD_AUDIO)
    if (Build.VERSION.SDK_INT >= 33) wanted += Manifest.permission.POST_NOTIFICATIONS
    val missing = wanted.filterNot { hasPermission(it) }
    if (missing.isNotEmpty()) requestPermissions(missing.toTypedArray(), 1)
}

internal fun Activity.startPairedListener() {
    if (!Iris.hasAddress || Iris.deviceKey(this) == null || !hasPermission(Manifest.permission.RECORD_AUDIO)) return
    ContextCompat.startForegroundService(this, Intent(this, JarvisService::class.java).setAction(JarvisService.START))
}

private fun Activity.hasPermission(name: String) =
    ContextCompat.checkSelfPermission(this, name) == PackageManager.PERMISSION_GRANTED
