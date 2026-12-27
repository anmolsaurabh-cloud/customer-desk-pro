package com.customerdeskpro.portal

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import java.util.concurrent.Executors

/**
 * Customer Desk Pro — Native Android App (Customer + ADMIN-1 Support).
 * Zero webview. Uses hidden live Render HTTPS URL + LocalVaultCache (instant offline-first).
 */
class MainActivity : Activity() {

    private val api = PortalApiClient()
    private lateinit var cache: LocalVaultCache
    private val io = Executors.newSingleThreadExecutor()
    private lateinit var rootContainer: LinearLayout

    companion object {
        private const val REQ_PICK_FILE = 401
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        cache = LocalVaultCache(this)

        rootContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#070b14"))
            setPadding(42, 64, 42, 42)
        }
        setContentView(ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#070b14"))
            addView(rootContainer)
        })
        showLoginScreen()
    }

    private fun showLoginScreen() {
        rootContainer.removeAllViews()
        rootContainer.gravity = Gravity.CENTER_HORIZONTAL

        val title = TextView(this).apply {
            text = "Customer Desk Pro"
            textSize = 26f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor("#38bdf8"))
            setPadding(0, 64, 0, 12)
        }
        val sub = TextView(this).apply {
            text = "Secure Private Vault • Local-First Sync"
            textSize = 13f
            setTextColor(Color.parseColor("#94a3b8"))
            setPadding(0, 0, 0, 48)
        }
        val uidInput = styledInput("Enter User ID")
        val pwInput = styledInput("Enter Password", isPassword = true)
        val loginBtn = styledButton("Sign In Securely", "#0284c7")

        loginBtn.setOnClickListener {
            val uid = uidInput.text.toString().trim()
            val pw = pwInput.text.toString()
            if (uid.isEmpty() || pw.isEmpty()) {
                toast("Enter User ID and Password")
                return@setOnClickListener
            }
            loginBtn.isEnabled = false
            loginBtn.text = "Signing in..."
            io.execute {
                try {
                    val cust = api.login(uid, pw)
                    runOnUiThread {
                        showCustomerVault(cust.optString("full_name", uid), cust.optString("user_id", uid))
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        loginBtn.isEnabled = true
                        loginBtn.text = "Sign In Securely"
                        toast("Login failed: ${e.message}")
                    }
                }
            }
        }

        rootContainer.addView(title)
        rootContainer.addView(sub)
        rootContainer.addView(uidInput)
        rootContainer.addView(pwInput)
        rootContainer.addView(loginBtn)
    }

    private fun showCustomerVault(fullName: String, userId: String) {
        rootContainer.removeAllViews()
        rootContainer.gravity = Gravity.START

        val hdr = TextView(this).apply {
            text = "$fullName  [$userId]"
            textSize = 20f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.WHITE)
            setPadding(0, 12, 0, 8)
        }
        val uploadBtn = styledButton("+ Upload Document", "#059669")
        uploadBtn.setOnClickListener {
            val intent = Intent(Intent.ACTION_GET_CONTENT).apply { type = "*/*" }
            startActivityForResult(intent, REQ_PICK_FILE)
        }
        val logoutBtn = styledButton("Sign Out", "#9f1239")
        logoutBtn.setOnClickListener {
            io.execute { api.logout() }
            showLoginScreen()
        }

        val docsContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, 24, 0, 24)
        }

        rootContainer.addView(hdr)
        rootContainer.addView(uploadBtn)
        rootContainer.addView(docsContainer)
        rootContainer.addView(logoutBtn)

        refreshDocs(docsContainer)
    }

    private fun refreshDocs(box: LinearLayout) {
        box.removeAllViews()
        io.execute {
            try {
                val arr: JSONArray = api.listDocuments()
                runOnUiThread {
                    if (arr.length() == 0) {
                        box.addView(TextView(this).apply {
                            text = "No documents yet. Tap + Upload Document."
                            setTextColor(Color.parseColor("#94a3b8"))
                        })
                        return@runOnUiThread
                    }
                    for (i in 0 until arr.length()) {
                        val d = arr.getJSONObject(i)
                        val uid = d.getString("doc_uid")
                        val title = d.optString("title", uid)
                        val cat = d.optString("category", "General")
                        val kb = (d.optInt("size_bytes", 0) / 1024).coerceAtLeast(1)
                        val card = TextView(this).apply {
                            text = "$title\n$cat • ${kb} KB (Tap to Open Offline-First)"
                            textSize = 14f
                            setTextColor(Color.WHITE)
                            setBackgroundColor(Color.parseColor("#111c33"))
                            setPadding(28, 24, 28, 24)
                            setOnClickListener {
                                io.execute {
                                    try {
                                        val bytes = cache.getOrFetch(uid, api)
                                        runOnUiThread { toast("Ready offline: $title (${bytes.size / 1024} KB)") }
                                    } catch (ex: Exception) {
                                        runOnUiThread { toast("Open failed: ${ex.message}") }
                                    }
                                }
                            }
                        }
                        box.addView(card)
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { toast("Load failed: ${e.message}") }
            }
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_PICK_FILE && resultCode == RESULT_OK) {
            val uri = data?.data ?: return
            io.execute {
                try {
                    val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return@execute
                    api.uploadDocument("upload_${System.currentTimeMillis()}.pdf", "Mobile Upload", "General", bytes)
                    runOnUiThread { toast("Uploaded & encrypted to your vault!") }
                } catch (e: Exception) {
                    runOnUiThread { toast("Upload failed: ${e.message}") }
                }
            }
        }
    }

    private fun styledInput(hint: String, isPassword: Boolean = false) = EditText(this).apply {
        this.hint = hint
        setHintTextColor(Color.parseColor("#64748b"))
        setTextColor(Color.WHITE)
        setBackgroundColor(Color.parseColor("#111c33"))
        setPadding(28, 24, 28, 24)
        if (isPassword) inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
    }

    private fun styledButton(label: String, colorHex: String) = Button(this).apply {
        text = label
        setTextColor(Color.WHITE)
        setBackgroundColor(Color.parseColor(colorHex))
        setPadding(24, 20, 24, 20)
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
}
