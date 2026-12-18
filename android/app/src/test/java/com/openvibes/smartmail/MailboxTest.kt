package com.openvibes.smartmail

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Base64

/** Agent mailboxes (0.3.0): the new fields, counts, the mailbox object, compose bodies and test hooks. */
class MailboxTest {

    private fun mail(extra: String = "", id: Long = 40, kind: String = "agent", readAt: String? = null) = Parse.mail(JSONObject("""
        {"id": $id, "thread_id": 32, "from": {"kind": "$kind", "name": "Trader"},
         "subject": "Re: Watch INFY", "body": "Watching.", "preview": "Watching.", "priority": "normal",
         "created_at": "2026-12-19T10:00:00Z", "updated_at": "2026-12-19T10:00:00Z",
         "read_at": ${if (readAt == null) "null" else "\"$readAt\""} $extra}
    """.trimIndent()))

    @Test
    fun parsesMailboxFieldsOfAMail() {
        val m = mail(""", "mailbox": "trader", "to_mailbox": null, "reply_to": 39, "thread_count": 3""")
        assertEquals("trader", m.mailbox)
        assertNull(m.toMailbox)
        assertEquals(39L, m.replyTo)
        assertEquals(3, m.threadCount)
        val mine = mail(""", "mailbox": "trader", "to_mailbox": "trader", "reply_to": null""", kind = "user")
        assertEquals("trader", mine.toMailbox)
        assertNull(mine.replyTo)
    }

    @Test
    fun oldServersMailsHaveNoMailboxFields() {
        val m = mail()
        assertNull(m.mailbox)
        assertNull(m.toMailbox)
        assertNull(m.replyTo)
        assertEquals(0, m.threadCount)
    }

    @Test
    fun parsesCountsWithAndWithoutMailboxes() {
        val c = Parse.counts(JSONObject("""{"inbox":3,"unread":2,"needs":1,"starred":0,"snoozed":0,"mailboxes":{"trader":1,"garden":0}}"""))
        assertEquals(2, c.unread)
        assertEquals(mapOf("trader" to 1, "garden" to 0), c.mailboxes)
        assertTrue(Parse.counts(JSONObject("""{"inbox":3,"unread":2}""")).mailboxes.isEmpty())
    }

    @Test
    fun parsesMailboxList() {
        val list = Parse.mailboxes(JSONObject("""
            {"mailboxes": [
              {"id":3, "name":"trader", "display":"Trader", "description":"Swing trades on NSE",
               "key_id":7, "key_name":"pingbuddy", "created_at":"2026-12-19T10:00:00Z", "last_mail_at":null,
               "unread":2, "threads":5},
              {"id":4, "name":"server-fixer", "display":"", "description":"", "key_id":null, "key_name":null,
               "created_at":"2026-12-19T10:00:00Z", "last_mail_at":"2026-12-19T11:00:00Z", "unread":0, "threads":0}
            ]}
        """.trimIndent()))
        assertEquals(2, list.size)
        val t = list[0]
        assertEquals("trader@agents", t.address)
        assertEquals(7L, t.keyId)
        assertEquals("pingbuddy", t.keyName)
        assertNull(t.lastMailAt)
        assertEquals(2, t.unread)
        assertEquals(5, t.threads)
        assertEquals("server-fixer", list[1].display)      // an empty display falls back to the name
        assertNull(list[1].keyId)
    }

    @Test
    fun composeBodyCarriesFilesAsBase64() {
        val o = composeJson("  Read this  ", "Body **md**", null, listOf(OutFile("plan.pdf", "", byteArrayOf(37, 80, 68, 70))))
        assertEquals("Read this", o.getString("subject"))
        assertFalse(o.has("thread_id"))
        val f = o.getJSONArray("attachments").getJSONObject(0)
        assertEquals("plan.pdf", f.getString("name"))
        assertEquals("application/octet-stream", f.getString("type"))
        assertEquals("%PDF", String(Base64.getDecoder().decode(f.getString("data_base64"))))
        val more = composeJson("", "Also TCS.", 32L, emptyList())
        assertEquals(32L, more.getLong("thread_id"))
        assertFalse(more.has("attachments"))
    }

    @Test
    fun testOpenTargets() {
        assertEquals(OpenTarget("mailbox", "trader"), openTarget("mailbox:trader"))
        assertEquals(OpenTarget("compose", ""), openTarget("compose"))
        assertEquals(OpenTarget("compose", "garden"), openTarget(" compose:garden "))
        assertEquals(OpenTarget("mail", "12"), openTarget("mail:12"))
    }

    @Test
    fun openingAMailboxThreadReadsEveryAgentAnswer() {
        val mine = mail(""", "mailbox": "trader"""", id = 39, kind = "user", readAt = "2026-12-19T09:00:00Z")
        val older = mail(""", "mailbox": "trader"""", id = 40)
        val latest = mail(""", "mailbox": "trader"""", id = 41)
        assertEquals(listOf(40L), unreadAgentMails(MailThread(latest, listOf(mine, older, latest))))
        val plain = mail(id = 41)
        assertTrue(unreadAgentMails(MailThread(plain, listOf(mail(id = 40), plain))).isEmpty())
    }

    @Test
    fun mailboxRowLine() {
        assertEquals("You · 3", threadLine(mail(""", "thread_count": 3""", kind = "user"), "Trader"))
        assertEquals("Trader", threadLine(mail(""", "thread_count": 1"""), "Trader"))
    }
}
