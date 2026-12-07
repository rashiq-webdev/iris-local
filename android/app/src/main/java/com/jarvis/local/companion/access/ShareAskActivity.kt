package com.jarvis.local.companion.access

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.widget.EditText
import android.widget.Toast
import com.jarvis.local.Branding
import com.jarvis.local.Jarvis
import com.jarvis.local.LanClient
import com.jarvis.local.LocalOnly
import com.jarvis.local.PcClient
import com.jarvis.local.PhoneBrain
import com.jarvis.local.ShareActivity
import java.security.SecureRandom
import kotlin.concurrent.thread

/**
 * "Ask Jarvis" in the share sheet. Explicit and user-initiated: the user picks what to do, sees where it will be
 * handled, and taps Send. Shared text is untrusted data (see [ShareRequestBuilder]); nothing in it is opened or run.
 * Images: only "Send file to PC" (the existing ShareActivity); no image analysis route exists, so none is offered.
 * Declared disabled in the manifest until the companion is turned on, and checks the gate again here.
 */
class ShareAskActivity : Activity() {
    private var dialog: AlertDialog? = null
    private var unreachable = false  // set by the wrapped HTTP call: a connection failure, not a PC error reply

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        LanClient.load(this)
        if (!CompanionAccess.enabled(this)) {
            Toast.makeText(this, "${Branding.ASSISTANT} Companion is off. Turn it on in ${Branding.ASSISTANT}.", Toast.LENGTH_LONG).show()
            finish(); return
        }
        val text = intent?.takeIf { it.action == Intent.ACTION_SEND }?.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
        val hasStream = intent?.clipData?.itemCount?.let { it > 0 && text.isEmpty() } == true ||
            (intent?.type?.startsWith("image/") == true && text.isEmpty())
        val shared = SharedContent(text = text.take(20_000), subject = intent?.getStringExtra(Intent.EXTRA_SUBJECT).orEmpty().take(500),
            title = intent?.getStringExtra(Intent.EXTRA_TITLE).orEmpty().take(500), hasImage = hasStream)
        val actions = when {
            text.isNotEmpty() -> ShareAction.values().filter { it != ShareAction.SEND_FILE && (it != ShareAction.SAVE_LINK || ShareLinks.first(text) != null) }
            hasStream -> listOf(ShareAction.SEND_FILE)
            else -> emptyList()
        }
        if (actions.isEmpty()) { Toast.makeText(this, "Nothing to ask about.", Toast.LENGTH_LONG).show(); finish(); return }
        dialog = AlertDialog.Builder(this).setTitle("Ask ${Branding.ASSISTANT}")
            .setItems(actions.map { it.label }.toTypedArray()) { _, which -> choose(actions[which], shared) }
            .setNegativeButton("Cancel") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
    }

    private fun choose(action: ShareAction, shared: SharedContent) {
        when (action) {
            ShareAction.SEND_FILE -> {  // hand the original share to the existing, confirming ShareActivity
                startActivity(Intent(intent).setClass(this, ShareActivity::class.java)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
                finish()
            }
            ShareAction.SAVE_LINK -> {
                val link = ShareLinks.first(shared.text)!!
                val p = CompanionAccess.prefs(this)
                val list = ShareLinks.add(p.getString("saved_links", "")!!.split('\n').filter { it.isNotBlank() }, link)
                p.edit().putString("saved_links", list.joinToString("\n")).apply()
                Toast.makeText(this, "Link saved on this phone (not opened).", Toast.LENGTH_LONG).show(); finish()
            }
            ShareAction.ASK -> {
                val box = EditText(this).apply { hint = "Your question"; setSingleLine(false) }
                dialog = AlertDialog.Builder(this).setTitle("Ask about the shared text").setView(box)
                    .setPositiveButton("Next") { _, _ -> confirm(action, shared, box.text.toString()) }
                    .setNegativeButton("Cancel") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
            }
            else -> confirm(action, shared, "")
        }
    }

    private fun confirm(action: ShareAction, shared: SharedContent, question: String) {
        val request = ShareRequestBuilder.build(action, shared, question, nonce()) ?: run { finish(); return }
        val route = ShareRouting.first(Jarvis.deviceKey(this) != null)
        if (route != ShareRouting.Route.PC) {
            dialog = AlertDialog.Builder(this).setTitle(action.label).setMessage(ShareRouting.handlerLabel(route))
                .setPositiveButton("OK") { _, _ -> finish() }.setOnCancelListener { finish() }.show(); return
        }
        dialog = AlertDialog.Builder(this).setTitle(action.label)
            .setMessage(ShareRouting.handlerLabel(route) + ".\n\nThe shared text is sent as quoted, untrusted data (" +
                "${request.length} characters, capped). Nothing in it is opened or run, and anything the PC wants to " +
                "do still asks you first.")
            .setPositiveButton("Send to PC") { _, _ -> sendToPc(action, request) }
            .setNegativeButton("Cancel") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
    }

    private fun sendToPc(action: ShareAction, request: String) {
        val progress = AlertDialog.Builder(this).setTitle("Asking your PC…").setCancelable(false).show()
        unreachable = false
        val client = PcClient({ Jarvis.deviceKey(this) }, PcClient.Http { path, method, body, key, timeout ->
            try { PcClient.Http.DEFAULT.call(path, method, body, key, timeout) }
            catch (error: Exception) { unreachable = true; throw error }
        })
        thread {
            val reply = client.ask(request)
            runOnUiThread {
                progress.dismiss()
                if (unreachable) offerAfterUnreachable(action, request) else showReply(ShareRouting.Route.PC, reply)
            }
        }
    }

    private fun offerAfterUnreachable(action: ShareAction, request: String) {
        val route = ShareRouting.afterUnreachable(action, LocalOnly.isOn(this))
        val builder = AlertDialog.Builder(this).setTitle(action.label).setMessage(ShareRouting.handlerLabel(route))
            .setNegativeButton("Close") { _, _ -> finish() }.setOnCancelListener { finish() }
        if (route == ShareRouting.Route.PC_UNREACHABLE_OFFER_CLOUD) {
            builder.setPositiveButton("Use cloud assistant") { _, _ -> askCloud(request) }
        }
        dialog = builder.show()
    }

    /** Only after the user taps the cloud button: no phone-control tools and no shared history (PhoneBrain isolated). */
    private fun askCloud(request: String) {
        val progress = AlertDialog.Builder(this).setTitle("Asking the cloud assistant…").setCancelable(false).show()
        thread {
            val reply = try { PhoneBrain(this, confirm = { false }, isolated = true).ask(request) }
                catch (error: Exception) { "It couldn't answer: ${error.message?.take(120)}" }
            runOnUiThread { progress.dismiss(); showReply(null, reply) }
        }
    }

    private fun showReply(route: ShareRouting.Route?, reply: String) {
        val by = if (route == ShareRouting.Route.PC) "Handled by: your Windows PC" else "Handled by: cloud assistant on this phone"
        dialog = AlertDialog.Builder(this).setTitle(by).setMessage(reply)
            .setPositiveButton("OK") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
    }

    private fun nonce(): String = ByteArray(6).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }

    override fun onDestroy() { dialog?.dismiss(); super.onDestroy() }
}
