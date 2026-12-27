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
 * Customer Desk Pro — Unified Cloud Portal API Client for Android (v2.6.0).
 * Supports ALL 3 roles identically to Web & Desktop:
 * 1) Customer Vault
 * 2) Support Staff (ADMIN-1)
 * 3) Full Master Owner (ADMIN-2 w/ real 2nd Master Password step verification)
 */
class PortalApiClient(
    private val baseUrl: String = DEFAULT_PORTAL_URL,
    initialToken: String? = null,
) {

    companion object {
        const val DEFAULT_PORTAL_URL = "https://customer-desk-pro.onrender.com"
        private const val USER_AGENT = "CustomerDeskPro-Android/2.7"
    }

    data class AuthResult(
        val role: String, // "customer", "admin", or "admin_p2"
        val token: String,
        val userJson: JSONObject,
    )

    @Volatile
    var sessionToken: String? = initialToken

    private fun cleanBase(): String = baseUrl.trimEnd('/')

    private fun request(
        method: String,
        path: String,
        body: JSONObject? = null,
        auth: Boolean = true,
        timeoutMs: Int = 35_000,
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
            if (body != null) {
                doOutput = true
                outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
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

    fun signInUnified(userId: String, password: String): AuthResult {
        val uid = userId.trim()
        // 1) Try Admin login (ADMIN-1 or ADMIN-2 step 1)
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

        // 2) Customer authentication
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

    fun checkLatestApkRelease(
        currentVersion: String = "2.7.0",
        repo: String = "anmolsaurabh-cloud/customer-desk-pro",
    ): Pair<String, String>? {
        val conn = (URL("https://api.github.com/repos/$repo/releases/latest").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 8_000
            readTimeout = 10_000
            setRequestProperty("Accept", "application/vnd.github+json")
            setRequestProperty("User-Agent", USER_AGENT)
        }
        if (conn.responseCode !in 200..299) return null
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
                return tag to a.optString("browser_download_url")
            }
        }
        return null
    }

    fun getCategories(): List<String> {
        val res = request("GET", "/api/categories", auth = false)
        val arr = res.optJSONArray("categories") ?: return listOf("ID Proof", "Education", "Finance", "General")
        return (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
    }

    fun getLedger(): JSONObject = request("GET", "/api/me/ledger", auth = true).getJSONObject("ledger")

    fun changePassword(currentPassword: String, newPassword: String) {
        request(
            "POST",
            "/api/me/password",
            JSONObject().put("current_password", currentPassword).put("new_password", newPassword),
            auth = true,
        )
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

    fun processStudioDocument(
        docUid: String,
        format: String,
        rotateDeg: Int,
        targetKb: Int?,
        cropPct: FloatArray?,
        brightness: Double,
        contrast: Double,
        saturation: Double,
        sharpness: Double,
        smooth: Double,
        grayscale: Boolean,
    ): JSONObject {
        val body = JSONObject()
            .put("format", format)
            .put("rotate_deg", rotateDeg)
            .put("brightness", brightness)
            .put("contrast", contrast)
            .put("saturation", saturation)
            .put("sharpness", sharpness)
            .put("smooth", smooth)
            .put("grayscale", grayscale)
        if (targetKb != null && targetKb > 0) body.put("target_kb", targetKb)
        if (cropPct != null && cropPct.size == 4) {
            body.put(
                "crop_pct",
                JSONArray().put(cropPct[0].toDouble()).put(cropPct[1].toDouble()).put(cropPct[2].toDouble()).put(cropPct[3].toDouble()),
            )
        }
        return request("POST", "/api/documents/$docUid/process", body, auth = true, timeoutMs = 60_000)
            .getJSONObject("document")
    }

    fun deleteDocument(docUid: String) {
        request("DELETE", "/api/documents/$docUid", auth = true)
    }

    fun downloadBytes(path: String): ByteArray {
        val conn = (URL("${cleanBase()}$path").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 45_000
            setRequestProperty("User-Agent", USER_AGENT)
            if (!sessionToken.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $sessionToken")
            }
        }
        if (conn.responseCode !in 200..299) {
            throw HttpStatusException(conn.responseCode, "Download failed: HTTP ${conn.responseCode}")
        }
        return conn.inputStream.use { it.readBytes() }
    }

    fun downloadDocumentBytes(docUid: String): ByteArray = downloadBytes("/api/documents/$docUid/download")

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
    ): JSONObject {
        return request(
            "POST",
            "/api/admin/customers",
            JSONObject()
                .put("user_id", userId.trim())
                .put("full_name", fullName.trim())
                .put("phone", phone.trim())
                .put("email", email.trim())
                .put("address", address.trim())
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
    ): JSONObject {
        val body = JSONObject()
            .put("user_id", userId.trim())
            .put("full_name", fullName.trim())
            .put("phone", phone.trim())
            .put("email", email.trim())
            .put("address", address.trim())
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

    fun adminManageAdmins(
        targetAdminId: String,
        newAdminId: String?,
        newPassword: String?,
        newPassword2: String?,
    ): JSONObject {
        val body = JSONObject().put("target_admin_id", targetAdminId)
        if (!newAdminId.isNullOrBlank()) body.put("new_admin_id", newAdminId.trim())
        if (!newPassword.isNullOrBlank()) body.put("new_password", newPassword)
        if (!newPassword2.isNullOrBlank()) body.put("new_password2", newPassword2)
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
