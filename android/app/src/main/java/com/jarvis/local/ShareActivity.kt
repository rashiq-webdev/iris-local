package com.jarvis.local

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import kotlin.concurrent.thread

/**
 * "Send to Jarvis PC" in the share sheet (Jarvis Connect C5). Any app can send here, so nothing goes anywhere until
 * the owner has seen which files and which PC folder, and tapped Send. Files go to the folder marked "phone inbox"
 * in Jarvis Desktop > Files.
 */
class ShareActivity : Activity() {
    private var dialog: AlertDialog? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Jarvis.appContext = applicationContext
        LanClient.load(this)
        val text = intent?.takeIf { it.action == Intent.ACTION_SEND && it.getParcelableExtraCompat() == null }
            ?.getStringExtra(Intent.EXTRA_TEXT)
        if (!text.isNullOrEmpty() && Jarvis.deviceKey(this) != null) {
            confirmText(text)  // shared text goes to the PC's clipboard (C7), after the owner says so
            return
        }
        val uris = sharedUris(intent)
        if (uris.isEmpty() || Jarvis.deviceKey(this) == null) {
            Toast.makeText(this, if (uris.isEmpty()) "Nothing to send." else ShareUpload.NOT_PAIRED, Toast.LENGTH_LONG).show()
            finish()
            return
        }
        // Asking the PC where files go can take seconds (longer when it is asleep): say so instead of showing nothing.
        val checking = AlertDialog.Builder(this).setTitle("Checking your PC\u2026").setOnCancelListener { finish() }.show()
        dialog = checking
        thread {
            var problem: Exception? = null
            val target = try { ShareUpload.inbox() } catch (error: Exception) { problem = error; null }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                checking.dismiss()
                if (target == null) {
                    // A PC that didn't answer, one whose certificate was refused and one with no folder for this phone each say their own next step.
                    dialog = AlertDialog.Builder(this).setTitle("Not sent").setMessage(ShareUpload.noInboxText(problem))
                        .setPositiveButton("OK") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
                } else confirm(uris, target)
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun Intent.getParcelableExtraCompat(): Uri? =
        if (Build.VERSION.SDK_INT >= 33) getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java) else getParcelableExtra(Intent.EXTRA_STREAM)

    private fun confirmText(text: String) {
        val link = text.trim()
        if (Continuity.webLink(link) && !link.contains(Regex("\\s"))) {  // a link: open it on the PC, or copy it (C9)
            dialog = AlertDialog.Builder(this)
                .setTitle("Send this link to your PC?")
                .setMessage(link.take(300))
                .setPositiveButton("Open on PC") { _, _ ->
                    thread {
                        val status = try { Continuity.toPc(this, org.json.JSONObject().put("kind", "open_link").put("url", link)) }
                            catch (_: Exception) { "Couldn't reach the PC." }
                        runOnUiThread { Toast.makeText(this, status, Toast.LENGTH_LONG).show(); finish() }
                    }
                }
                .setNeutralButton("Copy to PC clipboard") { _, _ ->
                    thread {
                        val status = try { PhoneClipboard.sendToPc(this, link) } catch (_: Exception) { "Couldn't reach the PC." }
                        runOnUiThread { Toast.makeText(this, status, Toast.LENGTH_LONG).show(); finish() }
                    }
                }
                .setNegativeButton("Cancel") { _, _ -> finish() }
                .setOnCancelListener { finish() }
                .show()
            return
        }
        dialog = AlertDialog.Builder(this)
            .setTitle("Copy to your PC's clipboard?")
            .setMessage(text.take(200) + if (text.length > 200) "…" else "")
            .setPositiveButton("Copy") { _, _ ->
                thread {
                    val status = try { PhoneClipboard.sendToPc(this, text) } catch (_: Exception) { "Couldn't reach the PC." }
                    runOnUiThread { Toast.makeText(this, status, Toast.LENGTH_LONG).show(); finish() }
                }
            }
            .setNegativeButton("Cancel") { _, _ -> finish() }
            .setOnCancelListener { finish() }
            .show()
    }

    private fun sharedUris(intent: Intent?): List<Uri> {
        intent ?: return emptyList()
        @Suppress("DEPRECATION")
        return when (intent.action) {
            Intent.ACTION_SEND -> listOfNotNull(
                if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                else intent.getParcelableExtra(Intent.EXTRA_STREAM))
            Intent.ACTION_SEND_MULTIPLE ->
                (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
                else intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM)) ?: emptyList()
            else -> emptyList()
        }.take(20)
    }

    private fun confirm(uris: List<Uri>, target: ShareUpload.Target) {
        val names = uris.map { ShareUpload.describe(this, it) }
        val list = names.joinToString("\n") { (name, size) -> "• $name" + if (size >= 0) " (${size / 1024} KB)" else "" }
        dialog = AlertDialog.Builder(this)
            .setTitle("Send to \"${target.name}\" on your PC?")
            .setMessage(list)
            .setPositiveButton("Send") { _, _ -> send(uris, target) }
            .setNegativeButton("Cancel") { _, _ -> finish() }
            .setOnCancelListener { finish() }
            .show()
    }

    private fun send(uris: List<Uri>, target: ShareUpload.Target) {
        val progress = AlertDialog.Builder(this).setTitle("Sending to your PC…").setMessage("Starting…")
            .setCancelable(false).show()
        thread {
            var failed = 0
            val results = uris.mapIndexed { index, uri ->
                try {
                    val name = ShareUpload.upload(this, uri, target) { sent, total ->
                        runOnUiThread {
                            progress.setMessage("File ${index + 1} of ${uris.size}: ${if (total > 0) sent * 100 / total else 0}%")
                        }
                    }
                    "✓ $name"
                } catch (error: Exception) {
                    failed++
                    "✗ ${ShareUpload.describe(this, uri).first}: ${ShareUpload.failureText(error)}"
                }
            }
            runOnUiThread {
                progress.dismiss()
                dialog = AlertDialog.Builder(this).setTitle(ShareUpload.doneTitle(uris.size - failed, failed)).setMessage(results.joinToString("\n"))
                    .setPositiveButton("OK") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
            }
        }
    }

    override fun onDestroy() {
        dialog?.dismiss()
        super.onDestroy()
    }
}
