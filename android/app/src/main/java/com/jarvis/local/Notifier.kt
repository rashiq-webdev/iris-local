package com.jarvis.local

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import org.json.JSONObject

/**
 * The listener's notifications (Iris 2.0 milestone 3.8: moved out of JarvisService): the ongoing status line,
 * Iris's alerts, and Claude Code / Codex prompts with their own choices as buttons. The two decisions worth
 * testing are plain functions in the companion: which buttons fit, and what the status line says.
 */
class Notifier(private val context: Context) {
    /** What the status notification shows (the listener's state at that moment). */
    data class Status(val micBlocked: Boolean, val muted: Boolean, val pageMic: Boolean, val progressTitle: String?,
                      val progressText: String, val lastReply: String, val lastHeard: String,
                      val batterySaver: Boolean = false,
                      /** This build has no Hey Iris wake model: voice wake is off and the text says so (HeyIrisModel.NEEDS_MODEL). */
                      val noWakeModel: Boolean = false)

    private val manager get() = context.getSystemService(NotificationManager::class.java)

    fun createChannels() {
        manager.createNotificationChannel(NotificationChannel(LISTENING_CHANNEL, "Listening for ${Branding.WAKE_PHRASE}",
            NotificationManager.IMPORTANCE_LOW))
        manager.createNotificationChannel(NotificationChannel(ALERTS_CHANNEL, "${Branding.ASSISTANT} alerts",
            NotificationManager.IMPORTANCE_HIGH))
    }

    fun openApp(): PendingIntent = PendingIntent.getActivity(context, 0,
        Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** Claude Code and Codex on the PC, where every choice of a waiting prompt is (Home and the launcher are not that place). */
    private fun openAgents(): PendingIntent = com.jarvis.local.companion.FeatureIntents.pending(context, AGENTS_CODE,
        com.jarvis.local.companion.FeatureTarget.Screen("claude_codex")) ?: openApp()

    fun alert(title: String, body: String, id: Int) {
        val notification = NotificationCompat.Builder(context, ALERTS_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_jarvis).setContentTitle(title).setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_HIGH).setAutoCancel(true)
            .setContentIntent(if (aboutAgents(title)) openAgents() else openApp()).build()
        manager.notify(id, notification)
    }

    /** "Iris stopped listening": Android restarted the service without the microphone (app closed from recents). */
    fun stoppedListening(id: Int) {
        createChannels()
        manager.notify(id, NotificationCompat.Builder(context, ALERTS_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_jarvis)
            .setContentTitle("${Branding.ASSISTANT} stopped listening")
            .setContentText("Tap to start listening for \"${Branding.WAKE_PHRASE}\" again.")
            .setStyle(NotificationCompat.BigTextStyle().bigText("${Branding.ASSISTANT} was closed from recent apps, and " +
                "Android won't let it use the microphone until it's opened again. Tap to start listening. " +
                "Tip: lock ${Branding.ASSISTANT} in recent apps so it isn't closed."))
            .setAutoCancel(true).setContentIntent(openApp()).build())
    }

    /** A Claude Code / Codex prompt with the same choices as the terminal (as many as fit as buttons). */
    fun approval(request: JSONObject) {
        val id = request.optString("id")
        fun action(decision: String, code: Int) = PendingIntent.getBroadcast(context, code,
            Intent(context, ActionReceiver::class.java).setAction(ActionReceiver.ANSWER)
                .putExtra("id", id).putExtra("decision", decision),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        fun answer(question: String, label: String, code: Int) = PendingIntent.getBroadcast(context, code,
            Intent(context, ActionReceiver::class.java).setAction(ActionReceiver.ANSWER)
                .putExtra("id", id).putExtra("question", question).putExtra("answer", label),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val agent = request.optString("agent").ifBlank { "Claude Code" }
        val kind = request.optString("kind").ifBlank { "permission" }
        val project = request.optString("project")
        val builder = NotificationCompat.Builder(context, ALERTS_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_jarvis)
            .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_CALL)
            .setContentIntent(openAgents())
            // A group of its own: else Android folds it in with "listening", which hides the buttons, and a tap only starts the app.
            .setGroup("iris.prompt.$id")
        if (kind == "question") {
            val questions = request.optJSONArray("questions")
            val first = questions?.optJSONObject(0)
            val labels = first?.optJSONArray("options")?.let { o -> (0 until o.length()).map { o.getJSONObject(it).optString("label") } }
            val simple = questionFits(questions?.length() ?: 0, first?.optBoolean("multiSelect") ?: false,
                labels?.size ?: 0)
            val text = (first?.optString("question") ?: "") + (if (!simple) "\nOpen ${Branding.ASSISTANT} to answer." else "")
            builder.setContentTitle("$agent asks · $project").setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            if (simple) labels!!.forEachIndexed { index, label ->
                builder.addAction(0, label.take(30), answer(first!!.optString("question"), label, id.hashCode() + index))
            }
        } else {
            val what = if (kind == "plan") request.optString("plan").ifBlank { request.optString("action") }
                       else request.optString("action")
            builder.setContentTitle(if (kind == "plan") "$agent wants to start its plan · $project"
                                    else "$agent wants to use ${request.optString("tool")} · $project")
                .setContentText(what).setStyle(NotificationCompat.BigTextStyle().bigText(what.take(1500)))
            val options = request.optJSONArray("options")
            val all = (0 until (options?.length() ?: 0)).map { options!!.getJSONObject(it) }
                .map { it.optString("id") to it.optString("label") }
            buttons(all).forEachIndexed { index, (choice, label) ->
                builder.addAction(0, label, action(choice, id.hashCode() + index))
            }
        }
        manager.notify(id.hashCode(), builder.build())
    }

    fun status(view: Status, serviceAction: (String, Int) -> PendingIntent): Notification {
        val (title, text, big) = statusText(view)
        return NotificationCompat.Builder(context, LISTENING_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_jarvis).setOngoing(true)
            .setContentTitle(title).setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(big))
            .setOnlyAlertOnce(true).setContentIntent(openApp())
            .addAction(0, if (view.muted) "Unmute" else "Mute",
                serviceAction(if (view.muted) JarvisService.UNMUTE else JarvisService.MUTE, 10))
            .addAction(0, "Stop", serviceAction(JarvisService.STOP, 11))
            .build()
    }

    fun showStatus(notification: Notification) = manager.notify(STATUS_ID, notification)

    companion object {
        const val LISTENING_CHANNEL = "listening"
        const val ALERTS_CHANNEL = "alerts"
        const val STATUS_ID = 1
        private const val AGENTS_CODE = 20
        private const val NEEDS_YOU = "Claude Code needs you"

        /** An alert about Claude Code or Codex (jarvis_push's titles): it opens their screen. */
        fun aboutAgents(title: String) = title.startsWith("Claude Code ") || title.startsWith("Codex ")

        /**
         * "Claude Code needs you · session" says the same as that session's prompt, without its buttons, and it covered the
         * prompt (2026-12-29: "it shows no option to select"). So it is left out while the prompt itself is shown.
         */
        fun repeatsPrompt(title: String, waitingProjects: Collection<String>) =
            title.startsWith(NEEDS_YOU) && title.removePrefix(NEEDS_YOU).trimStart(' ', '·').let { name ->
                name.isNotBlank() && waitingProjects.any { it.isNotBlank() && (it == name || name.length >= 20 && it.startsWith(name)) }
            }
        private val NO = setOf("deny", "keep", "change")

        /**
         * The buttons for a permission or plan prompt: a notification holds at most 3, so "No" (deny / keep planning /
         * tell Claude what to change) always stays, and the first other choices fill the rest. Labels are shortened
         * to fit. Without options from the hook: Yes / No.
         */
        fun buttons(options: List<Pair<String, String>>): List<Pair<String, String>> {
            val all = options.ifEmpty { listOf("allow" to "Yes", "deny" to "No") }
            val no = all.filter { it.first in NO }
            return (all.filter { it.first !in NO }.take(maxOf(0, 3 - no.size)) + no)
                .map { (choice, label) -> choice to (if (label.length > 30) label.take(28) + "…" else label) }
        }

        /** A question fits as buttons when it's the only one, single-choice, with 1-3 options; else open Iris. */
        fun questionFits(questions: Int, multiSelect: Boolean, options: Int) =
            questions == 1 && !multiSelect && options in 1..3

        /** (title, text, expanded text) of the status notification. */
        fun statusText(view: Status): Triple<String, String, String> {
            val state = when {
                view.micBlocked -> "Android paused the microphone after ${Branding.ASSISTANT} was closed. Tap here to turn listening back on."
                view.noWakeModel -> HeyIrisModel.NEEDS_MODEL
                view.muted -> "Muted. Tap Unmute to listen for \"${Branding.WAKE_PHRASE}\" again."
                // Android's Battery Saver pauses "Hey Iris" (no microphone, no wake model) (2026-12-01).
                view.batterySaver -> "Battery Saver is on: \"${Branding.WAKE_PHRASE}\" is paused. Tap Talk in ${Branding.ASSISTANT}, or turn Battery Saver off."
                view.pageMic -> "The ${Branding.ASSISTANT} window's call is using the microphone."
                else -> "Say \"${Branding.WAKE_PHRASE}\" and your request."
            }
            val title = view.progressTitle ?: when {
                view.micBlocked -> "${Branding.ASSISTANT} can't hear you"
                view.noWakeModel -> "${Branding.ASSISTANT} voice wake is off (no wake model)"
                view.batterySaver && !view.muted -> "${Branding.ASSISTANT} is paused (Battery Saver)"
                view.lastReply.isBlank() -> "${Branding.ASSISTANT} is listening"
                else -> "${Branding.ASSISTANT}: ${view.lastReply.take(60)}"
            }
            val text = if (view.progressTitle != null) view.progressText else state
            val big = if (view.progressTitle != null) view.progressText
                      else if (view.lastHeard.isBlank()) state else "You: ${view.lastHeard}\n${Branding.ASSISTANT}: ${view.lastReply}\n\n$state"
            return Triple(title, text, big)
        }
    }
}
