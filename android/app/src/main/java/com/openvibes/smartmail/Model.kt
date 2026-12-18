package com.openvibes.smartmail

import org.json.JSONArray
import org.json.JSONObject

/** The data the server sends, as CONTRACT.md names it. Parsed with org.json; unknown fields are ignored. */

data class User(val id: Long, val email: String, val name: String, val role: String, val createdAt: String)

data class From(val kind: String, val name: String, val keyId: Long?, val keyName: String)

data class Link(val label: String, val url: String)

data class Attachment(val id: Long, val name: String, val type: String, val size: Long) {
    val isImage get() = type.startsWith("image/") && type.substringAfter('/') in setOf("png", "jpeg", "jpg", "webp", "gif")
}

data class Ai(val summary: String, val labels: List<String>, val priority: String)

data class Mail(
    val id: Long,
    val threadId: Long,
    val from: From,
    val subject: String,
    val body: String,
    val preview: String,
    val priority: String,
    val prioritySource: String,
    val needsReply: Boolean,
    val choices: List<String>,
    val replied: Boolean,
    val labels: List<String>,
    val links: List<Link>,
    val attachments: List<Attachment>,
    val count: Int,
    val ai: Ai?,
    val createdAt: String,
    val updatedAt: String,
    val readAt: String?,
    val starred: Boolean,
    val archived: Boolean,
    val snoozedUntil: String?,
    val trashedAt: String?,
    val mailbox: String? = null,     // the agent mailbox this mail's thread belongs to (0.3.0)
    val toMailbox: String? = null,   // set on mails you wrote to a mailbox
    val replyTo: Long? = null,
    val threadCount: Int = 0,        // only in view=mailbox: how many mails the thread has
) {
    val unread get() = readAt == null
    val waiting get() = needsReply && !replied
    /** What the list and the notification show under the subject: the model's summary, else the body's start. */
    val gist get() = ai?.summary?.takeIf { it.isNotBlank() } ?: preview
}

data class Counts(
    val inbox: Int = 0, val unread: Int = 0, val needs: Int = 0, val starred: Int = 0, val snoozed: Int = 0,
    val mailboxes: Map<String, Int> = emptyMap(),   // per agent mailbox: its answers you haven't read
)

/** An agent mailbox: an address (`name@agents`) you write to; one API key reads it. */
data class Mailbox(
    val id: Long, val name: String, val display: String, val description: String,
    val keyId: Long?, val keyName: String, val createdAt: String, val lastMailAt: String?,
    val unread: Int, val threads: Int,
) {
    val address get() = "$name@agents"
}

data class MailList(val mails: List<Mail>, val counts: Counts)

data class MailThread(val mail: Mail, val thread: List<Mail>)

data class Label(val name: String, val count: Int, val unread: Int)

data class Sender(
    val id: Long, val name: String, val kind: String, val emoji: String,
    val muted: Boolean, val notify: String, val lastAt: String?, val count: Int,
)

data class Watcher(
    val id: Long, val name: String, val kind: String, val config: Map<String, String>,
    val intervalS: Int, val priority: String, val labels: List<String>, val enabled: Boolean,
    val lastRunAt: String?, val lastOk: Boolean?, val lastError: String, val nextRunAt: String?, val found: Int,
)

data class QuietHours(val on: Boolean = false, val from: String = "23:00", val to: String = "07:30")
data class Digest(val on: Boolean = false, val at: String = "08:30")
data class Settings(
    val quietHours: QuietHours = QuietHours(),
    val digest: Digest = Digest(),
    val defaultNotify: String = "high",
    val autoArchiveLowDays: Int = 0,
)

data class AuthState(val needsOwner: Boolean, val registrationOpen: Boolean)
data class Health(val app: String, val version: String, val ok: Boolean, val ai: String)

/** One entry of `GET /feed` or one `mail`/`changed` frame of `GET /stream`. */
data class FeedEvent(
    val seq: Long,
    val at: String,
    val type: String,               // "mail" | "changed"
    val mail: Mail? = null,
    val notify: String = "none",    // "loud" | "quiet" | "none"
    val ids: List<Long> = emptyList(),
    val isNew: Boolean = true,
)

data class Feed(val seq: Long, val events: List<FeedEvent>)

object Parse {
    private fun JSONObject.str(k: String, d: String = ""): String = if (isNull(k)) d else optString(k, d)
    private fun JSONObject.strOrNull(k: String): String? = if (!has(k) || isNull(k)) null else optString(k).ifEmpty { null }
    private fun JSONObject.longOrNull(k: String): Long? = if (!has(k) || isNull(k)) null else optLong(k)

    private fun strings(a: JSONArray?): List<String> =
        if (a == null) emptyList() else (0 until a.length()).mapNotNull { i -> a.opt(i)?.takeIf { it != JSONObject.NULL }?.toString() }

    private fun <T> list(a: JSONArray?, f: (JSONObject) -> T): List<T> =
        if (a == null) emptyList() else (0 until a.length()).mapNotNull { i -> a.optJSONObject(i)?.let(f) }

    fun user(o: JSONObject) = User(o.optLong("id"), o.str("email"), o.str("name"), o.str("role"), o.str("created_at"))

    fun mail(o: JSONObject): Mail {
        val f = o.optJSONObject("from") ?: JSONObject()
        val ai = o.optJSONObject("ai")
        return Mail(
            id = o.optLong("id"),
            threadId = o.optLong("thread_id"),
            from = From(f.str("kind", "app"), f.str("name", "Unknown"), f.longOrNull("key_id"), f.str("key_name")),
            subject = o.str("subject"),
            body = o.str("body"),
            preview = o.str("preview"),
            priority = o.str("priority", "normal").ifEmpty { "normal" },
            prioritySource = o.str("priority_source"),
            needsReply = o.optBoolean("needs_reply"),
            choices = strings(o.optJSONArray("choices")),
            replied = o.optBoolean("replied"),
            labels = strings(o.optJSONArray("labels")),
            links = list(o.optJSONArray("links")) { Link(it.str("label").ifEmpty { it.str("url") }, it.str("url")) }
                .filter { it.url.startsWith("http://") || it.url.startsWith("https://") },
            attachments = list(o.optJSONArray("attachments")) { Attachment(it.optLong("id"), it.str("name"), it.str("type"), it.optLong("size")) },
            count = o.optInt("count", 1).coerceAtLeast(1),
            ai = ai?.let { Ai(it.str("summary"), strings(it.optJSONArray("labels")), it.str("priority")) },
            createdAt = o.str("created_at"),
            updatedAt = o.str("updated_at").ifEmpty { o.str("created_at") },
            readAt = o.strOrNull("read_at"),
            starred = o.optBoolean("starred"),
            archived = o.optBoolean("archived"),
            snoozedUntil = o.strOrNull("snoozed_until"),
            trashedAt = o.strOrNull("trashed_at"),
            mailbox = o.strOrNull("mailbox"),
            toMailbox = o.strOrNull("to_mailbox"),
            replyTo = o.longOrNull("reply_to"),
            threadCount = o.optInt("thread_count"),
        )
    }

    fun counts(o: JSONObject?): Counts {
        if (o == null) return Counts()
        val boxes = o.optJSONObject("mailboxes") ?: JSONObject()
        return Counts(
            o.optInt("inbox"), o.optInt("unread"), o.optInt("needs"), o.optInt("starred"), o.optInt("snoozed"),
            boxes.keys().asSequence().associateWith { boxes.optInt(it) },
        )
    }

    fun mailbox(o: JSONObject): Mailbox {
        val name = o.str("name")
        return Mailbox(
            o.optLong("id"), name, o.str("display").ifEmpty { name }, o.str("description"),
            o.longOrNull("key_id"), o.str("key_name"), o.str("created_at"), o.strOrNull("last_mail_at"),
            o.optInt("unread"), o.optInt("threads"),
        )
    }

    fun mailboxes(o: JSONObject) = list(o.optJSONArray("mailboxes"), ::mailbox)

    fun mailList(o: JSONObject) = MailList(list(o.optJSONArray("mails"), ::mail), counts(o.optJSONObject("counts")))

    fun thread(o: JSONObject) = MailThread(mail(o.getJSONObject("mail")), list(o.optJSONArray("thread"), ::mail))

    fun labels(o: JSONObject) = list(o.optJSONArray("labels")) { Label(it.str("name"), it.optInt("count"), it.optInt("unread")) }

    fun sender(o: JSONObject) = Sender(
        o.optLong("id"), o.str("name"), o.str("kind"), o.str("emoji"), o.optBoolean("muted"),
        o.str("notify", "high").ifEmpty { "high" }, o.strOrNull("last_at"), o.optInt("count"),
    )

    fun senders(o: JSONObject) = list(o.optJSONArray("senders"), ::sender)

    fun watcher(o: JSONObject): Watcher {
        val cfg = o.optJSONObject("config") ?: JSONObject()
        return Watcher(
            o.optLong("id"), o.str("name"), o.str("kind"),
            cfg.keys().asSequence().associateWith { cfg.opt(it)?.toString().orEmpty() },
            o.optInt("interval_s", 1800), o.str("priority", "low"), strings(o.optJSONArray("labels")),
            o.optBoolean("enabled", true), o.strOrNull("last_run_at"),
            if (!o.has("last_ok") || o.isNull("last_ok")) null else o.optBoolean("last_ok"),
            o.str("last_error"), o.strOrNull("next_run_at"), o.optInt("found"),
        )
    }

    fun watchers(o: JSONObject) = list(o.optJSONArray("watchers"), ::watcher)

    fun settings(o: JSONObject): Settings {
        val s = o.optJSONObject("settings") ?: o   // accept either {settings:{…}} or the bare object
        val q = s.optJSONObject("quiet_hours") ?: JSONObject()
        val d = s.optJSONObject("digest") ?: JSONObject()
        return Settings(
            QuietHours(q.optBoolean("on"), q.str("from", "23:00"), q.str("to", "07:30")),
            Digest(d.optBoolean("on"), d.str("at", "08:30")),
            s.str("default_notify", "high"),
            s.optInt("auto_archive_low_days"),
        )
    }

    fun settingsJson(s: Settings): JSONObject = JSONObject()
        .put("quiet_hours", JSONObject().put("on", s.quietHours.on).put("from", s.quietHours.from).put("to", s.quietHours.to))
        .put("digest", JSONObject().put("on", s.digest.on).put("at", s.digest.at))
        .put("default_notify", s.defaultNotify)
        .put("auto_archive_low_days", s.autoArchiveLowDays)

    fun authState(o: JSONObject) = AuthState(o.optBoolean("needs_owner"), o.optBoolean("registration_open"))

    fun health(o: JSONObject) = Health(o.str("app"), o.str("version"), o.optBoolean("ok"), o.str("ai"))

    private fun ids(a: JSONArray?): List<Long> =
        if (a == null) emptyList() else (0 until a.length()).map { a.optLong(it) }.filter { it > 0 }

    fun event(o: JSONObject): FeedEvent = FeedEvent(
        seq = o.optLong("seq"),
        at = o.str("at"),
        type = o.str("type", if (o.has("mail")) "mail" else "changed"),
        mail = o.optJSONObject("mail")?.let(::mail),
        notify = o.str("notify", "none"),
        ids = ids(o.optJSONArray("ids")),
        isNew = o.optBoolean("new", true),
    )

    fun feed(o: JSONObject) = Feed(o.optLong("seq"), list(o.optJSONArray("events"), ::event))

    /** A frame of `GET /stream`: `event: mail|changed|counts` + its `data:` JSON. */
    fun streamEvent(name: String, data: String): FeedEvent? {
        val o = try { JSONObject(data) } catch (e: Exception) { return null }
        return when (name) {
            "mail" -> FeedEvent(0, "", "mail", o.optJSONObject("mail")?.let(::mail) ?: return null,
                o.str("notify", "none"), isNew = o.optBoolean("new", true))
            "changed" -> FeedEvent(0, "", "changed", ids = ids(o.optJSONArray("ids")))
            else -> null
        }
    }
}

/** A file to send with a mail (read from the phone before sending). */
class OutFile(val name: String, val type: String, val bytes: ByteArray)

/** The body of `POST /mailboxes/{name}/mails`. */
fun composeJson(subject: String, body: String, threadId: Long?, files: List<OutFile>): JSONObject {
    val o = JSONObject().put("subject", subject.trim()).put("body", body)
    if (threadId != null) o.put("thread_id", threadId)
    if (files.isNotEmpty()) o.put("attachments", JSONArray(files.map {
        JSONObject().put("name", it.name).put("type", it.type.ifBlank { "application/octet-stream" })
            .put("data_base64", java.util.Base64.getEncoder().encodeToString(it.bytes))
    }))
    return o
}
