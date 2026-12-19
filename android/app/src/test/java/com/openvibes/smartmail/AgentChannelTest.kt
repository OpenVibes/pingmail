package com.openvibes.smartmail

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Agent channels (Android 0.4.0): which channel a mail's notification goes to. */
class AgentChannelTest {

    private fun mail(kind: String = "agent", mailbox: String? = "garden-helper", priority: String = "normal", extra: String = "") =
        Parse.mail(JSONObject("""
            {"id": 7, "thread_id": 3, "from": {"kind": "$kind", "name": "Garden Helper"},
             "subject": "Tomatoes need water", "body": "", "preview": "", "priority": "$priority",
             "created_at": "2026-12-19T10:00:00Z", "updated_at": "2026-12-19T10:00:00Z", "read_at": null,
             "mailbox": ${if (mailbox == null) "null" else "\"$mailbox\""} $extra}
        """.trimIndent()))

    @Test
    fun agentMailGoesToItsOwnChannel() {
        val loud = planFor(mail(priority = "urgent"), "loud")!!
        assertEquals("agent:garden-helper", loud.channel)
        assertFalse(loud.silent)
        assertEquals("agent:garden-helper", planFor(mail(priority = "high"), "loud")!!.channel)
    }

    @Test
    fun quietAgentMailIsSilentOnItsChannel() {
        val quiet = planFor(mail(), "quiet")!!
        assertEquals("agent:garden-helper", quiet.channel)
        assertTrue(quiet.silent)
    }

    @Test
    fun agentMailThatShouldNotNotifyStillDoesnt() {
        assertNull(planFor(mail(), "none"))
        assertNull(planFor(mail(extra = """, "archived": true"""), "loud"))
    }

    @Test
    fun everythingElseKeepsUrgentImportantQuiet() {
        assertEquals(CH_URGENT, planFor(mail(mailbox = null, priority = "urgent"), "loud")!!.channel)
        assertEquals(CH_IMPORTANT, planFor(mail(mailbox = null, priority = "high"), "loud")!!.channel)
        val quiet = planFor(mail(mailbox = null), "quiet")!!
        assertEquals(CH_QUIET, quiet.channel)
        assertFalse(quiet.silent)
        assertEquals(CH_QUIET, planFor(mail(mailbox = ""), "quiet")!!.channel)
    }

    @Test
    fun onlyTheAgentsSideOfAMailboxThreadCounts() {
        assertTrue(isAgentMail(mail()))
        assertTrue(isAgentMail(mail(kind = "app")))       // an agent that sends as an app
        assertFalse(isAgentMail(mail(kind = "user")))     // your own mail to the agent
        assertFalse(isAgentMail(mail(kind = "system")))
        assertFalse(isAgentMail(mail(mailbox = null)))
    }

    @Test
    fun agentQuestionsKeepChoicesAndReply() {
        val plan = planFor(mail(priority = "high", extra = """, "needs_reply": true, "choices": ["Water now", "Skip"]"""), "loud")!!
        assertEquals("agent:garden-helper", plan.channel)
        assertEquals(listOf(Action.Choice(0, "Water now"), Action.Choice(1, "Skip"), Action.Reply), plan.actions)
    }

    @Test
    fun channelIdsAndDefaultNames() {
        assertEquals("agent:trader", agentChannel("trader"))
        assertEquals("Garden Helper", defaultDisplay("garden-helper"))
        assertEquals("Trader", defaultDisplay("trader"))
        assertEquals("Bot 2", defaultDisplay("bot-2"))
    }
}
