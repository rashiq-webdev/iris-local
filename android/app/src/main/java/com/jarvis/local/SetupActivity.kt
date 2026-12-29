package com.jarvis.local

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.jarvis.local.SetupGuide.Step
import com.jarvis.local.companion.ui.CompanionOverlayController
import com.jarvis.local.companion.ui.CompanionSetupActivity
import com.jarvis.local.companion.ui.OrbConfig
import org.json.JSONObject
import kotlin.concurrent.thread

/** Which of the setup's screens is open: the guided steps, the status (and recovery) list, or one step run alone. */
internal enum class SetupMode { WIZARD, STATUS, FOCUS }

/** What the setup screens need from the activity; the screens never touch Android directly. */
internal interface SetupHost {
    val state: SetupGuide.State
    val facts: SetupGuide.Facts
    val mode: SetupMode
    val focus: Step?
    val sdk: Int
    val hasAddress: Boolean
    val address: String
    val pcState: SetupGuide.Pc
    val tailscale: PhoneTailscale

    fun update(change: (SetupGuide.State) -> SetupGuide.State)
    fun advance(step: Step, skipped: Boolean)
    fun back(step: Step)
    fun close()
    fun skipAll()
    fun setLanguage(tag: String)
    fun saveAddress(text: String): Boolean
    fun pair(code: String, confirmedFingerprint: String?, onResult: (SetupPairing.Outcome) -> Unit)
    fun checkPc(onResult: (Boolean) -> Unit)
    fun continueWithoutPc()
    fun requestRuntimePermission(step: Step)
    fun openAndroidSettings(step: Step)
    fun openCompanion()
    fun openAsk()
    fun openDownloadPage()
    fun openTailscale()
    fun openAppInfo()
    fun runPhoneAction(action: String): String?
    fun fix(step: Step)
    fun resume()
    fun runAgain()
    fun replayTour()
    /** "Add another PC": the phone is paired, and pairs with one more (the PC in use stays saved). */
    val adding: Boolean
}

internal class SetupActivity : ComponentActivity(), SetupHost {
    override var state by mutableStateOf(SetupGuide.State())
    override var facts by mutableStateOf(SetupGuide.Facts(false, emptySet()))
    override var mode by mutableStateOf(SetupMode.WIZARD)
    override var focus by mutableStateOf<Step?>(null)
    override val sdk get() = Build.VERSION.SDK_INT
    override val hasAddress get() = Iris.hasAddress
    override val address get() = Iris.base
    override val pcState get() = SetupGuide.effectivePc(state, facts.paired)

    override var tailscale by mutableStateOf(PhoneTailscale.MISSING)
    private var addressVersion by mutableStateOf(0)  // bumps when the saved address changes, so screens re-read it
    private var pendingPermission: Step? = null
    private var addingFrom by mutableStateOf<String?>(null)  // the PC in use when "Add another PC" began
    private var addFlow = false
    override val adding get() = addingFrom != null

    private fun beginAdding() {
        addingFrom = Iris.book(this).adding() ?: Iris.pcs(this).firstOrNull { it.current }?.id
        addFlow = addingFrom != null
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (!intent.getBooleanExtra(EXTRA_ADD, false)) return
        beginAdding()
        focus = Step.CONNECT
        mode = SetupMode.FOCUS
        refreshFacts()
    }

    private val permissionRequest = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val step = pendingPermission ?: return@registerForActivityResult
        pendingPermission = null
        refreshFacts()
        advance(step, skipped = !granted)
    }

    override fun attachBaseContext(newBase: Context) {
        super.attachBaseContext(SetupStore.localized(newBase))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Iris.appContext = applicationContext
        state = SetupStore.load(this)
        if (savedInstanceState != null) {
            addingFrom = savedInstanceState.getString("adding"); addFlow = savedInstanceState.getBoolean("addFlow")
        } else if (intent?.getBooleanExtra(EXTRA_ADD, false) == true) beginAdding()
        focus = (savedInstanceState?.getString("focus") ?: intent?.getStringExtra(EXTRA_FOCUS))
            ?.let { name -> Step.entries.firstOrNull { it.name == name } }
        mode = savedInstanceState?.getString("mode")?.let { name -> SetupMode.entries.firstOrNull { it.name == name } }
            ?: when {
                focus != null -> SetupMode.FOCUS
                state.done -> SetupMode.STATUS
                else -> SetupMode.WIZARD
            }
        refreshFacts()
        enableEdgeToEdge(  // dark app: light bar icons
            statusBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
        )
        setContent { IrisTheme { SetupRoot(this, addressVersion) } }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("mode", mode.name)
        outState.putString("focus", focus?.name)
        outState.putString("adding", addingFrom)
        outState.putBoolean("addFlow", addFlow)
    }

    override fun onResume() {
        super.onResume()
        refreshFacts()
    }

    private fun refreshFacts() {
        tailscale = TailscaleApp.state(this)
        val granted = buildSet {
            for (step in SetupGuide.PERMISSION_STEPS) if (isGranted(step)) add(step)
        }
        facts = SetupGuide.Facts(paired = Iris.deviceKey(this) != null, granted = granted)
        if (addingFrom != null && facts.paired && Iris.pcs(this).firstOrNull()?.id != addingFrom) addingFrom = null  // added
        // A pairing made elsewhere (the QR link opens the main window) counts here too.
        if (facts.paired && state.pc != SetupGuide.Pc.PAIRED) update { SetupGuide.withPc(it, SetupGuide.Pc.PAIRED) }
    }

    private fun isGranted(step: Step): Boolean = when (step) {
        Step.MICROPHONE -> hasPermission(Manifest.permission.RECORD_AUDIO)
        Step.NOTIFICATIONS -> sdk < 33 || hasPermission(Manifest.permission.POST_NOTIFICATIONS)
        Step.PC_NOTIFICATIONS -> JarvisNotifications.accessGranted(this)
        Step.PHONE_CONTROL -> phoneControlEnabled(this)
        Step.BACKGROUND -> getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)
        Step.COMPANION -> Settings.canDrawOverlays(this) &&
            try { OrbConfig.read(CompanionOverlayController.configFile(this)).enabled } catch (_: Exception) { false }
        else -> false
    }

    private fun hasPermission(permission: String) =
        checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun steps(): List<Step> = SetupGuide.steps(sdk, state.goals, pcState, state.level)

    // --- state ------------------------------------------------------------------------------------------------

    override fun update(change: (SetupGuide.State) -> SetupGuide.State) {
        state = change(state)
        SetupStore.save(this, state)
    }

    override fun advance(step: Step, skipped: Boolean) {
        if (addFlow) { finish(); return }
        if (mode == SetupMode.FOCUS) {
            // One step run again from the status: record it, then go back to the status.
            update { SetupGuide.mark(it, step, skipped) }
            focus = null
            mode = SetupMode.STATUS
            refreshFacts()
            return
        }
        val wasDone = state.done
        update { SetupGuide.advance(it, step, skipped, steps()) }
        if (state.done && !wasDone) finish()
        else if (state.done && step == Step.READY) finish()
    }

    override fun back(step: Step) {
        if (addFlow) { finish(); return }  // the app goes back to the PC in use if none was added (AppShellActivity.onResume)
        if (mode == SetupMode.FOCUS) {
            focus = null
            mode = SetupMode.STATUS
        } else {
            update { SetupGuide.back(it, step, steps()) }
        }
    }

    override fun close() = finish()

    override fun skipAll() {
        update { SetupGuide.skipAll(it) }
        finish()
    }

    override fun setLanguage(tag: String) {
        if (tag == state.language) return
        update { SetupGuide.withLanguage(it, tag) }
        recreate()  // the screens are read again in the new language
    }

    // --- connection -------------------------------------------------------------------------------------------

    override fun saveAddress(text: String): Boolean {
        if (PairLink.parse(text.trim()) != null) {
            // The text of the QR code, pasted (some camera apps show it instead of opening it): the same question as a scan.
            startActivity(Intent(this, MainActivity::class.java).setAction(Intent.ACTION_VIEW).setData(Uri.parse(text.trim())))
            return true
        }
        val normalized = PcAddress.normalize(text) ?: return false
        Iris.setAddress(this, normalized)
        addressVersion++
        refreshFacts()
        return true
    }

    override fun pair(code: String, confirmedFingerprint: String?, onResult: (SetupPairing.Outcome) -> Unit) {
        val pc = Iris.base
        thread(name = "setup-pair") {
            val result = SetupPairing.redeemCode(applicationContext, pc, code, confirmedFingerprint)
            runOnUiThread {
                if (result.result == SetupPairing.Result.PAIRED) {
                    update { SetupGuide.withPc(it, SetupGuide.Pc.PAIRED) }
                    refreshFacts()
                }
                onResult(result)
            }
        }
    }

    override fun checkPc(onResult: (Boolean) -> Unit) {
        thread(name = "setup-check") {
            val answers = SetupPairing.pcAnswers(applicationContext)
            runOnUiThread { onResult(answers) }
        }
    }

    override fun continueWithoutPc() {
        update { SetupGuide.withPc(it, SetupGuide.Pc.NONE) }
        advance(Step.CONNECT, skipped = true)
    }

    // --- permissions and other screens ------------------------------------------------------------------------

    override fun requestRuntimePermission(step: Step) {
        val permission = when (step) {
            Step.MICROPHONE -> Manifest.permission.RECORD_AUDIO
            Step.NOTIFICATIONS -> Manifest.permission.POST_NOTIFICATIONS
            else -> return
        }
        pendingPermission = step
        permissionRequest.launch(permission)
    }

    override fun openAndroidSettings(step: Step) {
        val intent = when (step) {
            Step.PC_NOTIFICATIONS -> Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            Step.PHONE_CONTROL -> Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
            Step.BACKGROUND -> Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
            Step.COMPANION -> Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.fromParts("package", packageName, null))
            else -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null))
        }
        launch(intent)
    }

    override fun openCompanion() = launch(Intent(this, CompanionSetupActivity::class.java))

    override fun openAsk() = launch(
        Intent(this, AppShellActivity::class.java)
            .putExtra(com.jarvis.local.companion.FeatureIntents.EXTRA_TAB, "ai"),
    )

    override fun openTailscale() {
        if (!TailscaleApp.open(this)) Toast.makeText(this, getString(R.string.setup_tailscale_get), Toast.LENGTH_SHORT).show()
    }

    override fun openAppInfo() =
        launch(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))

    override fun openDownloadPage() = launch(Intent(Intent.ACTION_VIEW, Uri.parse(SetupGuide.DOWNLOAD_URL)))

    /** A direct phone action (no PC, no permission): the real answer is shown, never a made-up one. */
    override fun runPhoneAction(action: String): String? =
        try { PhoneActions(this) { false }.run(JSONObject().put("action", action)) } catch (_: Exception) { null }

    private fun launch(intent: Intent) {
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, getString(R.string.setup_open_settings), Toast.LENGTH_SHORT).show()
        }
    }

    // --- status and recovery ----------------------------------------------------------------------------------

    override fun fix(step: Step) {
        focus = step
        mode = SetupMode.FOCUS
    }

    override fun resume() {
        focus = null
        mode = SetupMode.WIZARD
    }

    override fun runAgain() {
        update { SetupGuide.restart(it) }
        focus = null
        mode = SetupMode.WIZARD
    }

    override fun replayTour() = fix(Step.TOUR)

    companion object {
        const val EXTRA_FOCUS = "setup_focus"
        const val EXTRA_ADD = "setup_add_pc"

        /** "Add PC" on a phone that is already paired: the same connect step, and the PC in use stays saved. */
        fun addPc(context: Context) = launch(context, Step.CONNECT, add = true)

        /** Opens setup (or brings the open one forward) from anywhere in the app. */
        fun launch(context: Context, focus: Step? = null, add: Boolean = false) {
            val intent = Intent(context, SetupActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
            if (focus != null) intent.putExtra(EXTRA_FOCUS, focus.name)
            if (add) intent.putExtra(EXTRA_ADD, true)
            if (context !is android.app.Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
        }
    }
}
