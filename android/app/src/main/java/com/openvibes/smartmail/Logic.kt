package com.openvibes.smartmail

import org.json.JSONObject
import java.time.DayOfWeek
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.TemporalAdjusters
import java.util.Locale

/** Plain logic with no Android in it, so the JVM unit tests can run it. */

// ------------------------------------------------------------------ server address

/**
 * What the user typed → a base URL ending in "/", or null when it can't be a Ping Mail server.
 * "100.64.0.1:8770" → "http://100.64.0.1:8770/". No user info, path, query or other schemes.
 */
fun serverUrl(typed: String): String? {
    var s = typed.trim()
    if (s.isEmpty()) return null
    if (!s.contains("://")) s = "http://$s"
    val scheme = s.substringBefore("://").lowercase()
    if (scheme != "http" && scheme != "https") return null
    val rest = s.substringAfter("://").trimEnd('/')
    if (rest.isEmpty() || rest.any { it == '@' || it == '/' || it == '?' || it == '#' || it.isWhitespace() }) return null
    val host = if (rest.startsWith("[")) rest.substringBefore("]") + "]" else rest.substringBeforeLast(':', rest)
    val port = if (rest.startsWith("[")) rest.substringAfter("]").removePrefix(":") else if (':' in rest) rest.substringAfterLast(':') else ""
    if (host.isEmpty() || host == "[]") return null
    if (!host.startsWith("[") && !host.all { it.isLetterOrDigit() || it == '.' || it == '-' }) return null
    if (port.isNotEmpty() && (port.toIntOrNull() ?: 0) !in 1..65535) return null
    return "$scheme://$rest/"
}

// ------------------------------------------------------------------ agent mailboxes and test hooks

/** A debug `test_open` extra: "inbox", "mail:12", "mailbox:trader", "compose", "compose:trader" … */
data class OpenTarget(val what: String, val arg: String = "")

fun openTarget(raw: String): OpenTarget {
    val parts = raw.trim().split(":", limit = 2)
    return OpenTarget(parts[0].trim().lowercase(), parts.getOrElse(1) { "" }.trim())
}

/** In a mailbox thread: the agents' answers you haven't read yet (opening the thread reads them all). */
fun unreadAgentMails(t: MailThread): List<Long> =
    if (t.mail.mailbox == null) emptyList()
    else t.thread.filter { it.id != t.mail.id && it.unread && it.from.kind != "user" && it.trashedAt == null }.map { it.id }

/** What a row in a mailbox list says above the subject: the agent's name, or "You" with the thread's size. */
fun threadLine(m: Mail, agent: String): String {
    val who = if (m.from.kind == "user") "You" else m.from.name.ifBlank { agent }
    return if (m.threadCount > 1) "$who · ${m.threadCount}" else who
}

// ------------------------------------------------------------------ priorities

val PRIORITIES = listOf("urgent", "high", "normal", "low")

/** Higher is more important; unknown words rank as normal. */
fun rank(priority: String) = when (priority) { "urgent" -> 3; "high" -> 2; "low" -> 0; else -> 1 }

fun priorityWord(p: String) = p.replaceFirstChar { it.uppercase() }

// ------------------------------------------------------------------ notifications

const val CH_URGENT = "urgent"
const val CH_IMPORTANT = "important"
const val CH_QUIET = "quiet"
const val CH_LIVE = "live"

sealed class Action {
    data class Choice(val index: Int, val text: String) : Action()
    data object Reply : Action()
    data object Archive : Action()
    data object Read : Action()
}

/** [silent]: posted without sound (quiet mail on an agent's channel, whose importance is set once for all its mail). */
data class Plan(
    val channel: String, val title: String, val text: String, val group: String, val actions: List<Action>,
    val silent: Boolean = false,
)

/** Android shows at most three buttons on a notification. */
const val MAX_ACTIONS = 3

/**
 * How one mail becomes a notification, or null when it shouldn't notify.
 * loud + urgent → Urgent, loud + anything else → Important, quiet → Quiet, none → nothing.
 * An agent's mail in its mailbox thread goes to that agent's own channel instead (quiet ones silently).
 * Buttons, most useful first, capped at three: up to two quick answers and Reply when the sender waits,
 * then Archive and Mark read.
 */
fun planFor(mail: Mail, notify: String): Plan? {
    if (mail.trashedAt != null || mail.archived) return null
    val channel = when (notify) {
        "loud" -> if (mail.priority == "urgent") CH_URGENT else CH_IMPORTANT
        "quiet" -> CH_QUIET
        else -> return null
    }
    val actions = ArrayList<Action>()
    if (mail.waiting) {
        mail.choices.take(2).forEachIndexed { i, c -> actions += Action.Choice(i, c) }
        actions += Action.Reply
    }
    actions += Action.Archive
    actions += Action.Read
    val text = buildString {
        append(mail.subject)
        if (mail.count > 1) append("  ×").append(mail.count)
        val gist = mail.gist.trim()
        if (gist.isNotEmpty() && gist != mail.subject) append('\n').append(gist)
    }
    val agent = isAgentMail(mail)
    return Plan(
        if (agent) agentChannel(mail.mailbox!!) else channel, mail.from.name, text, "thread:${mail.threadId}",
        actions.take(MAX_ACTIONS), silent = agent && notify == "quiet",
    )
}

// ------------------------------------------------------------------ agent channels

const val GROUP_AGENTS = "agents"
const val AGENT_CHANNEL_PREFIX = "agent:"

fun agentChannel(mailbox: String) = AGENT_CHANNEL_PREFIX + mailbox

/** A mail in a mailbox thread from its agent (not your own mail to it). */
fun isAgentMail(m: Mail): Boolean = !m.mailbox.isNullOrBlank() && m.from.kind != "user" && m.from.kind != "system"

/** The server's default display name: `server-fixer` → "Server Fixer". */
fun defaultDisplay(name: String): String =
    name.split('-').filter { it.isNotEmpty() }.joinToString(" ") { it.replaceFirstChar(Char::titlecase) }.ifEmpty { name }

// ------------------------------------------------------------------ feed cursor and dedupe

/**
 * What the phone remembers between polls: the feed cursor and, per mail id, the highest priority it already
 * notified. A mail notifies once; a folded (deduped) update notifies again only if its priority rose.
 */
class FeedState(var cursor: Long = 0, notified: Map<Long, Int> = emptyMap()) {
    private val notified = LinkedHashMap(notified)

    val size get() = notified.size

    /** Takes a feed answer; returns the events to act on. The first answer only stores the cursor. */
    fun advance(feed: Feed): List<FeedEvent> {
        val first = cursor <= 0
        val reset = feed.seq < cursor          // the server's feed started over (new database): resync
        cursor = feed.seq
        if (first || reset) return emptyList()
        return feed.events.sortedBy { it.seq }
    }

    /** Whether this mail event should post a notification now; records it if so. */
    fun shouldNotify(e: FeedEvent): Boolean {
        val m = e.mail ?: return false
        if (e.type != "mail" || planFor(m, e.notify) == null) return false
        if (m.readAt != null) return false     // already read elsewhere (a fold clears read_at, so updates still pass)
        val r = rank(m.priority)
        val before = notified[m.id]
        if (before != null && r <= before) return false
        notified.remove(m.id)
        notified[m.id] = r
        while (notified.size > LIMIT) notified.remove(notified.keys.first())
        return true
    }

    fun forget(id: Long) { notified.remove(id) }

    fun toJson(): String = JSONObject().put("cursor", cursor)
        .put("notified", JSONObject().apply { notified.forEach { (k, v) -> put(k.toString(), v) } }).toString()

    companion object {
        const val LIMIT = 1000

        fun fromJson(s: String?): FeedState {
            if (s.isNullOrBlank()) return FeedState()
            return try {
                val o = JSONObject(s)
                val n = o.optJSONObject("notified") ?: JSONObject()
                FeedState(o.optLong("cursor"), n.keys().asSequence().mapNotNull { k -> k.toLongOrNull()?.let { it to n.optInt(k) } }.toMap())
            } catch (e: Exception) { FeedState() }
        }
    }
}

// ------------------------------------------------------------------ server-sent events

/** Feeds lines of `text/event-stream` in, gets (event, data) frames out. Comments (": ping") are skipped. */
class SseParser {
    private var event = ""
    private val data = StringBuilder()

    fun line(raw: String): Pair<String, String>? {
        val line = raw.trimEnd('\r')
        if (line.isEmpty()) {
            if (data.isEmpty() && event.isEmpty()) return null
            val out = (event.ifEmpty { "message" }) to data.toString().removeSuffix("\n")
            event = ""; data.clear()
            return out
        }
        if (line.startsWith(":")) return null
        val field = line.substringBefore(':')
        val value = line.substringAfter(':', "").removePrefix(" ")
        when (field) {
            "event" -> event = value
            "data" -> data.append(value).append('\n')
        }
        return null
    }
}

/** Seconds to wait before reconnecting after [failures] failures in a row: 2, 4, 8 … 60. */
fun backoff(failures: Int): Long = minOf(60L, 1L shl failures.coerceIn(1, 6))

// ------------------------------------------------------------------ time

fun instant(iso: String?): Instant? = try { if (iso.isNullOrBlank()) null else Instant.parse(iso) } catch (e: Exception) {
    try { java.time.OffsetDateTime.parse(iso).toInstant() } catch (e2: Exception) { null }
}

fun isoUtc(t: Instant): String = DateTimeFormatter.ISO_INSTANT.format(t.truncatedTo(java.time.temporal.ChronoUnit.SECONDS))

/** The list's time column: "14:05" today, "Mon" this week, "Dec 3" this year, else "2025-12-03". */
fun shortTime(iso: String?, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): String {
    val t = instant(iso)?.atZone(zone) ?: return ""
    val n = now.atZone(zone)
    return when {
        t.toLocalDate() == n.toLocalDate() -> t.format(DateTimeFormatter.ofPattern("HH:mm"))
        Duration.between(t, n).toDays() < 6 && t.isBefore(n) -> t.format(DateTimeFormatter.ofPattern("EEE", Locale.ENGLISH))
        t.year == n.year -> t.format(DateTimeFormatter.ofPattern("MMM d", Locale.ENGLISH))
        else -> t.format(DateTimeFormatter.ISO_LOCAL_DATE)
    }
}

fun longTime(iso: String?, zone: ZoneId = ZoneId.systemDefault()): String =
    instant(iso)?.atZone(zone)?.format(DateTimeFormatter.ofPattern("EEE d MMM yyyy, HH:mm", Locale.ENGLISH)) ?: ""

/** "in 5 min", "3 h ago": for watchers. */
fun relative(iso: String?, now: Instant = Instant.now()): String {
    val t = instant(iso) ?: return "never"
    val s = Duration.between(t, now).seconds
    val a = kotlin.math.abs(s)
    val words = when {
        a < 60 -> return if (s >= 0) "just now" else "in under a minute"
        a < 3600 -> "${a / 60} min"
        a < 86400 -> "${a / 3600} h"
        else -> "${a / 86400} d"
    }
    return if (s >= 0) "$words ago" else "in $words"
}

data class SnoozeOption(val label: String, val until: Instant)

/** Later today (+3 h), This evening (18:00), Tomorrow (08:00), Next week (Monday 08:00). Past choices are left out. */
fun snoozeOptions(now: ZonedDateTime = ZonedDateTime.now()): List<SnoozeOption> {
    val today = now.toLocalDate()
    fun at(d: LocalDate, h: Int) = d.atTime(LocalTime.of(h, 0)).atZone(now.zone).toInstant()
    val out = ArrayList<SnoozeOption>()
    out += SnoozeOption("In 1 hour", now.plusHours(1).toInstant())
    out += SnoozeOption("Later today", now.plusHours(3).toInstant())
    if (now.hour < 17) out += SnoozeOption("This evening", at(today, 18))
    out += SnoozeOption("Tomorrow morning", at(today.plusDays(1), 8))
    out += SnoozeOption("Next week", at(today.with(TemporalAdjusters.next(DayOfWeek.MONDAY)), 8))
    return out
}

fun size(bytes: Long): String = when {
    bytes < 1024 -> "$bytes B"
    bytes < 1024 * 1024 -> "${(bytes + 512) / 1024} KB"
    else -> String.format(Locale.ENGLISH, "%.1f MB", bytes / 1048576.0)
}

/** The sender tile's letter: the first letter or digit of the name. */
fun initial(name: String): String = name.firstOrNull { it.isLetterOrDigit() }?.uppercase() ?: "•"
