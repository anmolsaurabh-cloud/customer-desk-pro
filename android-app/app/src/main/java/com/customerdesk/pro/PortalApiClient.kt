package com.customerdesk.pro

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.util.zip.GZIPInputStream

/**
 * Customer Desk Pro — Unified Cloud Portal API Client for Android (v3.0).
 * Supports Customer Vault, ADMIN-1 Support, ADMIN-2 Owner (2FA),
 * Per-Customer Categories, Protected Profile + Custom Fields, and ADMIN-2 Sub-Categories.
 */
class PortalApiClient(
    @Volatile var baseUrl: String = DEFAULT_PORTAL_URL,
    initialToken: String? = null,
) {

    companion object {
        const val DEFAULT_PORTAL_URL = "https://customer-desk-pro.onrender.com"
        private const val USER_AGENT = "CustomerDeskPro-Android/4.2"
    }

    data class ApkReleaseInfo(
        val tag: String,
        val version: String,
        val notes: String,
        val downloadUrl: String,
        val sizeBytes: Long,
    )

    data class AuthResult(
        val role: String, // "customer", "admin", or "admin_p2"
        val token: String,
        val userJson: JSONObject,
    )

    @Volatile
    var sessionToken: String? = initialToken

    @Volatile
    var folderTokens: List<String> = emptyList()

    private fun cleanBase(): String = baseUrl.trim().trimEnd('/')

    private fun request(
        method: String,
        path: String,
        body: JSONObject? = null,
        auth: Boolean = true,
        timeoutMs: Int = 35_000,
        onUploadProgress: ((Int) -> Unit)? = null,
    ): JSONObject {
        val conn = (URL("${cleanBase()}$path").openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15_000
            readTimeout = timeoutMs
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Accept-Encoding", "gzip")
            setRequestProperty("User-Agent", USER_AGENT)
            if (auth && !sessionToken.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $sessionToken")
            }
            if (auth && folderTokens.isNotEmpty()) {
                setRequestProperty("X-Folder-Tokens", folderTokens.joinToString(","))
            }
            if (body != null) {
                doOutput = true
                val rawBytes = body.toString().toByteArray(Charsets.UTF_8)
                if (onUploadProgress != null && rawBytes.isNotEmpty()) {
                    setFixedLengthStreamingMode(rawBytes.size)
                    onUploadProgress(0)
                    outputStream.use { out ->
                        val chunkSz = maxOf(2048, minOf(16384, rawBytes.size / 20))
                        var offset = 0
                        while (offset < rawBytes.size) {
                            val len = minOf(chunkSz, rawBytes.size - offset)
                            out.write(rawBytes, offset, len)
                            offset += len
                            onUploadProgress(((offset * 100L) / rawBytes.size).toInt().coerceIn(0, 100))
                        }
                        out.flush()
                    }
                } else {
                    outputStream.use { it.write(rawBytes) }
                }
            }
        }
        val code = conn.responseCode
        val rawStream = if (code in 200..299) conn.inputStream else conn.errorStream
        val stream = if (rawStream != null && conn.contentEncoding.equals("gzip", ignoreCase = true)) {
            GZIPInputStream(rawStream)
        } else {
            rawStream
        }
        val text = if (stream != null) {
            BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
        } else {
            ""
        }
        val json = try {
            JSONObject(text.ifBlank { """{"ok":false,"error":"HTTP $code"}""" })
        } catch (_: Exception) {
            JSONObject().put("ok", false).put("error", "HTTP $code")
        }
        if (code !in 200..299 || !json.optBoolean("ok", false)) {
            throw HttpStatusException(code, json.optString("error", "HTTP $code"))
        }
        return json
    }

    class HttpStatusException(val statusCode: Int, message: String) : IllegalStateException(message)

    fun cloneWithToken(token: String): PortalApiClient = PortalApiClient(baseUrl, token)

    fun fetchAuthConfig(): JSONObject = request("GET", "/api/auth/config", auth = false, timeoutMs = 10_000)

    fun signInUnified(userId: String, password: String): AuthResult {
        val uid = userId.trim()
        try {
            val admRes = request(
                "POST",
                "/api/admin/login",
                JSONObject().put("admin_id", uid).put("password", password),
                auth = false,
            )
            val admObj = admRes.optJSONObject("admin") ?: JSONObject()
            if (admRes.optBoolean("requires_password2", false)) {
                val preauth = admRes.getString("preauth_token")
                return AuthResult("admin_p2", preauth, admObj)
            }
            val tok = admRes.getString("token")
            sessionToken = tok
            return AuthResult("admin", tok, admObj)
        } catch (ex: HttpStatusException) {
            if (ex.statusCode == 429) throw IllegalStateException(ex.message)
        }

        val custRes = request(
            "POST",
            "/api/auth/login",
            JSONObject().put("user_id", uid).put("password", password),
            auth = false,
        )
        val tok = custRes.getString("token")
        sessionToken = tok
        return AuthResult("customer", tok, custRes.getJSONObject("customer"))
    }

    fun verifyAdminP2(preauthToken: String, password2: String): AuthResult {
        val res = request(
            "POST",
            "/api/admin/verify-p2",
            JSONObject().put("preauth_token", preauthToken).put("password2", password2),
            auth = false,
        )
        val tok = res.getString("token")
        sessionToken = tok
        return AuthResult("admin", tok, res.getJSONObject("admin"))
    }

    fun recoverAdminPassword(adminId: String, recoveryCode: String, newPassword: String): String {
        val res = request(
            "POST",
            "/api/admin/recover",
            JSONObject()
                .put("admin_id", adminId.trim())
                .put("recovery_code", recoveryCode.trim())
                .put("new_password", newPassword),
            auth = false,
        )
        return res.optString("message", "Admin password reset successfully.")
    }

    fun loginCustomerOnly(userId: String, password: String): AuthResult {
        val res = request(
            "POST",
            "/api/auth/login",
            JSONObject().put("user_id", userId.trim()).put("password", password),
            auth = false,
        )
        return AuthResult("customer", res.getString("token"), res.getJSONObject("customer"))
    }

    fun registerCustomer(
        userId: String,
        fullName: String,
        phone: String,
        email: String,
        address: String,
        dob: String,
        bloodGroup: String,
        password: String,
    ): AuthResult {
        val res = request(
            "POST",
            "/api/auth/register",
            JSONObject()
                .put("user_id", userId.trim())
                .put("full_name", fullName.trim())
                .put("phone", phone.trim())
                .put("email", email.trim())
                .put("address", address.trim())
                .put("dob", dob.trim())
                .put("blood_group", bloodGroup.trim())
                .put("password", password),
            auth = false,
        )
        val tok = res.getString("token")
        sessionToken = tok
        return AuthResult("customer", tok, res.getJSONObject("customer"))
    }

    fun unifiedRecover(accountId: String, proof: String, newPassword: String = ""): Pair<Boolean, String> {
        val body = JSONObject()
            .put("account_id", accountId.trim())
            .put("proof", proof.trim())
            .put("new_password", newPassword)
        val res = request("POST", "/api/auth/unified-recover", body, auth = false)
        return res.optBoolean("reset", false) to res.optString("message", "Recovery request submitted.")
    }

    fun forgotPassword(userId: String, phone: String): String {
        val res = request(
            "POST",
            "/api/auth/forgot",
            JSONObject().put("user_id", userId.trim()).put("phone", phone.trim()),
            auth = false,
        )
        return res.optString("message", "Reset request submitted.")
    }

    fun logout(isAdmin: Boolean) {
        try {
            request("POST", if (isAdmin) "/api/admin/logout" else "/api/auth/logout", JSONObject(), auth = true)
        } catch (_: Exception) {
        } finally {
            sessionToken = null
        }
    }

    // ── Customer APIs ────────────────────────────────────────────────────────

    fun getMe(): JSONObject = request("GET", "/api/me", auth = true)

    fun customerBootstrap(): JSONObject = request("GET", "/api/customer/bootstrap", auth = true)

    fun fetchRuntimeConfig(): JSONObject? = try {
        request("GET", "/api/app/runtime-config", auth = false, timeoutMs = 8_000)
    } catch (_: Exception) {
        null
    }

    fun checkLatestApkReleaseDetailed(
        currentVersion: String = "4.2.2",
        repo: String = "anmolsaurabh-cloud/customer-desk-pro",
    ): ApkReleaseInfo? {
        val conn = (URL("https://api.github.com/repos/$repo/releases/latest").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 20_000
            setRequestProperty("Accept", "application/vnd.github+json")
            setRequestProperty("User-Agent", USER_AGENT)
        }
        try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw HttpStatusException(code, "GitHub release check HTTP $code")
            }
            val text = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val json = JSONObject(text)
            val tag = json.optString("tag_name").trim()
            val remoteVer = tag.trimStart('v', 'V')
            if (remoteVer.isBlank() || remoteVer == currentVersion) return null
            val rParts = remoteVer.split(".").map { it.filter(Char::isDigit).toIntOrNull() ?: 0 }
            val cParts = currentVersion.split(".").map { it.filter(Char::isDigit).toIntOrNull() ?: 0 }
            val maxLen = maxOf(rParts.size, cParts.size)
            var newer = false
            for (i in 0 until maxLen) {
                val rv = rParts.getOrElse(i) { 0 }
                val cv = cParts.getOrElse(i) { 0 }
                if (rv > cv) { newer = true; break }
                if (rv < cv) return null
            }
            if (!newer) return null
            val assets = json.optJSONArray("assets") ?: return null
            for (i in 0 until assets.length()) {
                val a = assets.getJSONObject(i)
                val name = a.optString("name")
                if (name.endsWith(".apk", ignoreCase = true)) {
                    val cleanNotes = json.optString("body")
                        .lines()
                        .map { it.trim().trimStart('#', '*', '-', '•').trim() }
                        .filter { it.isNotBlank() && !it.startsWith("<!--") }
                        .take(5)
                        .joinToString("\n• ", prefix = "• ")
                    return ApkReleaseInfo(
                        tag = tag,
                        version = remoteVer,
                        notes = cleanNotes.ifBlank { "• Security, speed, and Frosted UI updates." },
                        downloadUrl = a.optString("browser_download_url"),
                        sizeBytes = a.optLong("size", 0L),
                    )
                }
            }
            return null
        } finally {
            try { conn.disconnect() } catch (_: Throwable) {}
        }
    }

    fun checkLatestApkRelease(
        currentVersion: String = "4.2.2",
        repo: String = "anmolsaurabh-cloud/customer-desk-pro",
    ): Pair<String, String>? {
        val rel = checkLatestApkReleaseDetailed(currentVersion, repo) ?: return null
        return rel.tag to rel.downloadUrl
    }

    fun manageFolderLock(
        scopeType: String,
        scopeKey: String,
        action: String,
        currentPassword: String = "",
        newPassword: String = "",
    ): JSONObject {
        val body = JSONObject()
            .put("scope_type", scopeType.trim().lowercase())
            .put("scope_key", scopeKey.trim())
            .put("action", action.trim().lowercase())
        if (currentPassword.isNotEmpty()) body.put("current_password", currentPassword)
        if (newPassword.isNotEmpty()) body.put("new_password", newPassword)
        return request("POST", "/api/me/folders/lock", body, auth = true)
    }

    fun unlockFolder(scopeType: String, scopeKey: String, password: String): String {
        val res = request(
            "POST",
            "/api/me/folders/unlock",
            JSONObject()
                .put("scope_type", scopeType.trim().lowercase())
                .put("scope_key", scopeKey.trim())
                .put("password", password),
            auth = true,
        )
        return res.optString("folder_token")
    }

    fun relockFolders(tokens: List<String>) {
        if (tokens.isEmpty()) return
        try {
            request(
                "POST",
                "/api/me/folders/relock",
                JSONObject().put("tokens", JSONArray(tokens)),
                auth = true,
                timeoutMs = 8_000,
            )
        } catch (_: Exception) {}
    }

    fun customerAddSubCategories(
        category: String,
        names: List<String>,
        folderPassword: String = "",
    ): Pair<Map<String, List<String>>, Any?> {
        val arr = JSONArray()
        names.forEach { if (it.isNotBlank()) arr.put(it.trim()) }
        val body = JSONObject().put("category", category.trim()).put("names", arr)
        if (folderPassword.isNotEmpty()) body.put("folder_password", folderPassword)
        val res = request("POST", "/api/me/subcategories", body, auth = true)
        return parseSubCatMap(res.optJSONObject("sub_categories")) to res.opt("folder_locks")
    }

    fun customerDeleteSubCategory(
        category: String,
        name: String,
        folderPassword: String = "",
    ): Pair<Map<String, List<String>>, Any?> {
        val body = JSONObject().put("category", category.trim()).put("name", name.trim())
        if (folderPassword.isNotEmpty()) body.put("folder_password", folderPassword)
        val res = request("POST", "/api/me/subcategories/delete", body, auth = true)
        return parseSubCatMap(res.optJSONObject("sub_categories")) to res.opt("folder_locks")
    }

    private fun parseSubCatMap(obj: JSONObject?): Map<String, List<String>> {
        if (obj == null) return emptyMap()
        val out = linkedMapOf<String, List<String>>()
        val keys = obj.keys()
        while (keys.hasNext()) {
            val k = keys.next()
            val arr = obj.optJSONArray(k) ?: continue
            val list = (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
            out[k] = list
        }
        return out
    }

    fun addCustomerCategory(
        name: String,
        folderPassword: String = "",
    ): Triple<List<String>, Map<String, List<String>>, Any?> {
        val body = JSONObject().put("name", name.trim())
        if (folderPassword.isNotEmpty()) body.put("folder_password", folderPassword)
        val res = request("POST", "/api/me/categories", body, auth = true)
        val arr = res.optJSONArray("categories")
        val cats = if (arr != null) (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } } else emptyList()
        return Triple(cats, parseSubCatMap(res.optJSONObject("sub_categories")), res.opt("folder_locks"))
    }

    fun deleteCustomerCategory(
        name: String,
        folderPassword: String = "",
    ): Triple<List<String>, Map<String, List<String>>, Any?> {
        val body = JSONObject().put("name", name.trim())
        if (folderPassword.isNotEmpty()) body.put("folder_password", folderPassword)
        val res = request("POST", "/api/me/categories/delete", body, auth = true)
        val arr = res.optJSONArray("categories")
        val cats = if (arr != null) (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } } else emptyList()
        return Triple(cats, parseSubCatMap(res.optJSONObject("sub_categories")), res.opt("folder_locks"))
    }

    fun updateMyProfile(
        fullName: String,
        phone: String,
        email: String,
        address: String,
        dob: String,
        bloodGroup: String,
        customFields: JSONArray,
        fatherName: String = "",
        motherName: String = "",
        profileOrder: JSONArray? = null,
    ): JSONObject {
        val payload = JSONObject()
            .put("full_name", fullName.trim())
            .put("phone", phone.trim())
            .put("email", email.trim())
            .put("address", address.trim())
            .put("dob", dob.trim())
            .put("blood_group", bloodGroup.trim())
            .put("father_name", fatherName.trim())
            .put("mother_name", motherName.trim())
            .put("custom_fields", customFields)
        if (profileOrder != null) {
            payload.put("profile_order", profileOrder)
        }
        val res = request(
            "PUT",
            "/api/me/profile",
            payload,
            auth = true,
        )
        return res.getJSONObject("customer")
    }

    fun getLedger(): JSONObject = request("GET", "/api/me/ledger", auth = true).getJSONObject("ledger")

    fun changePassword(currentPassword: String, newPassword: String): String? {
        val res = request(
            "POST",
            "/api/me/password",
            JSONObject().put("current_password", currentPassword).put("new_password", newPassword),
            auth = true,
        )
        val newTok = res.optString("token").takeIf { it.isNotBlank() }
        if (newTok != null) sessionToken = newTok
        return newTok
    }

    fun uploadPhoto(photoDataUrl: String) {
        request("POST", "/api/me/photo", JSONObject().put("photo_base64", photoDataUrl), auth = true)
    }

    fun listDocuments(): JSONArray = request("GET", "/api/documents", auth = true).getJSONArray("documents")

    fun uploadDocument(
        filename: String,
        title: String,
        category: String,
        bytes: ByteArray,
        subCategory: String = "",
        issueDate: String = "",
        expiryDate: String = "",
        onProgress: ((Int) -> Unit)? = null,
    ): JSONObject {
        val b64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
        val res = request(
            "POST",
            "/api/documents/upload",
            JSONObject()
                .put("filename", filename)
                .put("title", title)
                .put("category", category)
                .put("sub_category", subCategory)
                .put("issue_date", issueDate)
                .put("expiry_date", expiryDate)
                .put("content_base64", b64),
            auth = true,
            timeoutMs = 60_000,
            onUploadProgress = onProgress,
        )
        return res.getJSONObject("document")
    }

    fun updateDocumentMeta(
        docUid: String,
        title: String,
        category: String,
        subCategory: String,
        issueDate: String,
        expiryDate: String,
    ): JSONObject {
        val res = request(
            "PUT",
            "/api/documents/$docUid",
            JSONObject()
                .put("title", title)
                .put("category", category)
                .put("sub_category", subCategory)
                .put("issue_date", issueDate)
                .put("expiry_date", expiryDate),
            auth = true,
        )
        return res.getJSONObject("document")
    }

    fun getWorkspaceItems(): JSONArray = request("GET", "/api/me/workspace-items", auth = true).getJSONArray("items")

    fun upsertWorkspaceItem(
        itemUid: String = "",
        kind: String,
        title: String,
        body: String = "",
        isDone: Boolean = false,
        dueDate: String = "",
    ): JSONArray {
        val payload = JSONObject()
            .put("item_uid", itemUid)
            .put("kind", kind)
            .put("title", title.trim())
            .put("body", body.trim())
            .put("is_done", isDone)
            .put("due_date", dueDate.trim())
        return request("POST", "/api/me/workspace-items", payload, auth = true).getJSONArray("items")
    }

    fun deleteWorkspaceItem(itemUid: String): JSONArray =
        request("DELETE", "/api/me/workspace-items/$itemUid", auth = true).getJSONArray("items")

    fun processStudioDocument(
        docUid: String,
        format: String,
        rotateDeg: Int,
        targetKb: Int?,
        cropPct: FloatArray?,
        quadPct: List<Pair<Float, Float>>? = null,
        saveMode: String = "new_version",
        newTitle: String = "",
        category: String = "",
        subCategory: String = "",
        brightness: Double,
        contrast: Double,
        saturation: Double,
        sharpness: Double,
        smooth: Double,
        grayscale: Boolean,
        ops: JSONArray? = null,
    ): JSONObject {
        val body = JSONObject()
            .put("format", format)
            .put("rotate_deg", rotateDeg)
            .put("save_mode", saveMode)
            .put("new_title", newTitle.trim())
            .put("category", category.trim())
            .put("sub_category", subCategory.trim())
            .put("brightness", brightness)
            .put("contrast", contrast)
            .put("saturation", saturation)
            .put("sharpness", sharpness)
            .put("smooth", smooth)
            .put("grayscale", grayscale)
        if (targetKb != null && targetKb > 0) body.put("target_kb", targetKb)
        if (ops != null && ops.length() > 0) {
            body.put("ops", ops)
        } else {
            if (cropPct != null && cropPct.size == 4) {
                body.put(
                    "crop_pct",
                    JSONArray().put(cropPct[0].toDouble()).put(cropPct[1].toDouble()).put(cropPct[2].toDouble()).put(cropPct[3].toDouble()),
                )
            }
            if (quadPct != null && quadPct.size == 4) {
                val qArr = JSONArray()
                quadPct.forEach { (qx, qy) -> qArr.put(JSONArray().put(qx.toDouble()).put(qy.toDouble())) }
                body.put("quad_pct", qArr)
            }
        }
        return request("POST", "/api/documents/$docUid/process", body, auth = true, timeoutMs = 60_000)
            .getJSONObject("document")
    }

    fun deleteDocument(docUid: String) {
        request("DELETE", "/api/documents/$docUid", auth = true)
    }

    fun downloadBytes(path: String, onProgress: ((Int) -> Unit)? = null): ByteArray {
        val conn = (URL("${cleanBase()}$path").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 45_000
            setRequestProperty("User-Agent", USER_AGENT)
            if (!sessionToken.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $sessionToken")
            }
            if (folderTokens.isNotEmpty()) {
                setRequestProperty("X-Folder-Tokens", folderTokens.joinToString(","))
            }
        }
        if (conn.responseCode !in 200..299) {
            throw HttpStatusException(conn.responseCode, "Download failed: HTTP ${conn.responseCode}")
        }
        if (onProgress == null) {
            return conn.inputStream.use { it.readBytes() }
        }
        val total = conn.contentLengthLong
        onProgress(0)
        return conn.inputStream.use { inp ->
            val out = java.io.ByteArrayOutputStream()
            val buf = ByteArray(8192)
            var got = 0L
            while (true) {
                val n = inp.read(buf)
                if (n <= 0) break
                out.write(buf, 0, n)
                got += n
                val pct = if (total > 0L) ((got * 100L) / total).toInt().coerceIn(0, 99) else minOf(95, (got / 4096L).toInt())
                onProgress(pct)
            }
            onProgress(100)
            out.toByteArray()
        }
    }

    fun downloadDocumentBytes(docUid: String, onProgress: ((Int) -> Unit)? = null): ByteArray =
        downloadBytes("/api/documents/$docUid/download", onProgress = onProgress)

    fun downloadPreviewImageBytes(docUid: String, page: Int = 1): ByteArray =
        downloadBytes("/api/documents/$docUid/preview-image?page=$page")

    // ── Admin APIs (ADMIN-1 Support + ADMIN-2 Owner) ─────────────────────────

    fun adminMe(): JSONObject = request("GET", "/api/admin/me", auth = true).getJSONObject("admin")

    fun adminBootstrap(): JSONObject = request("GET", "/api/admin/bootstrap", auth = true)

    fun adminListCustomers(): JSONObject = request("GET", "/api/admin/customers", auth = true)

    fun adminCreateCustomer(
        userId: String,
        fullName: String,
        phone: String,
        email: String,
        address: String,
        password: String,
        dob: String = "",
        bloodGroup: String = "",
        fatherName: String = "",
        motherName: String = "",
    ): JSONObject {
        return request(
            "POST",
            "/api/admin/customers",
            JSONObject()
                .put("user_id", userId.trim())
                .put("full_name", fullName.trim())
                .put("father_name", fatherName.trim())
                .put("mother_name", motherName.trim())
                .put("phone", phone.trim())
                .put("email", email.trim())
                .put("address", address.trim())
                .put("dob", dob.trim())
                .put("blood_group", bloodGroup.trim())
                .put("password", password),
            auth = true,
        ).getJSONObject("customer")
    }

    fun adminUpdateCustomer(
        customerId: Int,
        userId: String,
        fullName: String,
        phone: String,
        email: String,
        address: String,
        newPassword: String,
        dob: String? = null,
        bloodGroup: String? = null,
        fatherName: String? = null,
        motherName: String? = null,
    ): JSONObject {
        val body = JSONObject()
            .put("user_id", userId.trim())
            .put("full_name", fullName.trim())
            .put("phone", phone.trim())
            .put("email", email.trim())
            .put("address", address.trim())
        if (dob != null) body.put("dob", dob.trim())
        if (bloodGroup != null) body.put("blood_group", bloodGroup.trim())
        if (fatherName != null) body.put("father_name", fatherName.trim())
        if (motherName != null) body.put("mother_name", motherName.trim())
        if (newPassword.isNotBlank()) body.put("new_password", newPassword)
        return request("PUT", "/api/admin/customers/$customerId", body, auth = true).getJSONObject("customer")
    }

    fun adminImpersonateCustomer(customerId: Int): AuthResult {
        val res = request("POST", "/api/admin/impersonate", JSONObject().put("customer_id", customerId), auth = true)
        return AuthResult("customer", res.getString("token"), res.getJSONObject("customer"))
    }

    fun adminUploadForCustomer(
        customerId: Int,
        filename: String,
        title: String,
        category: String,
        bytes: ByteArray,
    ): JSONObject {
        val b64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
        return request(
            "POST",
            "/api/admin/customers/$customerId/upload",
            JSONObject()
                .put("filename", filename)
                .put("title", title)
                .put("category", category)
                .put("content_base64", b64),
            auth = true,
            timeoutMs = 60_000,
        ).getJSONObject("document")
    }

    fun adminSoftDeleteCustomer(customerId: Int) {
        request("POST", "/api/admin/customers/$customerId/delete", JSONObject(), auth = true)
    }

    fun adminListTrash(): JSONArray = request("GET", "/api/admin/customers/trash", auth = true).getJSONArray("customers")

    fun adminRestoreCustomer(customerId: Int) {
        request("POST", "/api/admin/customers/$customerId/restore", JSONObject(), auth = true)
    }

    fun adminAddCategory(name: String): List<String> {
        val res = request("POST", "/api/admin/categories", JSONObject().put("name", name.trim()), auth = true)
        val arr = res.optJSONArray("categories") ?: return emptyList()
        return (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
    }

    fun adminAddSubCategories(category: String, names: List<String>): Map<String, List<String>> {
        val arr = JSONArray()
        names.forEach { if (it.isNotBlank()) arr.put(it.trim()) }
        val res = request(
            "POST",
            "/api/admin/subcategories",
            JSONObject().put("category", category.trim()).put("names", arr),
            auth = true,
        )
        return parseSubCatMap(res.optJSONObject("sub_categories"))
    }

    fun adminDeleteSubCategory(category: String, name: String): Map<String, List<String>> {
        val res = request(
            "POST",
            "/api/admin/subcategories/delete",
            JSONObject().put("category", category.trim()).put("name", name.trim()),
            auth = true,
        )
        return parseSubCatMap(res.optJSONObject("sub_categories"))
    }

    fun adminManageAdmins(
        targetAdminId: String,
        newAdminId: String?,
        newPassword: String?,
        newPassword2: String?,
        newRecoveryCode: String? = null,
    ): JSONObject {
        val body = JSONObject().put("target_admin_id", targetAdminId)
        if (!newAdminId.isNullOrBlank()) body.put("new_admin_id", newAdminId.trim())
        if (!newPassword.isNullOrBlank()) body.put("new_password", newPassword)
        if (!newPassword2.isNullOrBlank()) body.put("new_password2", newPassword2)
        if (!newRecoveryCode.isNullOrBlank()) body.put("new_recovery_code", newRecoveryCode.trim())
        return request("POST", "/api/admin/manage-admins", body, auth = true).getJSONObject("admin")
    }

    fun adminBackupDb(): JSONObject = request("POST", "/api/admin/backup-db", JSONObject(), auth = true, timeoutMs = 60_000)

    fun adminListTasks(): JSONArray = request("GET", "/api/admin/tasks", auth = true).getJSONArray("tasks")

    fun adminAddTask(
        customerId: Int?,
        title: String,
        dueDate: String,
        amount: Double,
        discount: Double,
        gstPct: Double,
    ): JSONObject {
        val body = JSONObject()
            .put("title", title.trim())
            .put("due_date", dueDate.trim())
            .put("amount", amount)
            .put("discount", discount)
            .put("gst_pct", gstPct)
        if (customerId != null && customerId > 0) body.put("customer_id", customerId)
        return request("POST", "/api/admin/tasks", body, auth = true).getJSONObject("task")
    }

    fun adminCompleteTask(taskId: Int) {
        request("POST", "/api/admin/tasks/$taskId/complete", JSONObject(), auth = true)
    }

    fun adminListPayments(): JSONObject = request("GET", "/api/admin/payments", auth = true)

    fun adminAddPayment(customerId: Int?, amount: Double, paidDate: String, note: String): JSONObject {
        val body = JSONObject()
            .put("amount", amount)
            .put("paid_date", paidDate.trim())
            .put("note", note.trim())
        if (customerId != null && customerId > 0) body.put("customer_id", customerId)
        return request("POST", "/api/admin/payments", body, auth = true).getJSONObject("payment")
    }
}
