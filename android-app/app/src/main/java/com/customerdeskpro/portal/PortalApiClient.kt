package com.customerdeskpro.portal

import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

/**
 * Customer Desk Pro — Secure Cloud Portal API Client for Android.
 * Connects directly to the same backend used by Web & Desktop (Linux/Windows).
 * Uses Bearer session tokens; never exposes Telegram storage details.
 */
class PortalApiClient(private val baseUrl: String = DEFAULT_PORTAL_URL) {

    companion object {
        const val DEFAULT_PORTAL_URL = "https://customer-desk-pro.onrender.com"
    }

    @Volatile
    var sessionToken: String? = null
        private set

    private fun cleanBase(): String = baseUrl.trimEnd('/')

    private fun request(
        method: String,
        path: String,
        body: JSONObject? = null,
        auth: Boolean = true,
    ): JSONObject {
        val conn = (URL("${cleanBase()}$path").openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15_000
            readTimeout = 30_000
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            setRequestProperty("Accept", "application/json")
            if (auth && !sessionToken.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $sessionToken")
            }
            if (body != null) {
                doOutput = true
                outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
        }
        val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
        val text = BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
        val json = JSONObject(text.ifBlank { """{"ok":false,"error":"Empty response"}""" })
        if (conn.responseCode !in 200..299 || !json.optBoolean("ok", false)) {
            throw IllegalStateException(json.optString("error", "HTTP ${conn.responseCode}"))
        }
        return json
    }

    fun login(userId: String, password: String): JSONObject {
        val res = request(
            "POST",
            "/api/auth/login",
            JSONObject()
                .put("user_id", userId.trim())
                .put("password", password),
            auth = false,
        )
        sessionToken = res.getString("token")
        return res.getJSONObject("customer")
    }

    fun logout() {
        try {
            request("POST", "/api/auth/logout", auth = true)
        } finally {
            sessionToken = null
        }
    }

    fun listDocuments(): JSONArray {
        val res = request("GET", "/api/documents", auth = true)
        return res.getJSONArray("documents")
    }

    fun uploadDocument(
        filename: String,
        title: String,
        category: String,
        bytes: ByteArray,
    ): JSONObject {
        val b64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
        val res = request(
            "POST",
            "/api/documents/upload",
            JSONObject()
                .put("filename", filename)
                .put("title", title)
                .put("category", category)
                .put("content_base64", b64),
            auth = true,
        )
        return res.getJSONObject("document")
    }

    fun downloadDocumentBytes(docUid: String): ByteArray {
        val conn = (URL("${cleanBase()}/api/documents/$docUid/download").openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 45_000
            if (!sessionToken.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $sessionToken")
            }
        }
        if (conn.responseCode !in 200..299) {
            throw IllegalStateException("Download failed: HTTP ${conn.responseCode}")
        }
        return conn.inputStream.use { it.readBytes() }
    }
}
