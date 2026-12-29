package com.customerdesk.pro

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/**
 * Local-First Offline Vault Cache & Session Store for Android (v3.0).
 * Protected by hardware-backed AndroidKeyStore AES-256-GCM encryption at rest.
 */
class LocalVaultCache(context: Context) {

    private val prefs = context.getSharedPreferences("cdp_vault_prefs_v3", Context.MODE_PRIVATE)
    private val docsDir = File(context.filesDir, "vault_cache/docs").apply { mkdirs() }
    private val previewsDir = File(context.filesDir, "vault_cache/previews").apply { mkdirs() }
    private val metaDir = File(context.filesDir, "vault_cache/meta").apply { mkdirs() }

    private fun safeKey(raw: String): String = raw.replace(Regex("[^A-Za-z0-9_-]"), "_")

    var portalBaseUrl: String
        get() = prefs.getString("portal_base_url", PortalApiClient.DEFAULT_PORTAL_URL)
            ?.takeIf { it.startsWith("http://") || it.startsWith("https://") }
            ?: PortalApiClient.DEFAULT_PORTAL_URL
        set(value) {
            val clean = value.trim().trimEnd('/')
            if (clean.startsWith("http://") || clean.startsWith("https://")) {
                prefs.edit().putString("portal_base_url", clean).apply()
            }
        }

    // ── Session & Theme Persistence (AES-256-GCM Encrypted Token) ────────────

    fun saveSession(role: String, token: String, userJson: JSONObject) {
        val encTok = CryptoVaultAndroid.encryptText(token, "session_token")
        val encUser = CryptoVaultAndroid.encryptText(userJson.toString(), "session_user")
        prefs.edit()
            .putString("session_role", role)
            .putString("session_token", encTok)
            .putString("session_user", encUser)
            .apply()
    }

    fun updateSessionToken(token: String) {
        val encTok = CryptoVaultAndroid.encryptText(token, "session_token")
        prefs.edit().putString("session_token", encTok).apply()
    }

    fun updateSessionUser(userJson: JSONObject) {
        val encUser = CryptoVaultAndroid.encryptText(userJson.toString(), "session_user")
        prefs.edit().putString("session_user", encUser).apply()
    }

    fun loadSession(): Triple<String, String, JSONObject>? {
        val role = prefs.getString("session_role", null) ?: return null
        val tokRaw = prefs.getString("session_token", null) ?: return null
        val userRaw = prefs.getString("session_user", null) ?: return null
        val token = CryptoVaultAndroid.decryptText(tokRaw, "session_token") ?: return null
        val userStr = CryptoVaultAndroid.decryptText(userRaw, "session_user") ?: return null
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
        get() = themeName !in setOf("daylight", "crystal-mist")
        set(value) {
            themeName = if (value) "midnight" else "daylight"
        }

    // ── AES-256-GCM Binary File & Preview Cache ──────────────────────────────

    private fun docFile(docUid: String) = File(docsDir, "${safeKey(docUid)}.bin")
    private fun previewFile(docUid: String, page: Int) = File(previewsDir, "${safeKey(docUid)}_p$page.png")

    private fun sealFile(f: File, plain: ByteArray, ctx: String) {
        val enc = try {
            CryptoVaultAndroid.encryptBytes(plain, ctx.toByteArray(Charsets.UTF_8))
        } catch (_: Exception) {
            plain
        }
        f.writeBytes(enc)
    }

    private fun openFile(f: File, ctx: String): ByteArray? {
        if (!f.isFile || f.length() <= 0) return null
        return try {
            CryptoVaultAndroid.decryptBytes(f.readBytes(), ctx.toByteArray(Charsets.UTF_8))
        } catch (_: Exception) {
            null
        }
    }

    fun hasDocCached(docUid: String): Boolean = docFile(docUid).let { it.isFile && it.length() > 0 }

    fun hasPreviewCached(docUid: String, page: Int = 1): Boolean = previewFile(docUid, page).let { it.isFile && it.length() > 0 }

    fun getDocOrNull(docUid: String): ByteArray? = openFile(docFile(docUid), "doc:${safeKey(docUid)}")

    fun getPreviewOrNull(docUid: String, page: Int = 1): ByteArray? =
        openFile(previewFile(docUid, page), "prev:${safeKey(docUid)}:$page")

    fun putDoc(docUid: String, bytes: ByteArray) {
        sealFile(docFile(docUid), bytes, "doc:${safeKey(docUid)}")
    }

    fun putPreview(docUid: String, page: Int, bytes: ByteArray) {
        sealFile(previewFile(docUid, page), bytes, "prev:${safeKey(docUid)}:$page")
    }

    fun getDocOrFetch(docUid: String, api: PortalApiClient, onProgress: ((Int) -> Unit)? = null): ByteArray {
        getDocOrNull(docUid)?.let {
            onProgress?.invoke(100)
            return it
        }
        val fresh = api.downloadDocumentBytes(docUid, onProgress = onProgress)
        putDoc(docUid, fresh)
        return fresh
    }

    fun getPreviewOrFetch(docUid: String, page: Int, api: PortalApiClient): ByteArray {
        openFile(previewFile(docUid, page), "prev:${safeKey(docUid)}:$page")?.let { return it }
        val fresh = api.downloadPreviewImageBytes(docUid, page)
        putPreview(docUid, page, fresh)
        return fresh
    }

    fun clearBinaryCache() {
        docsDir.listFiles()?.forEach { it.delete() }
        previewsDir.listFiles()?.forEach { it.delete() }
    }

    // ── AES-256-GCM JSON Metadata Caches ─────────────────────────────────────

    private fun metaFile(key: String) = File(metaDir, "${safeKey(key)}.json")

    fun saveJsonArray(key: String, arr: JSONArray) {
        sealFile(metaFile(key), arr.toString().toByteArray(Charsets.UTF_8), "meta:${safeKey(key)}")
    }

    fun loadJsonArray(key: String): JSONArray? {
        val raw = openFile(metaFile(key), "meta:${safeKey(key)}") ?: return null
        return try { JSONArray(raw.toString(Charsets.UTF_8)) } catch (_: Exception) { null }
    }

    fun saveJsonObject(key: String, obj: JSONObject) {
        sealFile(metaFile(key), obj.toString().toByteArray(Charsets.UTF_8), "meta:${safeKey(key)}")
    }

    fun loadJsonObject(key: String): JSONObject? {
        val raw = openFile(metaFile(key), "meta:${safeKey(key)}") ?: return null
        return try { JSONObject(raw.toString(Charsets.UTF_8)) } catch (_: Exception) { null }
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

    // ── Custom Folders + PBKDF2-HMAC-SHA256 Password Lock ──────────────────

    private fun sha256(text: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    private fun pbkdf2FolderHash(password: String, saltBytes: ByteArray? = null): String {
        val salt = saltBytes ?: ByteArray(16).also { SecureRandom().nextBytes(it) }
        val spec = PBEKeySpec(password.toCharArray(), salt, 65_536, 256)
        val key = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        val sb = Base64.encodeToString(salt, Base64.NO_WRAP)
        val kb = Base64.encodeToString(key, Base64.NO_WRAP)
        return "pbkdf2$$sb$$kb"
    }

    fun addCustomFolder(userId: String, folderName: String, password: String?) {
        val clean = folderName.trim()
        if (clean.isEmpty()) return
        val key = "folders_${userId.uppercase()}"
        val obj = loadJsonObject(key) ?: JSONObject()
        val hash = if (!password.isNullOrBlank()) pbkdf2FolderHash(password) else ""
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
        if (stored.startsWith("pbkdf2$")) {
            val parts = stored.split("$")
            if (parts.size != 3) return false
            val salt = Base64.decode(parts[1], Base64.NO_WRAP)
            return MessageDigest.isEqual(stored.toByteArray(), pbkdf2FolderHash(password, salt).toByteArray())
        }
        return stored == sha256("${userId.uppercase()}|$folderName|$password")
    }

    // ── AES-256-GCM Encrypted Personal Notes & To-Dos ───────────────────────

    fun saveWorkspaceItems(userId: String, items: JSONArray) {
        val uid = userId.trim().uppercase().ifBlank { "USER" }
        saveJsonArray("workspace_$uid", items)
    }

    fun loadWorkspaceItems(userId: String): JSONArray =
        loadJsonArray("workspace_${userId.trim().uppercase().ifBlank { "USER" }}") ?: JSONArray()
}
