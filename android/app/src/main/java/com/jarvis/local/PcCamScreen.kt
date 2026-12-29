package com.jarvis.local

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import java.util.concurrent.TimeUnit

/**
 * Watches the PC's camera: the PC sends a JSON config, then one JPEG per message (about 8 a second). The phone sends nothing.
 * Signed with this phone's device key like every other call. Call [start]/[stop] on the main thread; [onChange] runs on the main thread.
 */
internal class PcCamStream(private val context: Context, private val onChange: () -> Unit) : PcSense {
    private val main = Handler(Looper.getMainLooper())
    private var socket: WebSocket? = null
    private var generation = 0
    override var running = false; private set
    override var status = "Stopped"; private set
    override var ended: String? = null; private set
    var frames = 0; private set
    var camera = ""; private set
    /** The newest picture, or null. Never kept after Stop. */
    var bitmap: Bitmap? = null; private set
    private var posted = false

    private val link = SocketRoutes(context, "the PC camera", client)
    private var tries = 0
    private var worked = false        // it has carried something since the owner pressed Start

    override fun start() {
        tries = 0; worked = false; link.reset()
        connect()
    }

    private fun connect() {
        stop()
        val mine = ++generation
        running = true; ended = null; status = if (worked) "Reconnecting…" else "Connecting…"; frames = 0; camera = ""; bitmap = null
        if (Iris.deviceKey(context) == null) { fail(mine, "This phone isn't paired with a PC."); return }
        try {
            socket = link.open("/api/v1/connect/camera", object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    if (generation != mine) return
                    val config = PcCamCodec.parseConfig(text)
                    if (config == null) { failFrom(webSocket, mine, "The PC sent a picture this phone can't show."); return }
                    main.post { if (generation == mine && running) { camera = config.camera; status = "Watching the PC camera"; onChange() } }
                }

                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    if (generation != mine) return
                    val data = bytes.toByteArray()
                    val decoded = if (PcCamCodec.looksLikeJpeg(data)) BitmapFactory.decodeByteArray(data, 0, data.size) else null
                    if (decoded == null) { failFrom(webSocket, mine, "The PC sent a picture this phone can't show."); return }
                    main.post {
                        if (generation != mine) return@post
                        bitmap = decoded; frames++; worked = true; tries = 0
                        if (!posted) { posted = true; main.post { posted = false; onChange() } }
                    }
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    webSocket.close(1000, null)
                    finish(mine, code, reason)
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    finish(mine, response?.code ?: -1, "")
                }
            })
        } catch (e: Exception) {
            fail(mine, (e as? SocketRoutes.Problem)?.message ?: "Couldn't reach your PC.")
        }
    }

    override fun stop() {
        generation++
        socket?.close(1000, null); socket = null
        running = false; status = "Stopped"; bitmap = null
    }

    private fun failFrom(webSocket: WebSocket, mine: Int, message: String) {
        webSocket.close(1000, null)
        main.post { if (generation == mine) fail(mine, message); onChange() }
    }

    private fun fail(mine: Int, message: String) {
        if (generation != mine) return
        generation++   // ignore whatever the old socket says next
        socket?.cancel(); socket = null
        running = false; status = "Stopped"; ended = message; bitmap = null
        onChange()
    }

    private fun finish(mine: Int, code: Int, reason: String) = main.post {
        if (generation != mine) return@post
        val heard = frames > 0
        generation++
        socket = null
        if (link.moveOn(code, SenseRetry.leaveHome(code, heard, reason))) { connect(); onChange(); return@post }
        val wait = SenseRetry.waitFor(code, worked, tries)
        if (wait != null) {      // still "running": Stop and leaving the app end the wait too
            tries++; status = "Reconnecting…"; bitmap = null
            val waiting = generation
            main.postDelayed({ if (generation == waiting && running) { connect(); onChange() } }, wait)
            onChange()
            return@post
        }
        running = false; status = "Stopped"; bitmap = null
        ended = link.problem ?: PcCamCodec.endMessage(code, reason, heard || worked)
        onChange()
    }

    private companion object {
        val client: OkHttpClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
            .retryOnConnectionFailure(false).readTimeout(0, TimeUnit.MILLISECONDS).build()
    }
}
