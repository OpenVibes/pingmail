package com.openvibes.smartmail

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

/**
 * The server address, the session token (encrypted with an AES key that never leaves the Android Keystore),
 * the signed-in user, the feed cursor + what was notified, and the app's own settings.
 */
class Store(context: Context) {
    private val prefs: SharedPreferences = context.applicationContext.getSharedPreferences("smartmail", Context.MODE_PRIVATE)

    var server: String
        get() = prefs.getString("server", "") ?: ""
        set(v) = prefs.edit().putString("server", v).apply()

    var token: String?
        get() = prefs.getString("token", null)?.let { decrypt(it) }
        set(v) = prefs.edit().apply { if (v == null) remove("token") else putString("token", encrypt(v)) }.apply()

    var email: String
        get() = prefs.getString("email", "") ?: ""
        set(v) = prefs.edit().putString("email", v).apply()

    var name: String
        get() = prefs.getString("name", "") ?: ""
        set(v) = prefs.edit().putString("name", v).apply()

    var role: String
        get() = prefs.getString("role", "") ?: ""
        set(v) = prefs.edit().putString("role", v).apply()

    val signedIn get() = server.isNotEmpty() && token != null

    fun api(): Api? {
        val t = token ?: return null
        if (server.isEmpty()) return null
        return Api(server, t)
    }

    // ---------------------------------------------------------------- feed

    /** Cursor + notified ids, read and written together under a lock (worker, service and app share it). */
    fun <T> feed(block: (FeedState) -> T): T = synchronized(LOCK) {
        val s = FeedState.fromJson(prefs.getString("feed", null))
        val out = block(s)
        prefs.edit().putString("feed", s.toJson()).commit()
        out
    }

    fun resetFeed() = synchronized(LOCK) { prefs.edit().remove("feed").commit() }

    // ---------------------------------------------------------------- app settings

    /** Live mode: the foreground service holding the event stream open. */
    var live: Boolean
        get() = prefs.getBoolean("live", false)
        set(v) = prefs.edit().putBoolean("live", v).apply()

    /** Agent mailboxes seen so far, name → display name: names their channels when a mail arrives in the background. */
    var agents: Map<String, String>
        get() = try {
            val o = JSONObject(prefs.getString("agents", "{}") ?: "{}")
            o.keys().asSequence().associateWith { o.optString(it) }
        } catch (e: Exception) { emptyMap() }
        set(v) = prefs.edit().putString("agents", JSONObject(v).toString()).apply()

    var askedNotifications: Boolean
        get() = prefs.getBoolean("asked.notifications", false)
        set(v) = prefs.edit().putBoolean("asked.notifications", v).apply()

    fun signOut() {
        prefs.edit().remove("token").remove("feed").remove("live").remove("name").remove("role").apply()
    }

    // ---------------------------------------------------------------- Keystore

    private fun secretKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, secretKey())
        return Base64.encodeToString(c.iv + c.doFinal(plain.toByteArray()), Base64.NO_WRAP)
    }

    private fun decrypt(stored: String): String? = try {
        val raw = Base64.decode(stored, Base64.NO_WRAP)
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, raw, 0, 12))
        String(c.doFinal(raw, 12, raw.size - 12))
    } catch (e: Exception) {
        null
    }

    companion object {
        private const val ALIAS = "smartmail-token"
        private val LOCK = Any()
        /** The mail open on screen while the app is in front: it needs no notification. */
        @Volatile var openMail: Long = 0
    }
}
