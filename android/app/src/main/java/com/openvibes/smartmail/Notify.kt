package com.openvibes.smartmail

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationChannelGroup
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.RemoteInput
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.flow.MutableSharedFlow
import java.util.concurrent.TimeUnit

const val ACCENT = 0xFF22C7B8.toInt()
const val EXTRA_MAIL = "mail"
const val EXTRA_ACTION = "action"
const val EXTRA_CHOICE = "choice"
const val EXTRA_REPLY = "reply"
const val TAG_MAIL = "mail"
const val TAG_THREAD = "thread"

/** Tells the open app that mail changed somewhere else (a notification action, the stream, the poll). */
object Bus {
    val changes = MutableSharedFlow<Unit>(extraBufferCapacity = 8)
    fun ping() { changes.tryEmit(Unit) }
}

fun notificationId(mailId: Long) = (mailId % Int.MAX_VALUE).toInt()

object Notify {
    fun channels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        val sound = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
        val attrs = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION).build()
        listOf(
            NotificationChannel(CH_URGENT, "Urgent", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Something is broken or blocked right now. Sound and vibration, also in quiet hours."
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 250, 150, 250)
                setSound(sound, attrs)
            },
            NotificationChannel(CH_IMPORTANT, "Important", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "High-priority mail and agents waiting for an answer"
                setSound(sound, attrs)
            },
            NotificationChannel(CH_QUIET, "Quiet", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Mail that may wait: no sound"
                setSound(null, null)
            },
            NotificationChannel(CH_LIVE, "Live connection", NotificationManager.IMPORTANCE_MIN).apply {
                description = "The ongoing notification while Live mode keeps a connection to your server"
                setShowBadge(false)
                setSound(null, null)
            },
        ).forEach(nm::createNotificationChannel)
    }

    /**
     * One channel per agent mailbox, in the Agents group, named by its display name, so each agent can be muted in
     * Android settings. Made as mailboxes appear and renamed with them; never deleted, so a mailbox made again with
     * the same name keeps the user's choices.
     */
    fun agentChannels(context: Context, boxes: Map<String, String>) {
        val store = Store(context)
        store.agents = store.agents + boxes
        boxes.forEach { (name, display) -> agentChannel(context, name, display) }
    }

    private fun agentChannel(context: Context, name: String, display: String) {
        val nm = context.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannelGroup(NotificationChannelGroup(GROUP_AGENTS, "Agents"))
        nm.createNotificationChannel(
            NotificationChannel(agentChannel(name), display.ifBlank { defaultDisplay(name) }, NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Mail from the agent that reads $name@agents"
                group = GROUP_AGENTS
                setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION),
                    AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION).build())
            }
        )
    }

    fun allowed(context: Context): Boolean =
        NotificationManagerCompat.from(context).areNotificationsEnabled() &&
            (Build.VERSION.SDK_INT < 33 ||
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED)

    fun openIntent(context: Context, mailId: Long): PendingIntent {
        val i = Intent(context, MainActivity::class.java)
            .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(EXTRA_MAIL, mailId)
        return PendingIntent.getActivity(context, notificationId(mailId), i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun actionIntent(context: Context, mail: Mail, action: String, code: Int, mutable: Boolean = false, choice: String = ""): PendingIntent {
        val i = Intent(context, ActionReceiver::class.java)
            .setAction("com.openvibes.smartmail.$action.${mail.id}")   // distinct per mail and action
            .putExtra(EXTRA_MAIL, mail.id).putExtra(EXTRA_ACTION, action).putExtra(EXTRA_CHOICE, choice)
            .putExtra("thread", mail.threadId)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (mutable) PendingIntent.FLAG_MUTABLE else PendingIntent.FLAG_IMMUTABLE)
        return PendingIntent.getBroadcast(context, notificationId(mail.id) * 8 + code, i, flags)
    }

    /** Posts (or replaces) the notification of one mail. */
    fun mail(context: Context, mail: Mail, plan: Plan) {
        if (!allowed(context)) return
        val id = notificationId(mail.id)
        val agent = plan.channel.startsWith(AGENT_CHANNEL_PREFIX)
        if (agent) {
            val name = plan.channel.removePrefix(AGENT_CHANNEL_PREFIX)
            agentChannel(context, name, Store(context).agents[name] ?: defaultDisplay(name))
        }
        val b = NotificationCompat.Builder(context, plan.channel)
            .setSmallIcon(R.drawable.ic_stat_smartmail)
            .setColor(ACCENT)
            .setContentTitle(plan.title)
            .setContentText(plan.text.substringBefore('\n'))
            .setStyle(NotificationCompat.BigTextStyle().bigText(plan.text))
            .setGroup(plan.group)
            .setWhen(instant(mail.updatedAt)?.toEpochMilli() ?: System.currentTimeMillis())
            .setShowWhen(true)
            .setAutoCancel(true)
            .setContentIntent(openIntent(context, mail.id))
            .setCategory(if (mail.waiting) NotificationCompat.CATEGORY_MESSAGE else NotificationCompat.CATEGORY_EMAIL)
            .setPriority(when {
                plan.channel == CH_URGENT || (agent && mail.priority == "urgent" && !plan.silent) -> NotificationCompat.PRIORITY_HIGH
                plan.channel == CH_QUIET || plan.silent -> NotificationCompat.PRIORITY_LOW
                else -> NotificationCompat.PRIORITY_DEFAULT
            })
            .setSilent(plan.silent)
        if (mail.priority != "normal") b.setSubText(priorityWord(mail.priority))
        for (a in plan.actions) when (a) {
            is Action.Choice -> b.addAction(R.drawable.ic_stat_smartmail, a.text,
                actionIntent(context, mail, "choice", 1 + a.index, choice = a.text))
            Action.Reply -> b.addAction(
                NotificationCompat.Action.Builder(R.drawable.ic_stat_smartmail, "Reply",
                    actionIntent(context, mail, "reply", 4, mutable = true))
                    .addRemoteInput(RemoteInput.Builder(EXTRA_REPLY).setLabel("Answer ${mail.from.name}…").build())
                    .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_REPLY)
                    .setAllowGeneratedReplies(false)
                    .build()
            )
            Action.Archive -> b.addAction(
                NotificationCompat.Action.Builder(R.drawable.ic_stat_smartmail, "Archive", actionIntent(context, mail, "archive", 5))
                    .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_ARCHIVE).setShowsUserInterface(false).build()
            )
            Action.Read -> b.addAction(
                NotificationCompat.Action.Builder(R.drawable.ic_stat_smartmail, "Mark read", actionIntent(context, mail, "read", 6))
                    .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_MARK_AS_READ).setShowsUserInterface(false).build()
            )
        }
        try {
            NotificationManagerCompat.from(context).notify(TAG_MAIL, id, b.build())
            summary(context, mail.threadId, plan.channel)
        } catch (e: SecurityException) {
            // permission withdrawn between the check and here
        }
    }

    /** With two or more mails of one thread showing, a summary holds them together (it never sounds itself). */
    private fun summary(context: Context, threadId: Long, channel: String) {
        val nm = context.getSystemService(NotificationManager::class.java)
        val group = "thread:$threadId"
        val children = nm.activeNotifications.filter { it.tag == TAG_MAIL && it.notification.group == group }
        if (children.size < 2) { nm.cancel(TAG_THREAD, notificationId(threadId)); return }
        val style = NotificationCompat.InboxStyle()
        children.take(6).forEach {
            val title = it.notification.extras.getCharSequence("android.title") ?: ""
            val text = it.notification.extras.getCharSequence("android.text") ?: ""
            style.addLine("$title  $text")
        }
        val n = NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_stat_smartmail)
            .setColor(ACCENT)
            .setContentTitle("${children.size} mails in this thread")
            .setStyle(style)
            .setGroup(group)
            .setGroupSummary(true)
            .setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            .setSilent(true)
            .setAutoCancel(true)
            .build()
        try { NotificationManagerCompat.from(context).notify(TAG_THREAD, notificationId(threadId), n) } catch (e: SecurityException) { }
    }

    fun cancel(context: Context, mailId: Long) {
        val nm = context.getSystemService(NotificationManager::class.java)
        val id = notificationId(mailId)
        val shown = nm.activeNotifications.firstOrNull { it.tag == TAG_MAIL && it.id == id }
        nm.cancel(TAG_MAIL, id)
        val group = shown?.notification?.group ?: return
        val left = nm.activeNotifications.count { it.tag == TAG_MAIL && it.id != id && it.notification.group == group }
        if (left < 2) nm.cancel(TAG_THREAD, notificationId(group.substringAfter(':').toLongOrNull() ?: return))
    }

    /** Mail ids that have a notification showing. */
    fun showing(context: Context): Set<Long> =
        context.getSystemService(NotificationManager::class.java).activeNotifications
            .filter { it.tag == TAG_MAIL }.map { it.id.toLong() }.toSet()

    /** After an inline reply: the notification turns into a short, silent confirmation, then goes away. */
    fun done(context: Context, mailId: Long, title: String, text: String, ok: Boolean) {
        if (!allowed(context)) return
        val b = NotificationCompat.Builder(context, CH_QUIET)
            .setSmallIcon(R.drawable.ic_stat_smartmail)
            .setColor(ACCENT)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(openIntent(context, mailId))
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
        if (ok) b.setTimeoutAfter(3000)
        try { NotificationManagerCompat.from(context).notify(TAG_MAIL, notificationId(mailId), b.build()) } catch (e: SecurityException) { }
    }
}

/** Turns feed and stream events into notifications. Shared by the poll worker, Live mode and the app. */
object Feeds {
    /** One `GET /feed` round. Returns how many notifications were posted, or -1 if the server wasn't reachable. */
    suspend fun poll(context: Context): Int {
        val store = Store(context)
        val api = store.api() ?: return 0
        val since = store.feed { it.cursor }
        val feed = try { api.feed(since) } catch (e: ApiException) { return -1 }
        val events = store.feed { it.advance(feed) }
        return handle(context, api, events)
    }

    suspend fun handle(context: Context, api: Api, events: List<FeedEvent>): Int {
        if (events.isEmpty()) return 0
        val store = Store(context)
        var posted = 0
        val recheck = HashSet<Long>()
        for (e in events) {
            when (e.type) {
                "mail" -> {
                    val m = e.mail ?: continue
                    if (m.readAt != null || m.archived || m.trashedAt != null) { Notify.cancel(context, m.id); continue }
                    if (m.id == Store.openMail) continue
                    val plan = planFor(m, e.notify) ?: continue
                    if (store.feed { it.shouldNotify(e) }) { Notify.mail(context, m, plan); posted++ }
                }
                "changed" -> recheck += e.ids
            }
        }
        // Mails read, answered or archived elsewhere: their notifications go.
        val showing = Notify.showing(context)
        for (id in recheck.filter { notificationId(it).toLong() in showing }) {
            try {
                val m = api.mail(id).mail
                if (m.readAt != null || m.archived || m.trashedAt != null || (m.needsReply && m.replied)) Notify.cancel(context, id)
            } catch (e: ApiException) {
                if (e.code == 404) Notify.cancel(context, id)
            }
        }
        Bus.ping()
        return posted
    }
}

class PollWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        Feeds.poll(applicationContext)
        return Result.success()
    }

    companion object {
        private const val NAME = "smartmail-feed"

        fun schedule(context: Context) {
            val wm = WorkManager.getInstance(context)
            if (!Store(context).signedIn) { wm.cancelUniqueWork(NAME); return }
            val request = PeriodicWorkRequestBuilder<PollWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            wm.enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.UPDATE, request)
        }

        fun cancel(context: Context) = WorkManager.getInstance(context).cancelUniqueWork(NAME)
    }
}
