package com.customerdesk.pro

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Local-First Offline Vault Cache & Session Store for Android.
 * Persists Customer, ADMIN-1, and ADMIN-2 sessions, offline files, PDF previews,
 * metadata, billing ledger, 5 theme preferences, and folder password locks.
 */
class LocalVaultCache(context: Context) {

    private val prefs = context.getSharedPreferences("cdp_vault_prefs_v3", Context.MODE_PRIVATE)
    private val docsDir = File(context.filesDir, "vault_cache/docs").apply { mkdirs() }
    private val previewsDir = File(context.filesDir, "vault_cache/previews").apply { mkdirs() }
    private val metaDir = File(context.filesDir, "vault_cache/meta").apply { mkdirs() }

    private fun safeKey(raw: String): String = raw.replace(Regex("[^A-Za-z0-9_-]"), "_")

    // ── Session & Theme Persistence ──────────────────────────────────────────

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
            Triple(role, token, JSONObject(userStr))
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

    var themeName: String
        get() = prefs.getString("theme_name", "midnight") ?: "midnight"
        set(value) = prefs.edit().putString("theme_name", value).apply()

    var isDarkMode: Boolean
        get() = themeName != "daylight"
        set(value) {
            themeName = if (value) "midnight" else "daylight"
        }

    // ── Binary File & Preview Cache ──────────────────────────────────────────

    private fun docFile(docUid: String) = File(docsDir, "${safeKey(docUid)}.bin")
    private fun previewFile(docUid: String, page: Int) = File(previewsDir, "${safeKey(docUid)}_p$page.png")

    fun hasDocCached(docUid: String): Boolean = docFile(docUid).let { it.isFile && it.length() > 0 }

    fun hasPreviewCached(docUid: String, page: Int = 1): Boolean = previewFile(docUid, page).let { it.isFile && it.length() > 0 }

    fun getDocOrNull(docUid: String): ByteArray? = docFile(docUid).takeIf { it.isFile && it.length() > 0 }?.readBytes()

    fun putDoc(docUid: String, bytes: ByteArray) {
        docFile(docUid).writeBytes(bytes)
    }

    fun putPreview(docUid: String, page: Int, bytes: ByteArray) {
        previewFile(docUid, page).writeBytes(bytes)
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

    fun clearBinaryCache() {
        docsDir.listFiles()?.forEach { it.delete() }
        previewsDir.listFiles()?.forEach { it.delete() }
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

    // ── Persistent Customer Profile, Sync Cooldown & Local Backup Archive ────

    fun saveCustomerProfile(userId: String, profile: JSONObject, activity: JSONArray? = null) {
        val uid = userId.trim().uppercase().ifBlank { return }
        val key = "profile_$uid"
        val existing = loadJsonObject(key)
        val merged = JSONObject(profile.toString())
        if (merged.optString("photo_base64").isBlank() && existing != null) {
            val prevPhoto = existing.optJSONObject("customer")?.optString("photo_base64")
                ?: existing.optString("photo_base64")
            if (prevPhoto.isNotBlank()) merged.put("photo_base64", prevPhoto)
        }
        val actArr = activity ?: existing?.optJSONArray("activity") ?: JSONArray()
        saveJsonObject(key, JSONObject().put("customer", merged).put("activity", actArr))
    }

    fun loadCustomerProfile(userId: String): Pair<JSONObject?, JSONArray?>? {
        val uid = userId.trim().uppercase().ifBlank { return null }
        val obj = loadJsonObject("profile_$uid") ?: return null
        val cust = obj.optJSONObject("customer") ?: obj.takeIf { it.has("user_id") }
        val act = obj.optJSONArray("activity")
        return cust to act
    }

    fun payloadDigest(raw: String): String = sha256(raw)

    fun shouldAutoSync(key: String, ttlMs: Long = 180_000L): Boolean {
        val k = safeKey(key)
        val ts = prefs.getLong("sync_ts_$k", 0L)
        if (ts <= 0L) return true
        return (System.currentTimeMillis() - ts) > ttlMs
    }

    fun markSyncedIfChanged(key: String, digest: String): Boolean {
        val k = safeKey(key)
        val prev = prefs.getString("sync_hash_$k", null)
        prefs.edit()
            .putLong("sync_ts_$k", System.currentTimeMillis())
            .putString("sync_hash_$k", digest)
            .apply()
        return prev == null || prev != digest
    }

    data class BackupStats(
        val profileCount: Int,
        val docCount: Int,
        val previewCount: Int,
        val totalBytes: Long,
    )

    fun getBackupStats(): BackupStats {
        val metas = metaDir.listFiles() ?: emptyArray()
        val docs = docsDir.listFiles() ?: emptyArray()
        val prevs = previewsDir.listFiles() ?: emptyArray()
        val profCount = metas.count { it.name.startsWith("profile_") }
        val total = metas.sumOf { it.length() } + docs.sumOf { it.length() } + prevs.sumOf { it.length() }
        return BackupStats(profCount, docs.size, prevs.size, total)
    }

    fun exportFullBackupZip(context: Context): String {
        val bos = ByteArrayOutputStream()
        ZipOutputStream(bos).use { zos ->
            fun addDir(sub: String, dir: File) {
                dir.listFiles()?.forEach { f ->
                    if (f.isFile && f.length() > 0) {
                        zos.putNextEntry(ZipEntry("$sub/${f.name}"))
                        f.inputStream().use { it.copyTo(zos) }
                        zos.closeEntry()
                    }
                }
            }
            addDir("meta", metaDir)
            addDir("docs", docsDir)
            addDir("previews", previewsDir)
        }
        val bytes = bos.toByteArray()
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
        val name = "CustomerDeskPro-LocalBackup-$stamp.zip"
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val cv = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv)
                ?: throw IllegalStateException("Cannot write local backup ZIP")
            context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
            "Local Backup exported to Downloads/$name (${(bytes.size / 1024).coerceAtLeast(1)} KB)"
        } else {
            val out = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), name)
            out.writeBytes(bytes)
            "Local Backup saved: ${out.absolutePath}"
        }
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
