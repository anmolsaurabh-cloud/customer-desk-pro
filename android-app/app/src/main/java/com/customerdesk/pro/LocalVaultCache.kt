package com.customerdesk.pro

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

/**
 * Local-First Offline Vault Cache & Session Store for Android.
 * Caches decrypted documents, rendered PDF previews, metadata, billing ledger,
 * custom locked folders, and persists login sessions cleanly.
 */
class LocalVaultCache(context: Context) {

    private val prefs = context.getSharedPreferences("cdp_vault_prefs_v2", Context.MODE_PRIVATE)
    private val docsDir = File(context.filesDir, "vault_cache/docs").apply { mkdirs() }
    private val previewsDir = File(context.filesDir, "vault_cache/previews").apply { mkdirs() }
    private val metaDir = File(context.filesDir, "vault_cache/meta").apply { mkdirs() }

    private fun safeKey(raw: String): String = raw.replace(Regex("[^A-Za-z0-9_-]"), "_")

    // ── Session Persistence ──────────────────────────────────────────────────

    fun saveSession(role: String, token: String, userJson: JSONObject) {
        prefs.edit()
            .putString("session_role", role)
            .putString("session_token", token)
            .putString("session_user", userJson.toString())
            .apply()
    }

    fun updateSessionUser(userJson: JSONObject) {
        prefs.edit().putString("session_user", userJson.toString()).apply()
    }

    fun loadSession(): Triple<String, String, JSONObject>? {
        val role = prefs.getString("session_role", null) ?: return null
        val token = prefs.getString("session_token", null) ?: return null
        val userStr = prefs.getString("session_user", null) ?: return null
        return try {
            // Never restore ADMIN-2 on Android even from stale cache
            val u = JSONObject(userStr)
            if (role == "admin" && (u.optBoolean("is_owner", false) || u.optString("admin_id").equals("ADMIN-2", ignoreCase = true))) {
                clearSession()
                null
            } else {
                Triple(role, token, u)
            }
        } catch (_: Exception) {
            null
        }
    }

    fun clearSession() {
        prefs.edit()
            .remove("session_role")
            .remove("session_token")
            .remove("session_user")
            .apply()
    }

    var isDarkMode: Boolean
        get() = prefs.getBoolean("dark_mode", true)
        set(value) = prefs.edit().putBoolean("dark_mode", value).apply()

    // ── Binary File & Preview Cache ──────────────────────────────────────────

    private fun docFile(docUid: String) = File(docsDir, "${safeKey(docUid)}.bin")
    private fun previewFile(docUid: String, page: Int) = File(previewsDir, "${safeKey(docUid)}_p$page.png")

    fun hasDocCached(docUid: String): Boolean = docFile(docUid).let { it.isFile && it.length() > 0 }

    fun getDocOrNull(docUid: String): ByteArray? = docFile(docUid).takeIf { it.isFile && it.length() > 0 }?.readBytes()

    fun putDoc(docUid: String, bytes: ByteArray) {
        docFile(docUid).writeBytes(bytes)
    }

    fun getDocOrFetch(docUid: String, api: PortalApiClient): ByteArray {
        getDocOrNull(docUid)?.let { return it }
        val fresh = api.downloadDocumentBytes(docUid)
        putDoc(docUid, fresh)
        return fresh
    }

    fun getPreviewOrFetch(docUid: String, page: Int, api: PortalApiClient): ByteArray {
        val f = previewFile(docUid, page)
        if (f.isFile && f.length() > 0) return f.readBytes()
        val fresh = api.downloadPreviewImageBytes(docUid, page)
        f.writeBytes(fresh)
        return fresh
    }

    // ── JSON Metadata Caches ─────────────────────────────────────────────────

    private fun metaFile(key: String) = File(metaDir, "${safeKey(key)}.json")

    fun saveJsonArray(key: String, arr: JSONArray) {
        metaFile(key).writeText(arr.toString())
    }

    fun loadJsonArray(key: String): JSONArray? {
        val f = metaFile(key)
        return if (f.isFile) try { JSONArray(f.readText()) } catch (_: Exception) { null } else null
    }

    fun saveJsonObject(key: String, obj: JSONObject) {
        metaFile(key).writeText(obj.toString())
    }

    fun loadJsonObject(key: String): JSONObject? {
        val f = metaFile(key)
        return if (f.isFile) try { JSONObject(f.readText()) } catch (_: Exception) { null } else null
    }

    // ── Custom Folders + Optional Password Lock ──────────────────────────────

    private fun sha256(text: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    fun addCustomFolder(userId: String, folderName: String, password: String?) {
        val clean = folderName.trim()
        if (clean.isEmpty()) return
        val key = "folders_${userId.uppercase()}"
        val obj = loadJsonObject(key) ?: JSONObject()
        val hash = if (!password.isNullOrBlank()) sha256("${userId.uppercase()}|$clean|$password") else ""
        obj.put(clean, hash)
        saveJsonObject(key, obj)
    }

    fun getCustomFolders(userId: String): Map<String, Boolean> {
        val key = "folders_${userId.uppercase()}"
        val obj = loadJsonObject(key) ?: return emptyMap()
        val out = linkedMapOf<String, Boolean>()
        val it = obj.keys()
        while (it.hasNext()) {
            val k = it.next()
            out[k] = obj.optString(k).isNotEmpty()
        }
        return out
    }

    fun verifyFolderPassword(userId: String, folderName: String, password: String): Boolean {
        val key = "folders_${userId.uppercase()}"
        val obj = loadJsonObject(key) ?: return true
        val stored = obj.optString(folderName)
        if (stored.isEmpty()) return true
        return stored == sha256("${userId.uppercase()}|$folderName|$password")
    }
}
