package com.openvibes.smartmail

import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.RemoteInput
import androidx.core.app.ServiceCompat
import androidx.core.content.FileProvider
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Call
import java.io.File

/**
 * Live mode: a foreground service that keeps `GET /api/v1/stream` open so urgent and important
 * mail arrives within seconds. If the stream drops, it reconnects with backoff and falls back
 * to polling `GET /api/v1/feed` every 30 s while disconnected.
 */
class LiveService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var loop: Job? = null
    @Volatile private var activeCall: Call? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            Store(this).live = false
            status.value = "Off"
            stopSelf()
            return START_NOT_STICKY
        }
        Notify.channels(this)
        ServiceCompat.startForeground(
            this, ID, ongoing("Connecting…"),
            if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0,
        )
        if (loop?.isActive != true) loop = scope.launch { run() }
        return START_STICKY
    }

    private suspend fun run() {
        var failures = 0
        var lastPoll = 0L
        while (scope.isActive) {
            val store = Store(this)
            val api = store.api()
            if (!store.live || api == null) {
                status.value = "Off"
                stopSelf()
                return
            }
            // Catch up on any events missed while disconnected.
            val polled = Feeds.poll(this)
            lastPoll = System.currentTimeMillis()
            if (polled >= 0) Bus.ping()

            val host = api.base.substringAfter("://").trimEnd('/')
            var signedOut = false
            try {
                val call = api.stream()
                activeCall = call
                call.execute().use { resp ->
                    if (resp.code == 401) {
                        signedOut = true
                    } else if (resp.isSuccessful) {
                        failures = 0
                        updateStatus("Connected · $host")
                        val source = resp.body?.source()
                        val parser = SseParser()
                        while (scope.isActive && source != null) {
                            val line = source.readUtf8Line() ?: break
                            val frame = parser.line(line) ?: continue
                            val (name, data) = frame
                            if (name == "counts") {
                                Bus.ping()
                                continue
                            }
                            val ev = Parse.streamEvent(name, data) ?: continue
                            Feeds.handle(this, api, listOf(ev))
                        }
                    }
                }
            } catch (_: Exception) {
                // Network dropped or call cancelled: fall through to backoff + fallback poll.
            } finally {
                activeCall = null
            }

            if (!scope.isActive) return
            if (signedOut) {
                updateStatus("Signed out")
                Store(this).live = false
                stopSelf()
                return
            }

            failures++
            val waitSec = backoff(failures)
            updateStatus("Reconnecting in ${waitSec}s · polling every 30 s")
            val deadline = System.currentTimeMillis() + waitSec * 1000L
            while (scope.isActive && System.currentTimeMillis() < deadline) {
                val now = System.currentTimeMillis()
                if (now - lastPoll >= FALLBACK_POLL_MS) {
                    Feeds.poll(this)
                    lastPoll = System.currentTimeMillis()
                }
                val step = minOf(2000L, (deadline - System.currentTimeMillis()).coerceAtLeast(0L))
                if (step > 0) delay(step)
            }
        }
    }

    private fun updateStatus(text: String) {
        status.value = text
        try {
            NotificationManagerCompat.from(this).notify(ID, ongoing(text))
        } catch (_: SecurityException) {
        }
    }

    private fun ongoing(text: String) = NotificationCompat.Builder(this, CH_LIVE)
        .setSmallIcon(R.drawable.ic_stat_smartmail)
        .setColor(ACCENT)
        .setContentTitle("Smart Mail · Live")
        .setContentText(text)
        .setOngoing(true)
        .setOnlyAlertOnce(true)
        .setSilent(true)
        .setContentIntent(
            PendingIntent.getActivity(
                this, ID,
                Intent(this, MainActivity::class.java).setFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        )
        .addAction(
            R.drawable.ic_stat_smartmail, "Stop",
            PendingIntent.getService(
                this, ID + 1,
                Intent(this, LiveService::class.java).setAction(ACTION_STOP),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        )
        .build()

    override fun onDestroy() {
        activeCall?.cancel()
        scope.cancel()
        if (!Store(this).live) status.value = "Off"
        super.onDestroy()
    }

    companion object {
        const val ID = 4201
        const val ACTION_STOP = "com.openvibes.smartmail.STOP_LIVE"
        private const val FALLBACK_POLL_MS = 30_000L
        val status = MutableStateFlow("Off")

        fun apply(context: Context) {
            val s = Store(context)
            val i = Intent(context, LiveService::class.java)
            if (s.live && s.signedIn) {
                try {
                    context.startForegroundService(i)
                } catch (_: Exception) {
                    // Android 12+ may restrict starting FGS from background; it will start when the app opens.
                }
            } else {
                status.value = "Off"
                context.stopService(i)
            }
        }
    }
}

/** Handles notification actions: quick choice, inline reply, archive, mark read. */
class ActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val mailId = intent.getLongExtra(EXTRA_MAIL, 0L)
        val action = intent.getStringExtra(EXTRA_ACTION).orEmpty()
        if (mailId <= 0L || action.isEmpty()) return

        val replyText = RemoteInput.getResultsFromIntent(intent)?.getCharSequence(EXTRA_REPLY)?.toString()?.trim().orEmpty()
        val choice = intent.getStringExtra(EXTRA_CHOICE).orEmpty()
        val pending = goAsync()

        CoroutineScope(Dispatchers.IO).launch {
            try {
                val api = Store(context).api()
                if (api == null) {
                    Notify.done(context, mailId, "Not signed in", "Open Smart Mail to sign in.", ok = false)
                    return@launch
                }
                when (action) {
                    "choice" -> {
                        if (choice.isNotEmpty()) {
                            api.reply(mailId, choice = choice)
                            Notify.done(context, mailId, "Answered", choice, ok = true)
                            Bus.ping()
                        }
                    }
                    "reply" -> {
                        if (replyText.isNotEmpty()) {
                            api.reply(mailId, text = replyText)
                            Notify.done(context, mailId, "Reply sent", replyText, ok = true)
                            Bus.ping()
                        }
                    }
                    "archive" -> {
                        api.archive(mailId, true)
                        Notify.cancel(context, mailId)
                        Bus.ping()
                    }
                    "read" -> {
                        api.read(mailId, true)
                        Notify.cancel(context, mailId)
                        Bus.ping()
                    }
                }
            } catch (e: Exception) {
                Notify.done(context, mailId, "Couldn't complete action", e.message ?: "Server unreachable", ok = false)
            } finally {
                pending.finish()
            }
        }
    }
}

/** Authenticated attachment downloads, inline image decoding, and FileProvider open/share intents. */
object Attachments {
    private fun safeName(name: String, id: Long): String {
        val cleaned = name.replace(Regex("[^A-Za-z0-9._-]"), "_").trim('_').take(80)
        return "${id}_${cleaned.ifEmpty { "attachment" }}"
    }

    suspend fun fetchToCache(context: Context, api: Api, att: Attachment): File {
        val dir = File(context.cacheDir, "attachments")
        val file = File(dir, safeName(att.name, att.id))
        if (file.exists() && file.length() > 0 && (att.size <= 0 || file.length() == att.size)) return file
        return api.download(att.id, file)
    }

    suspend fun loadBitmap(api: Api, att: Attachment, maxDim: Int = 1440): Bitmap? = withContext(Dispatchers.IO) {
        try {
            val bytes = api.bytes(att.id)
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
            var sample = 1
            while (bounds.outWidth / (sample * 2) >= maxDim || bounds.outHeight / (sample * 2) >= maxDim) {
                sample *= 2
            }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
        } catch (_: Exception) {
            null
        }
    }

    fun uriFor(context: Context, file: File): Uri =
        FileProvider.getUriForFile(context, "${context.packageName}.files", file)

    fun open(context: Context, file: File, mime: String, name: String) {
        val uri = uriFor(context, file)
        val type = mime.ifBlank { "*/*" }
        val view = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, type)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        try {
            context.startActivity(view)
        } catch (_: Exception) {
            share(context, file, type, name)
        }
    }

    fun share(context: Context, file: File, mime: String, name: String) {
        val uri = uriFor(context, file)
        val send = Intent(Intent.ACTION_SEND)
            .setType(mime.ifBlank { "*/*" })
            .putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        if (name.isNotEmpty()) {
            send.putExtra(Intent.EXTRA_TITLE, name)
            send.clipData = ClipData.newUri(context.contentResolver, name, uri)
        }
        context.startActivity(Intent.createChooser(send, name.ifEmpty { "Share attachment" }).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}
