package com.openvibes.smartmail

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime

class SmartMailTest {

    // ------------------------------------------------------------------ JSON parsing (samples from CONTRACT.md)

    private val contractMailJson = """
        {
          "id": 412,
          "thread_id": 77,
          "from": {"kind":"agent","name":"Claude · surflex","key_id":3,"key_name":"claude-pc"},
          "subject": "Need your OK to delete 3 old builds",
          "body": "Found **3 old APK builds**.\n\n- release-0.1.apk\n- release-0.2.apk",
          "preview": "Found 3 old APK builds.",
          "priority": "high",
          "priority_source": "sender",
          "needs_reply": true,
          "choices": ["Delete them", "Keep them"],
          "replied": false,
          "labels": ["builds"],
          "links": [
            {"label":"Open the log","url":"http://100.64.0.1:8780/app/"},
            {"label":"Bad link","url":"javascript:alert(1)"}
          ],
          "attachments": [{"id":9,"name":"log.txt","type":"text/plain","size":2048}],
          "source": {"app":"idlebeat","ref":"session-1234"},
          "count": 1,
          "ai": {"summary":"Wants to delete 3 old APK builds to free 2 GB.","labels":["builds"],"priority":"normal"},
          "created_at": "2026-12-13T10:00:00Z",
          "updated_at": "2026-12-13T10:05:00Z",
          "read_at": null,
          "starred": false,
          "archived": false,
          "snoozed_until": null,
          "trashed_at": null
        }
    """.trimIndent()

    @Test
    fun parsesContractMail() {
        val m = Parse.mail(JSONObject(contractMailJson))
        assertEquals(412L, m.id)
        assertEquals(77L, m.threadId)
        assertEquals("agent", m.from.kind)
        assertEquals("Claude · surflex", m.from.name)
        assertEquals(3L, m.from.keyId)
        assertEquals("claude-pc", m.from.keyName)
        assertEquals("Need your OK to delete 3 old builds", m.subject)
        assertEquals("high", m.priority)
        assertEquals("sender", m.prioritySource)
        assertTrue(m.needsReply)
        assertFalse(m.replied)
        assertTrue(m.waiting)
        assertTrue(m.unread)
        assertEquals(listOf("Delete them", "Keep them"), m.choices)
        assertEquals(listOf("builds"), m.labels)
        // Unsafe javascript: link is filtered out
        assertEquals(1, m.links.size)
        assertEquals("Open the log", m.links[0].label)
        assertEquals(1, m.attachments.size)
        assertEquals(9L, m.attachments[0].id)
        assertFalse(m.attachments[0].isImage)
        assertEquals("Wants to delete 3 old APK builds to free 2 GB.", m.ai?.summary)
        assertEquals("Wants to delete 3 old APK builds to free 2 GB.", m.gist)
    }

    @Test
    fun parsesContractFeed() {
        val feedJson = """
            {
              "seq": 42,
              "events": [
                {"seq": 41, "at": "2026-12-13T10:05:00Z", "type": "mail", "notify": "loud", "new": true, "mail": $contractMailJson},
                {"seq": 42, "at": "2026-12-13T10:06:00Z", "type": "changed", "ids": [410, 411]}
              ]
            }
        """.trimIndent()
        val f = Parse.feed(JSONObject(feedJson))
        assertEquals(42L, f.seq)
        assertEquals(2, f.events.size)
        assertEquals("mail", f.events[0].type)
        assertEquals("loud", f.events[0].notify)
        assertEquals(412L, f.events[0].mail?.id)
        assertEquals("changed", f.events[1].type)
        assertEquals(listOf(410L, 411L), f.events[1].ids)
    }

    @Test
    fun parsesContractWatcherAndSettings() {
        val watcherJson = """
            {
              "id": 5, "name": "Hacker News: self-hosted", "kind": "rss",
              "config": {"url":"https://example.com/feed.xml", "match":"self-hosted|homelab"},
              "interval_s": 1800,
              "priority": "low", "labels": ["news"], "enabled": true,
              "last_run_at": "2026-12-13T09:30:00Z", "last_ok": true, "last_error": "",
              "next_run_at": "2026-12-13T10:00:00Z", "found": 12,
              "created_at": "2026-12-01T00:00:00Z"
            }
        """.trimIndent()
        val w = Parse.watcher(JSONObject(watcherJson))
        assertEquals(5L, w.id)
        assertEquals("Hacker News: self-hosted", w.name)
        assertEquals("rss", w.kind)
        assertEquals("https://example.com/feed.xml", w.config["url"])
        assertEquals("self-hosted|homelab", w.config["match"])
        assertEquals(1800, w.intervalS)
        assertEquals("low", w.priority)
        assertEquals(listOf("news"), w.labels)
        assertTrue(w.enabled)
        assertEquals(true, w.lastOk)
        assertEquals(12, w.found)

        val settingsJson = """
            {
              "quiet_hours": {"on": true, "from": "23:00", "to": "07:30"},
              "digest": {"on": true, "at": "08:30"},
              "default_notify": "high",
              "auto_archive_low_days": 7
            }
        """.trimIndent()
        val s = Parse.settings(JSONObject(settingsJson))
        assertTrue(s.quietHours.on)
        assertEquals("23:00", s.quietHours.from)
        assertEquals("07:30", s.quietHours.to)
        assertTrue(s.digest.on)
        assertEquals("08:30", s.digest.at)
        assertEquals("high", s.defaultNotify)
        assertEquals(7, s.autoArchiveLowDays)
        assertEquals(s, Parse.settings(Parse.settingsJson(s)))
    }

    // ------------------------------------------------------------------ notify mapping

    private fun sampleMail(
        id: Long = 10,
        priority: String = "high",
        needsReply: Boolean = false,
        replied: Boolean = false,
        choices: List<String> = emptyList(),
        count: Int = 1,
        archived: Boolean = false,
        trashedAt: String? = null,
        readAt: String? = null,
    ) = Parse.mail(JSONObject(contractMailJson)).copy(
        id = id,
        priority = priority,
        needsReply = needsReply,
        replied = replied,
        choices = choices,
        count = count,
        archived = archived,
        trashedAt = trashedAt,
        readAt = readAt,
    )

    @Test
    fun notifyMappingChannelsAndActions() {
        // loud + urgent -> Urgent
        val urgentPlan = planFor(sampleMail(priority = "urgent"), "loud")!!
        assertEquals(CH_URGENT, urgentPlan.channel)
        assertEquals("Claude · surflex", urgentPlan.title)
        assertEquals("thread:77", urgentPlan.group)
        assertEquals(listOf(Action.Archive, Action.Read), urgentPlan.actions)

        // loud + high -> Important
        val highPlan = planFor(sampleMail(priority = "high"), "loud")!!
        assertEquals(CH_IMPORTANT, highPlan.channel)

        // quiet -> Quiet
        val quietPlan = planFor(sampleMail(priority = "normal"), "quiet")!!
        assertEquals(CH_QUIET, quietPlan.channel)

        // none -> nothing
        assertNull(planFor(sampleMail(priority = "urgent"), "none"))
        // archived or trashed -> nothing
        assertNull(planFor(sampleMail(archived = true), "loud"))
        assertNull(planFor(sampleMail(trashedAt = "2026-12-13T10:10:00Z"), "loud"))

        // needs_reply with 2 choices -> [Choice 0, Choice 1, Reply]
        val twoChoices = planFor(sampleMail(needsReply = true, choices = listOf("Yes", "No", "Later")), "loud")!!
        assertEquals(
            listOf(Action.Choice(0, "Yes"), Action.Choice(1, "No"), Action.Reply),
            twoChoices.actions,
        )

        // needs_reply with 1 choice -> [Choice 0, Reply, Archive]
        val oneChoice = planFor(sampleMail(needsReply = true, choices = listOf("Approve")), "loud")!!
        assertEquals(listOf(Action.Choice(0, "Approve"), Action.Reply, Action.Archive), oneChoice.actions)

        // needs_reply with no choices -> [Reply, Archive, Read]
        val noChoices = planFor(sampleMail(needsReply = true, choices = emptyList()), "loud")!!
        assertEquals(listOf(Action.Reply, Action.Archive, Action.Read), noChoices.actions)

        // already replied -> [Archive, Read]
        val replied = planFor(sampleMail(needsReply = true, replied = true, choices = listOf("Yes")), "loud")!!
        assertEquals(listOf(Action.Archive, Action.Read), replied.actions)

        // folded mail includes ×n in notification text
        val folded = planFor(sampleMail(count = 6), "loud")!!
        assertTrue(folded.text.contains("×6"))
    }

    // ------------------------------------------------------------------ feed cursor & dedupe

    @Test
    fun feedCursorAndDedupeLogic() {
        val state = FeedState()
        val m1 = sampleMail(id = 100, priority = "normal")
        val ev1 = FeedEvent(seq = 10, at = "", type = "mail", mail = m1, notify = "quiet")

        // First poll only records cursor, emits nothing
        assertEquals(emptyList<FeedEvent>(), state.advance(Feed(seq = 10, events = listOf(ev1))))
        assertEquals(10L, state.cursor)

        // Next poll returns events sorted by seq
        val ev3 = FeedEvent(seq = 13, at = "", type = "changed", ids = listOf(100))
        val ev2 = FeedEvent(seq = 12, at = "", type = "mail", mail = m1, notify = "quiet")
        val out = state.advance(Feed(seq = 13, events = listOf(ev3, ev2)))
        assertEquals(listOf(12L, 13L), out.map { it.seq })
        assertEquals(13L, state.cursor)

        // Notifies first time
        assertTrue(state.shouldNotify(ev2))
        // Does NOT notify twice for same mail at same priority
        assertFalse(state.shouldNotify(ev2))
        // Does NOT notify if priority lowered
        assertFalse(state.shouldNotify(ev2.copy(mail = m1.copy(priority = "low"))))
        // DOES re-notify if folded update raised priority
        assertTrue(state.shouldNotify(ev2.copy(mail = m1.copy(priority = "high", count = 2), notify = "loud")))
        // Does NOT notify again at high
        assertFalse(state.shouldNotify(ev2.copy(mail = m1.copy(priority = "high", count = 3), notify = "loud")))
        // DOES re-notify if raised to urgent
        assertTrue(state.shouldNotify(ev2.copy(mail = m1.copy(priority = "urgent", count = 4), notify = "loud")))

        // Already-read mail never notifies
        val readEv = FeedEvent(seq = 14, at = "", type = "mail", mail = sampleMail(id = 200, readAt = "2026-12-13T10:10:00Z"), notify = "loud")
        assertFalse(state.shouldNotify(readEv))

        // Persistence round-trip
        val restored = FeedState.fromJson(state.toJson())
        assertEquals(13L, restored.cursor)
        assertFalse(restored.shouldNotify(ev2.copy(mail = m1.copy(priority = "urgent"))))

        // Server DB reset (seq < cursor) resyncs cursor cleanly
        assertEquals(emptyList<FeedEvent>(), restored.advance(Feed(seq = 2, events = listOf(ev1))))
        assertEquals(2L, restored.cursor)
    }

    // ------------------------------------------------------------------ Markdown escaping & safety

    @Test
    fun markdownEscapingNoHtmlAndSafeLinks() {
        // Backslash escapes produce literal characters, not formatting
        val escaped = Md.inline("""\*not italic\* and \_also\_ and \`not code\` and \\slash""")
        assertEquals(1, escaped.size)
        assertEquals("""*not italic* and _also_ and `not code` and \slash""", escaped[0].text)
        assertFalse(escaped[0].italic)
        assertFalse(escaped[0].code)

        // Escaped brackets don't form links
        val escLink = Md.inline("""\[not a link](https://example.com)""")
        assertTrue(escLink.none { it.text == "not a link" && it.link != null })

        // Raw HTML is rendered as plain literal text (never parsed/stripped as HTML)
        val html = Md.inline("""<script>alert("xss")</script> <b>bold</b>""")
        assertEquals("""<script>alert("xss")</script> <b>bold</b>""", html.joinToString("") { it.text })
        assertTrue(html.all { it.link == null && !it.bold })

        // Unsafe link schemes are stripped of their URL, keeping plain label only
        for (bad in listOf("javascript:alert(1)", "data:text/html,hi", "file:///etc/passwd", "intent://foo")) {
            assertNull(Md.safeUrl(bad))
            val runs = Md.inline("[click]($bad)")
            assertEquals("click", runs.joinToString("") { it.text })
            assertTrue(runs.all { it.link == null })
        }

        // Safe links work
        val good = Md.inline("See [docs](https://example.com/docs) and <http://100.64.0.1:8770>.")
        val linked = good.filter { it.link != null }
        assertEquals(2, linked.size)
        assertEquals("https://example.com/docs", linked[0].link)
        assertEquals("docs", linked[0].text)
        assertEquals("http://100.64.0.1:8770", linked[1].link)

        // Blocks: headings, task lists, quotes, fenced code, rule
        val blocks = Md.blocks(
            """
            # Deploy summary

            - [x] Build **APK**
            - [ ] Upload `dist`
            > Warning: check logs

            ```bash
            echo "ok"
            ```
            ---
            """.trimIndent()
        )
        assertTrue(blocks[0] is MdBlock.Heading)
        assertEquals(1, (blocks[0] as MdBlock.Heading).level)
        assertTrue(blocks[1] is MdBlock.Item)
        assertEquals("☑", (blocks[1] as MdBlock.Item).mark)
        assertTrue(blocks[2] is MdBlock.Item)
        assertEquals("☐", (blocks[2] as MdBlock.Item).mark)
        assertTrue(blocks[3] is MdBlock.Quote)
        assertTrue(blocks[4] is MdBlock.Code)
        assertEquals("bash", (blocks[4] as MdBlock.Code).lang)
        assertEquals("echo \"ok\"", (blocks[4] as MdBlock.Code).text)
        assertEquals(MdBlock.Rule, blocks[5])
    }

    // ------------------------------------------------------------------ URL, SSE & time helpers

    @Test
    fun serverUrlAndSseParser() {
        assertEquals("http://100.64.0.1:8770/", serverUrl("100.64.0.1:8770"))
        assertEquals("https://mail.example.com/", serverUrl("https://mail.example.com/"))
        assertNull(serverUrl("ftp://100.64.0.1:8770"))
        assertNull(serverUrl("http://user@100.64.0.1:8770"))
        assertNull(serverUrl("http://100.64.0.1:8770/extra"))
        assertNull(serverUrl(""))

        val sse = SseParser()
        assertNull(sse.line(": ping"))
        assertNull(sse.line(""))
        assertNull(sse.line("event: changed"))
        assertNull(sse.line("""data: {"ids":[412]}"""))
        val frame = sse.line("")
        assertNotNull(frame)
        assertEquals("changed", frame!!.first)
        val ev = Parse.streamEvent(frame.first, frame.second)!!
        assertEquals("changed", ev.type)
        assertEquals(listOf(412L), ev.ids)

        assertEquals(2L, backoff(1))
        assertEquals(4L, backoff(2))
        assertEquals(60L, backoff(10))

        val zone = ZoneId.of("UTC")
        val now = Instant.parse("2026-12-13T15:00:00Z")
        assertEquals("10:05", shortTime("2026-12-13T10:05:00Z", now, zone))
        assertEquals("2025-11-01", shortTime("2025-11-01T10:05:00Z", now, zone))
        assertTrue(snoozeOptions(ZonedDateTime.ofInstant(now, zone)).size >= 4)
    }
}
