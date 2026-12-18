package com.openvibes.smartmail

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Call
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

class ApiException(val code: Int, message: String) : IOException(message) {
    val signedOut get() = code == 401
}

/** Ping Mail's JSON API (`/api/v1/…`), authenticated with the session token as a bearer header. */
class Api(val base: String, private val token: String?) {

    private fun url(path: String) = base.trimEnd('/') + "/api/v1" + path

    private fun request(path: String, method: String, body: JSONObject?): Request {
        val b = Request.Builder().url(url(path)).header("Accept", "application/json")
        if (token != null) b.header("Authorization", "Bearer $token")
        val rb = when {
            body != null -> body.toString().toRequestBody(JSON)
            method == "GET" || method == "DELETE" -> null
            else -> ByteArray(0).toRequestBody(JSON)
        }
        return b.method(method, rb).build()
    }

    private suspend fun call(path: String, method: String = "GET", body: JSONObject? = null, client: OkHttpClient = http): JSONObject =
        withContext(Dispatchers.IO) {
            try {
                client.newCall(request(path, method, body)).execute().use { r ->
                    val text = r.body?.string().orEmpty()
                    if (!r.isSuccessful) {
                        val detail = try { JSONObject(text).opt("detail") } catch (e: Exception) { null }
                        val words = when (detail) {
                            is String -> detail
                            is JSONArray -> "The server refused that (${detail.optJSONObject(0)?.optString("msg") ?: "invalid"})"
                            else -> when (r.code) {
                                401 -> "Signed out. Sign in again."
                                404 -> "Not found on this server"
                                429 -> "Too many tries. Wait a few minutes."
                                else -> "The server answered ${r.code}"
                            }
                        }
                        throw ApiException(r.code, words)
                    }
                    if (text.isBlank()) JSONObject() else JSONObject(text)
                }
            } catch (e: ApiException) {
                throw e
            } catch (e: org.json.JSONException) {
                throw ApiException(0, "That address answered, but not like a Ping Mail server")
            } catch (e: IOException) {
                throw ApiException(0, "Can't reach the server. Is Tailscale on?")
            }
        }

    private fun q(v: Any) = URLEncoder.encode(v.toString(), "UTF-8")

    // ---------------------------------------------------------------- auth (no token needed)

    suspend fun health() = Parse.health(call("/health", client = quick))
    suspend fun authState() = Parse.authState(call("/auth/state", client = quick))

    /** Returns the session token and the user. */
    suspend fun login(email: String, password: String, device: String): Pair<String, User> {
        val o = call("/auth/login", "POST", JSONObject().put("email", email).put("password", password).put("device", device))
        return o.getString("token") to Parse.user(o.getJSONObject("user"))
    }

    suspend fun register(email: String, password: String, name: String): Pair<String, User> {
        val o = call("/auth/register", "POST", JSONObject().put("email", email).put("password", password).put("name", name))
        return o.getString("token") to Parse.user(o.getJSONObject("user"))
    }

    suspend fun logout() { call("/auth/logout", "POST") }
    suspend fun me() = Parse.user(call("/auth/me").getJSONObject("user"))

    // ---------------------------------------------------------------- mail

    suspend fun mails(view: String, query: String = "", label: String = "", before: Long = 0, limit: Int = 50, mailbox: String = ""): MailList {
        val p = StringBuilder("/mails?view=${q(view)}&limit=$limit")
        if (mailbox.isNotBlank()) p.append("&mailbox=").append(q(mailbox))
        if (query.isNotBlank()) p.append("&q=").append(q(query.trim()))
        if (label.isNotBlank()) p.append("&label=").append(q(label))
        if (before > 0) p.append("&before=").append(before)
        return Parse.mailList(call(p.toString()))
    }

    suspend fun mail(id: Long) = Parse.thread(call("/mails/$id"))

    suspend fun patch(id: Long, fields: JSONObject): Mail = Parse.mail(call("/mails/$id", "PATCH", fields).getJSONObject("mail"))
    suspend fun read(id: Long, read: Boolean = true) = patch(id, JSONObject().put("read", read))
    suspend fun star(id: Long, on: Boolean) = patch(id, JSONObject().put("starred", on))
    suspend fun archive(id: Long, on: Boolean = true) = patch(id, JSONObject().put("archived", on))
    suspend fun snooze(id: Long, untilIso: String?) = patch(id, JSONObject().put("snoozed_until", untilIso ?: JSONObject.NULL))
    suspend fun priority(id: Long, p: String) = patch(id, JSONObject().put("priority", p))
    suspend fun setLabels(id: Long, labels: List<String>) = patch(id, JSONObject().put("labels", JSONArray(labels)))

    suspend fun trash(id: Long) { call("/mails/$id", "DELETE") }
    suspend fun deleteForever(id: Long) { call("/mails/$id?forever=1", "DELETE") }
    suspend fun restore(id: Long) = Parse.mail(call("/mails/$id/restore", "POST").getJSONObject("mail"))

    suspend fun reply(id: Long, text: String? = null, choice: String? = null): Mail {
        val body = JSONObject()
        if (text != null) body.put("text", text)
        if (choice != null) body.put("choice", choice)
        return Parse.mail(call("/mails/$id/reply", "POST", body).getJSONObject("reply"))
    }

    suspend fun bulk(ids: List<Long>, action: String) {
        call("/mails/bulk", "POST", JSONObject().put("ids", JSONArray(ids)).put("action", action))
    }

    // ---------------------------------------------------------------- agent mailboxes

    suspend fun mailboxes() = Parse.mailboxes(call("/mailboxes"))

    /** A mail from you to an agent's mailbox: a new thread, or (with [threadId]) more in one of its threads. */
    suspend fun writeTo(mailbox: String, subject: String, body: String, threadId: Long? = null, files: List<OutFile> = emptyList()): Mail {
        val o = composeJson(subject, body, threadId, files)
        return Parse.mail(call("/mailboxes/${q(mailbox)}/mails", "POST", o, client = slow).getJSONObject("mail"))
    }

    suspend fun labels() = Parse.labels(call("/labels"))
    suspend fun senders() = Parse.senders(call("/senders"))
    suspend fun sender(id: Long, fields: JSONObject) = Parse.sender(call("/senders/$id", "PATCH", fields).getJSONObject("sender"))

    suspend fun feed(since: Long) = Parse.feed(call("/feed?since=$since"))

    // ---------------------------------------------------------------- watchers and settings

    suspend fun watchers() = Parse.watchers(call("/watchers"))
    suspend fun setWatcher(id: Long, fields: JSONObject) = Parse.watcher(call("/watchers/$id", "PATCH", fields).getJSONObject("watcher"))
    suspend fun runWatcher(id: Long): Pair<Watcher, Int> {
        val o = call("/watchers/$id/run", "POST", client = slow)
        return Parse.watcher(o.getJSONObject("watcher")) to o.optInt("mails")
    }

    suspend fun settings() = Parse.settings(call("/settings"))
    suspend fun saveSettings(s: Settings) = Parse.settings(call("/settings", "PATCH", Parse.settingsJson(s)))

    // ---------------------------------------------------------------- files and the stream

    fun attachmentUrl(id: Long) = url("/attachments/$id")
    fun authHeader() = token?.let { "Bearer $it" }

    /** Downloads an attachment into [dest] (bearer header). */
    suspend fun download(id: Long, dest: File, maxBytes: Long = 64L shl 20) = withContext(Dispatchers.IO) {
        val req = request("/attachments/$id", "GET", null).newBuilder().header("Accept", "*/*").build()
        val r = http.newCall(req).execute()
        r.use {
            if (!it.isSuccessful) throw ApiException(it.code, "Couldn't download the file (${it.code})")
            dest.parentFile?.mkdirs()
            val body = it.body ?: throw ApiException(0, "Empty file")
            if (body.contentLength() > maxBytes) throw ApiException(0, "The file is too big to open here")
            dest.outputStream().use { out -> body.byteStream().copyTo(out) }
        }
        dest
    }

    suspend fun bytes(id: Long, maxBytes: Long = 12L shl 20): ByteArray = withContext(Dispatchers.IO) {
        val req = request("/attachments/$id", "GET", null).newBuilder().header("Accept", "*/*").build()
        http.newCall(req).execute().use {
            if (!it.isSuccessful) throw ApiException(it.code, "Couldn't load the image")
            val body = it.body ?: throw ApiException(0, "Empty file")
            if (body.contentLength() > maxBytes) throw ApiException(0, "Image too big")
            body.bytes()
        }
    }

    /** `GET /stream`, held open. The caller reads lines from the response and cancels the call to stop. */
    fun stream(): Call = streaming.newCall(
        request("/stream", "GET", null).newBuilder().header("Accept", "text/event-stream").build()
    )

    companion object {
        private val JSON = "application/json; charset=utf-8".toMediaType()
        val http: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS).readTimeout(20, TimeUnit.SECONDS).writeTimeout(20, TimeUnit.SECONDS)
            .build()
        private val quick = http.newBuilder().readTimeout(8, TimeUnit.SECONDS).build()
        private val slow = http.newBuilder().readTimeout(60, TimeUnit.SECONDS).build()
        /** The server pings every 20 s; 50 s of silence means the connection is gone. */
        private val streaming = http.newBuilder().readTimeout(50, TimeUnit.SECONDS).retryOnConnectionFailure(false).build()

        fun device(model: String) = "Android · ${model.ifBlank { "phone" }}"
    }
}
