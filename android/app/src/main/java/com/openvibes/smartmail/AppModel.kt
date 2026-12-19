package com.openvibes.smartmail

import android.app.Application
import android.os.Build
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

sealed class Screen {
    data class SignIn(val askNotifications: Boolean = false) : Screen()
    data object Inbox : Screen()
    data class Mail(val id: Long) : Screen()
    data object Watchers : Screen()
    data object Settings : Screen()
    data object Senders : Screen()
    data class Compose(val to: String = "") : Screen()
}

data class Toast(val text: String, val action: String = "", val run: () -> Unit = {})

data class MailView(val id: String, val label: String)

val MAIL_VIEWS = listOf(
    MailView("inbox", "Inbox"),
    MailView("needs", "Needs you"),
    MailView("starred", "Starred"),
    MailView("snoozed", "Snoozed"),
    MailView("archive", "Archive"),
    MailView("sent", "Sent"),
    MailView("trash", "Trash"),
)

class AppModel(app: Application) : AndroidViewModel(app) {
    val store = Store(app)
    val stack = mutableStateListOf<Screen>()
    var toast by mutableStateOf<Toast?>(null)

    // Inbox state
    var activeView by mutableStateOf("inbox")
    var activeLabel by mutableStateOf("")
    var searchQuery by mutableStateOf("")
    var mails by mutableStateOf<List<Mail>>(emptyList())
    var counts by mutableStateOf(Counts())
    var labels by mutableStateOf<List<Label>>(emptyList())
    var mailboxes by mutableStateOf<List<Mailbox>>(emptyList())
    var activeMailbox by mutableStateOf("")       // set while activeView == "mailbox"
    var hasMore by mutableStateOf(false)
    var loadingMails by mutableStateOf(false)
    var loadingMore by mutableStateOf(false)
    var mailsError by mutableStateOf<String?>(null)

    // Mail detail state
    val threads = mutableStateMapOf<Long, MailThread>()
    var loadingMail by mutableStateOf(false)
    var mailError by mutableStateOf<String?>(null)

    // Watchers state
    var watchers by mutableStateOf<List<Watcher>>(emptyList())
    var loadingWatchers by mutableStateOf(false)
    var watchersError by mutableStateOf<String?>(null)
    val runningWatchers = mutableStateMapOf<Long, Boolean>()

    // Senders state
    var senders by mutableStateOf<List<Sender>>(emptyList())
    var loadingSenders by mutableStateOf(false)
    var sendersError by mutableStateOf<String?>(null)

    // Settings state
    var serverSettings by mutableStateOf<Settings?>(null)
    var loadingSettings by mutableStateOf(false)
    var settingsError by mutableStateOf<String?>(null)
    var liveMode by mutableStateOf(store.live)

    val screen: Screen get() = stack.lastOrNull() ?: if (store.signedIn) Screen.Inbox else Screen.SignIn()

    init {
        if (store.signedIn) {
            stack += Screen.Inbox
            refreshInbox(silent = false)
            refreshLabels()
            refreshMailboxes()
        } else {
            stack += Screen.SignIn()
        }
        viewModelScope.launch {
            Bus.changes.collect {
                if (!store.signedIn) return@collect
                when (val s = screen) {
                    is Screen.Inbox -> { refreshInbox(silent = true); refreshLabels() }
                    is Screen.Mail -> { loadMail(s.id, markRead = false); refreshInbox(silent = true) }
                    else -> {}
                }
            }
        }
    }

    fun goRoot(s: Screen) {
        stack.clear()
        stack += s
    }

    fun open(s: Screen) {
        val top = stack.lastOrNull()
        if (top == s) return
        if (s is Screen.Mail && top is Screen.Mail) {
            stack[stack.lastIndex] = s
        } else {
            stack += s
        }
    }

    fun back(): Boolean {
        if (stack.size <= 1) return false
        stack.removeAt(stack.lastIndex)
        return true
    }

    fun say(text: String, action: String = "", run: () -> Unit = {}) {
        val mine = Toast(text, action, run)
        toast = mine
        viewModelScope.launch {
            delay(if (action.isEmpty()) 3200 else 6500)
            if (toast === mine) toast = null
        }
    }

    fun api(): Api? = store.api()

    private fun onApiError(e: ApiException): String {
        if (e.signedOut) {
            forceSignOut("Signed out. Please sign in again.")
        }
        return e.message ?: "Something went wrong"
    }

    // ---------------------------------------------------------------- auth

    fun completeSignIn(server: String, token: String, user: User, skipNotificationsStep: Boolean = false) {
        val app = getApplication<Application>()
        store.server = server
        store.token = token
        store.email = user.email
        store.name = user.name
        store.role = user.role
        store.resetFeed()
        PollWorker.schedule(app)
        LiveService.apply(app)
        // Seed the feed cursor from now so old mails don't flood notifications.
        viewModelScope.launch { Feeds.poll(app) }

        val shouldAsk = !skipNotificationsStep &&
            Build.VERSION.SDK_INT >= 33 &&
            !Notify.allowed(app) &&
            !store.askedNotifications
        if (shouldAsk) {
            goRoot(Screen.SignIn(askNotifications = true))
        } else {
            enterInbox()
        }
    }

    fun finishNotificationsStep() {
        store.askedNotifications = true
        enterInbox()
    }

    private fun enterInbox() {
        activeView = "inbox"
        activeLabel = ""
        activeMailbox = ""
        searchQuery = ""
        goRoot(Screen.Inbox)
        refreshInbox(silent = false)
        refreshLabels()
        refreshMailboxes()
    }

    fun signOut() {
        val oldApi = store.api()
        viewModelScope.launch {
            try { oldApi?.logout() } catch (_: Exception) { }
        }
        forceSignOut(null)
    }

    private fun forceSignOut(reason: String?) {
        val app = getApplication<Application>()
        store.signOut()
        liveMode = false
        PollWorker.cancel(app)
        LiveService.apply(app)
        mails = emptyList()
        counts = Counts()
        labels = emptyList()
        mailboxes = emptyList()
        activeMailbox = ""
        threads.clear()
        watchers = emptyList()
        senders = emptyList()
        serverSettings = null
        goRoot(Screen.SignIn())
        if (!reason.isNullOrBlank()) say(reason)
    }

    // ---------------------------------------------------------------- inbox

    fun selectView(view: String) {
        activeView = view
        activeLabel = ""
        activeMailbox = ""
        if (screen !is Screen.Inbox) goRoot(Screen.Inbox)
        refreshInbox(silent = false)
    }

    fun selectLabel(label: String) {
        activeLabel = if (activeLabel == label) "" else label
        if (activeLabel.isNotEmpty() && (activeView == "trash" || activeView == "mailbox")) {
            activeView = "inbox"
            activeMailbox = ""
        }
        if (screen !is Screen.Inbox) goRoot(Screen.Inbox)
        refreshInbox(silent = false)
    }

    fun updateSearch(q: String) {
        searchQuery = q
        refreshInbox(silent = true)
    }

    fun refreshInbox(silent: Boolean = false) {
        val api = api() ?: return
        viewModelScope.launch {
            if (!silent) loadingMails = true
            mailsError = null
            try {
                val res = api.mails(view = activeView, query = searchQuery, label = activeLabel, limit = PAGE_SIZE, mailbox = activeMailbox)
                mails = res.mails
                counts = res.counts
                hasMore = res.mails.size >= PAGE_SIZE
                // a mailbox was made or deleted somewhere
                if (res.counts.mailboxes.keys != mailboxes.mapTo(HashSet()) { it.name }) refreshMailboxes()
            } catch (e: ApiException) {
                mailsError = onApiError(e)
            } finally {
                loadingMails = false
            }
        }
    }

    fun loadMoreMails() {
        val api = api() ?: return
        val last = mails.lastOrNull() ?: return
        if (loadingMore || !hasMore) return
        viewModelScope.launch {
            loadingMore = true
            try {
                val res = api.mails(view = activeView, query = searchQuery, label = activeLabel, before = last.id, limit = PAGE_SIZE, mailbox = activeMailbox)
                val existing = mails.mapTo(HashSet()) { it.id }
                val fresh = res.mails.filter { it.id !in existing }
                mails = mails + fresh
                counts = res.counts
                hasMore = res.mails.size >= PAGE_SIZE && fresh.isNotEmpty()
            } catch (e: ApiException) {
                say(onApiError(e))
            } finally {
                loadingMore = false
            }
        }
    }

    fun refreshLabels() {
        val api = api() ?: return
        viewModelScope.launch {
            try { labels = api.labels() } catch (_: ApiException) { }
        }
    }

    // ---------------------------------------------------------------- agent mailboxes

    fun refreshMailboxes() {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                mailboxes = api.mailboxes()
                Notify.agentChannels(getApplication(), mailboxes.associate { it.name to it.display })
            } catch (_: ApiException) { }
        }
    }

    fun selectMailbox(name: String) {
        activeView = "mailbox"
        activeMailbox = name
        activeLabel = ""
        if (screen !is Screen.Inbox) goRoot(Screen.Inbox)
        refreshInbox(silent = false)
    }

    fun mailboxTitle(name: String) = mailboxes.firstOrNull { it.name == name }?.display ?: name

    fun hasMailbox(name: String?) = name != null && mailboxes.any { it.name == name }

    fun compose(to: String = "") {
        if (mailboxes.isEmpty()) refreshMailboxes()
        open(Screen.Compose(to))
    }

    /** Sends a mail to an agent's mailbox; on success shows that mailbox. */
    suspend fun sendTo(mailbox: String, subject: String, body: String, files: List<OutFile>): Boolean {
        val api = api() ?: return false
        return try {
            api.writeTo(mailbox, subject, body, files = files)
            say("Sent to ${mailboxTitle(mailbox)}")
            selectMailbox(mailbox)
            true
        } catch (e: ApiException) {
            say(onApiError(e))
            false
        }
    }

    // ---------------------------------------------------------------- mail detail & actions

    fun openMail(id: Long) {
        Notify.cancel(getApplication(), id)
        open(Screen.Mail(id))
        loadMail(id, markRead = true)
    }

    fun loadMail(id: Long, markRead: Boolean = true) {
        val api = api() ?: return
        viewModelScope.launch {
            if (threads[id] == null) loadingMail = true
            mailError = null
            try {
                val t = api.mail(id)
                threads[id] = t
                if (markRead && t.mail.unread) {
                    val read = api.read(id, true)
                    replaceMail(read)
                    Notify.cancel(getApplication(), id)
                    refreshInbox(silent = true)
                }
                // a mailbox thread reads like a chat: opening it reads every agent answer in it
                val unreadAnswers = if (markRead) unreadAgentMails(t) else emptyList()
                if (unreadAnswers.isNotEmpty()) {
                    api.bulk(unreadAnswers, "read")
                    unreadAnswers.forEach { Notify.cancel(getApplication(), it) }
                    refreshInbox(silent = true)
                }
            } catch (e: ApiException) {
                mailError = onApiError(e)
            } finally {
                loadingMail = false
            }
        }
    }

    private fun replaceMail(updated: Mail) {
        mails = mails.map { if (it.id == updated.id) updated else it }
        threads[updated.id]?.let { t ->
            threads[updated.id] = t.copy(
                mail = updated,
                thread = t.thread.map { if (it.id == updated.id) updated else it },
            )
        }
    }

    private fun removeFromCurrentList(id: Long) {
        mails = mails.filterNot { it.id == id }
    }

    fun archiveMail(mail: Mail, archive: Boolean = true, fromDetail: Boolean = false) {
        val api = api() ?: return
        if (archive) Notify.cancel(getApplication(), mail.id)
        if (archive && activeView != "archive" && activeView != "trash") removeFromCurrentList(mail.id)
        if (!archive && activeView == "archive") removeFromCurrentList(mail.id)
        if (fromDetail) back()
        viewModelScope.launch {
            try {
                val updated = api.archive(mail.id, archive)
                replaceMail(updated)
                refreshInbox(silent = true)
                if (archive) {
                    say("Archived", "Undo") { archiveMail(updated, archive = false) }
                } else {
                    say("Moved to Inbox")
                }
            } catch (e: ApiException) {
                say(onApiError(e))
                refreshInbox(silent = true)
            }
        }
    }

    fun snoozeMail(mail: Mail, untilIso: String?, label: String = "", fromDetail: Boolean = false) {
        val api = api() ?: return
        if (untilIso != null) {
            Notify.cancel(getApplication(), mail.id)
            if (activeView == "inbox" || activeView == "needs") removeFromCurrentList(mail.id)
        } else if (activeView == "snoozed") {
            removeFromCurrentList(mail.id)
        }
        if (fromDetail && untilIso != null) back()
        viewModelScope.launch {
            try {
                val updated = api.snooze(mail.id, untilIso)
                replaceMail(updated)
                refreshInbox(silent = true)
                if (untilIso != null) {
                    val msg = if (label.isNotEmpty()) "Snoozed · $label" else "Snoozed"
                    say(msg, "Undo") { snoozeMail(updated, null) }
                } else {
                    say("Unsnoozed")
                }
            } catch (e: ApiException) {
                say(onApiError(e))
                refreshInbox(silent = true)
            }
        }
    }

    fun starMail(mail: Mail) {
        val api = api() ?: return
        val next = !mail.starred
        replaceMail(mail.copy(starred = next))
        viewModelScope.launch {
            try {
                val updated = api.star(mail.id, next)
                replaceMail(updated)
                refreshInbox(silent = true)
            } catch (e: ApiException) {
                replaceMail(mail)
                say(onApiError(e))
            }
        }
    }

    fun markRead(mail: Mail, read: Boolean, fromDetail: Boolean = false) {
        val api = api() ?: return
        if (read) Notify.cancel(getApplication(), mail.id)
        if (!read && fromDetail) back()
        viewModelScope.launch {
            try {
                val updated = api.read(mail.id, read)
                replaceMail(updated)
                refreshInbox(silent = true)
                if (!read) say("Marked unread")
            } catch (e: ApiException) {
                say(onApiError(e))
            }
        }
    }

    fun setPriority(mail: Mail, priority: String) {
        val api = api() ?: return
        replaceMail(mail.copy(priority = priority, prioritySource = "user"))
        viewModelScope.launch {
            try {
                val updated = api.priority(mail.id, priority)
                replaceMail(updated)
                refreshInbox(silent = true)
                say("Priority set to ${priorityWord(priority)}")
            } catch (e: ApiException) {
                replaceMail(mail)
                say(onApiError(e))
            }
        }
    }

    fun setLabels(mail: Mail, nextLabels: List<String>) {
        val api = api() ?: return
        viewModelScope.launch {
            try {
                val updated = api.setLabels(mail.id, nextLabels)
                replaceMail(updated)
                refreshLabels()
                refreshInbox(silent = true)
            } catch (e: ApiException) {
                say(onApiError(e))
            }
        }
    }

    fun trashMail(mail: Mail, fromDetail: Boolean = false) {
        val api = api() ?: return
        Notify.cancel(getApplication(), mail.id)
        removeFromCurrentList(mail.id)
        if (fromDetail) back()
        viewModelScope.launch {
            try {
                api.trash(mail.id)
                refreshInbox(silent = true)
                say("Moved to Trash", "Undo") { restoreMail(mail) }
            } catch (e: ApiException) {
                say(onApiError(e))
                refreshInbox(silent = true)
            }
        }
    }

    fun restoreMail(mail: Mail, fromDetail: Boolean = false) {
        val api = api() ?: return
        if (activeView == "trash") removeFromCurrentList(mail.id)
        if (fromDetail) back()
        viewModelScope.launch {
            try {
                val updated = api.restore(mail.id)
                replaceMail(updated)
                refreshInbox(silent = true)
                say("Restored")
            } catch (e: ApiException) {
                say(onApiError(e))
            }
        }
    }

    fun deleteForever(mail: Mail, fromDetail: Boolean = false) {
        val api = api() ?: return
        removeFromCurrentList(mail.id)
        if (fromDetail) back()
        viewModelScope.launch {
            try {
                api.deleteForever(mail.id)
                threads.remove(mail.id)
                refreshInbox(silent = true)
                say("Deleted forever")
            } catch (e: ApiException) {
                say(onApiError(e))
                refreshInbox(silent = true)
            }
        }
    }

    suspend fun replyTo(mail: Mail, text: String? = null, choice: String? = null): Boolean {
        val api = api() ?: return false
        val box = mail.mailbox?.takeIf { hasMailbox(it) }
        return try {
            // your own mail in a mailbox thread: add to the conversation through the mailbox
            if (box != null && mail.from.kind == "user") api.writeTo(box, "", text.orEmpty(), threadId = mail.threadId)
            else api.reply(mail.id, text = text, choice = choice)
            Notify.cancel(getApplication(), mail.id)
            val fresh = api.mail(mail.id)
            threads[mail.id] = fresh
            replaceMail(fresh.mail)
            refreshInbox(silent = true)
            say(if (choice != null) "Answered: $choice" else if (box != null) "Sent to ${mailboxTitle(box)}" else "Reply sent")
            true
        } catch (e: ApiException) {
            say(onApiError(e))
            false
        }
    }

    // ---------------------------------------------------------------- watchers

    fun refreshWatchers() {
        val api = api() ?: return
        viewModelScope.launch {
            loadingWatchers = true
            watchersError = null
            try {
                watchers = api.watchers()
            } catch (e: ApiException) {
                watchersError = onApiError(e)
            } finally {
                loadingWatchers = false
            }
        }
    }

    fun toggleWatcher(w: Watcher, enabled: Boolean) {
        val api = api() ?: return
        watchers = watchers.map { if (it.id == w.id) it.copy(enabled = enabled) else it }
        viewModelScope.launch {
            try {
                val updated = api.setWatcher(w.id, JSONObject().put("enabled", enabled))
                watchers = watchers.map { if (it.id == w.id) updated else it }
            } catch (e: ApiException) {
                watchers = watchers.map { if (it.id == w.id) w else it }
                say(onApiError(e))
            }
        }
    }

    fun runWatcher(w: Watcher) {
        val api = api() ?: return
        if (runningWatchers[w.id] == true) return
        runningWatchers[w.id] = true
        viewModelScope.launch {
            try {
                val (updated, count) = api.runWatcher(w.id)
                watchers = watchers.map { if (it.id == w.id) updated else it }
                say(
                    when {
                        count > 0 -> "${w.name}: $count new mail" + if (count == 1) "" else "s"
                        updated.lastOk == false -> "${w.name}: ${updated.lastError.ifEmpty { "failed" }}"
                        else -> "${w.name}: nothing new"
                    }
                )
                if (count > 0) refreshInbox(silent = true)
            } catch (e: ApiException) {
                say(onApiError(e))
            } finally {
                runningWatchers.remove(w.id)
            }
        }
    }

    // ---------------------------------------------------------------- senders

    fun refreshSenders() {
        val api = api() ?: return
        viewModelScope.launch {
            loadingSenders = true
            sendersError = null
            try {
                senders = api.senders()
            } catch (e: ApiException) {
                sendersError = onApiError(e)
            } finally {
                loadingSenders = false
            }
        }
    }

    fun updateSender(s: Sender, muted: Boolean = s.muted, notify: String = s.notify) {
        val api = api() ?: return
        senders = senders.map { if (it.id == s.id) it.copy(muted = muted, notify = notify) else it }
        viewModelScope.launch {
            try {
                val fields = JSONObject().put("muted", muted).put("notify", notify)
                val updated = api.sender(s.id, fields)
                senders = senders.map { if (it.id == s.id) updated else it }
            } catch (e: ApiException) {
                senders = senders.map { if (it.id == s.id) s else it }
                say(onApiError(e))
            }
        }
    }

    // ---------------------------------------------------------------- settings

    fun refreshSettings() {
        val api = api() ?: return
        viewModelScope.launch {
            loadingSettings = true
            settingsError = null
            try {
                serverSettings = api.settings()
            } catch (e: ApiException) {
                settingsError = onApiError(e)
            } finally {
                loadingSettings = false
            }
        }
    }

    fun saveSettings(next: Settings) {
        val api = api() ?: return
        val prev = serverSettings
        serverSettings = next
        viewModelScope.launch {
            try {
                serverSettings = api.saveSettings(next)
            } catch (e: ApiException) {
                serverSettings = prev
                say(onApiError(e))
            }
        }
    }

    fun setLive(enabled: Boolean) {
        store.live = enabled
        liveMode = enabled
        LiveService.apply(getApplication())
    }

    // ---------------------------------------------------------------- debug test hooks

    fun runTestHook(server: String?, email: String?, password: String?, open: String?, notifyMailId: Long, feed: Boolean = false) {
        viewModelScope.launch {
            if (!server.isNullOrBlank() && !email.isNullOrBlank() && !password.isNullOrBlank()) {
                val url = serverUrl(server)
                if (url == null) {
                    say("Invalid test_server: $server")
                    return@launch
                }
                try {
                    val (token, user) = Api(url, null).login(email, password, Api.device(Build.MODEL))
                    completeSignIn(url, token, user, skipNotificationsStep = true)
                } catch (e: ApiException) {
                    say("Test login failed: ${e.message}")
                    return@launch
                }
            }

            if (!store.signedIn) return@launch

            if (!open.isNullOrBlank()) {
                val target = openTarget(open)
                when (target.what) {
                    "mailbox" -> if (target.arg.isNotEmpty()) { refreshMailboxes(); selectMailbox(target.arg) }
                    "compose" -> { goRoot(Screen.Inbox); refreshMailboxes(); open(Screen.Compose(target.arg)) }
                    "inbox" -> selectView("inbox")
                    "needs" -> selectView("needs")
                    "starred" -> selectView("starred")
                    "snoozed" -> selectView("snoozed")
                    "archive" -> selectView("archive")
                    "sent" -> selectView("sent")
                    "trash" -> selectView("trash")
                    "mail" -> {
                        val id = target.arg.toLongOrNull()
                        if (id != null && id > 0) {
                            goRoot(Screen.Inbox)
                            openMail(id)
                        }
                    }
                    "watchers" -> { goRoot(Screen.Watchers); refreshWatchers() }
                    "settings" -> { goRoot(Screen.Settings); refreshSettings() }
                    "notifications" -> { goRoot(Screen.Settings); refreshSettings(); refreshMailboxes() }
                    "senders" -> { goRoot(Screen.Settings); open(Screen.Senders); refreshSenders() }
                }
            }

            // one round of the 15-minute check, now
            if (feed) Feeds.poll(getApplication())

            if (notifyMailId > 0) {
                val api = api() ?: return@launch
                try {
                    val m = api.mail(notifyMailId).mail
                    val plan = planFor(m, "loud") ?: Plan(
                        CH_IMPORTANT, m.from.name,
                        buildString {
                            append(m.subject)
                            val g = m.gist.trim()
                            if (g.isNotEmpty() && g != m.subject) append('\n').append(g)
                        },
                        "thread:${m.threadId}",
                        listOf(Action.Archive, Action.Read),
                    )
                    Notify.mail(getApplication(), m, plan)
                } catch (e: ApiException) {
                    say("test_notify failed: ${e.message}")
                }
            }
        }
    }

    companion object {
        private const val PAGE_SIZE = 50
    }
}
