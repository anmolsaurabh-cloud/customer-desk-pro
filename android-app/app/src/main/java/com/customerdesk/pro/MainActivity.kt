package com.customerdesk.pro

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.WindowCompat
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

/**
 * Customer Desk Pro — Stylish Native Android Entry Point.
 * Features:
 * - Custom Shield Vector Brand Icon & Polished Material 3 Dark/Daylight UI
 * - Single Unified Login (Auto-detects Customer Vault OR Support ADMIN-1; blocks ADMIN-2)
 * - Instant Local-First Offline Vault Cache + Session Persistence
 * - Customer Self-Service (3D Card, Folders + Locks, Camera/Gallery/File Upload, Viewer, Studio, Billing)
 * - ADMIN-1 Support Mode (+New Customer, Trash 30-Day Recovery, Password-Gated Unlock Vault, Tasks, Payments)
 */
class MainActivity : AppCompatActivity() {

    private lateinit var api: PortalApiClient
    private lateinit var cache: LocalVaultCache
    private val uiScope = CoroutineScope(Dispatchers.Main + SupervisorJob())
    private lateinit var hostContainer: FrameLayout

    private var pendingPickCallback: ((String, ByteArray) -> Unit)? = null
    private var pendingCameraUri: Uri? = null

    private val filePickerLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            handlePickedUri(uri)
        }

    private val galleryPickerLauncher =
        registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
            handlePickedUri(uri)
        }

    private val takePictureLauncher =
        registerForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
            if (ok) {
                pendingCameraUri?.let { handlePickedUri(it, overrideName = "camera_${System.currentTimeMillis()}.jpg") }
            }
        }

    private val cameraPermLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) launchCameraInternal()
            else Toast.makeText(this, "Camera permission denied", Toast.LENGTH_SHORT).show()
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        cache = LocalVaultCache(this)
        api = PortalApiClient()
        hostContainer = FrameLayout(this)
        setContentView(hostContainer)
        UiKit.attachSafeInsets(hostContainer)
        UiKit.applySystemBars(this, cache.isDarkMode)

        val saved = cache.loadSession()
        if (saved != null) {
            val (role, token, userObj) = saved
            api.sessionToken = token
            if (role == "admin") showAdminWorkspace(userObj)
            else showCustomerWorkspace(userObj)
        } else {
            showLoginScreen()
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        uiScope.cancel()
    }

    private fun handlePickedUri(uri: Uri?, overrideName: String? = null) {
        val cb = pendingPickCallback
        pendingPickCallback = null
        if (uri == null || cb == null) return
        val name = overrideName ?: queryFilename(uri)
        uiScope.launch {
            try {
                val bytes = withContext(Dispatchers.IO) {
                    contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        ?: throw IllegalStateException("Could not read selected file")
                }
                cb(name, bytes)
            } catch (ex: Exception) {
                Toast.makeText(this@MainActivity, "Read error: ${ex.message}", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun queryFilename(uri: Uri): String {
        contentResolver.query(uri, null, null, null, null)?.use { c ->
            val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (idx >= 0 && c.moveToFirst()) {
                val n = c.getString(idx)
                if (!n.isNullOrBlank()) return n
            }
        }
        return "document_${System.currentTimeMillis()}.pdf"
    }

    private fun pickFile(cb: (String, ByteArray) -> Unit) {
        pendingPickCallback = cb
        filePickerLauncher.launch(arrayOf("*/*"))
    }

    private fun pickGallery(cb: (String, ByteArray) -> Unit) {
        pendingPickCallback = cb
        galleryPickerLauncher.launch("image/*")
    }

    private fun captureCamera(cb: (String, ByteArray) -> Unit) {
        pendingPickCallback = cb
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
        if (granted) launchCameraInternal()
        else cameraPermLauncher.launch(Manifest.permission.CAMERA)
    }

    private fun launchCameraInternal() {
        val tmp = File(cacheDir, "cam_${System.currentTimeMillis()}.jpg")
        val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", tmp)
        pendingCameraUri = uri
        takePictureLauncher.launch(uri)
    }

    // ══════════════════════════════════════════════════════════════════════════
    // AUTH SCREEN (Unified Login + Create Account + Forgot Password)
    // ══════════════════════════════════════════════════════════════════════════

    private fun showLoginScreen() {
        UiKit.applySystemBars(this, cache.isDarkMode)
        val p = UiKit.palette(cache.isDarkMode)
        val d = { v: Int -> UiKit.dp(this, v) }
        hostContainer.removeAllViews()
        hostContainer.setBackgroundColor(p.bg)

        val scroll = ScrollView(this).apply { setBackgroundColor(p.bg) }
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(d(22), d(28), d(22), d(32))
        }

        // Stylish Brand Emblem
        val logo = ImageView(this).apply {
            setImageResource(R.drawable.ic_launcher_cdp)
            layoutParams = LinearLayout.LayoutParams(d(78), d(78)).apply { bottomMargin = d(10) }
        }
        outer.addView(logo)
        outer.addView(UiKit.badge(this, "ENCRYPTED PRIVATE VAULT • v2.5", p.cyan, p).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        })
        outer.addView(TextView(this).apply {
            text = "Customer Desk Pro"
            textSize = 25f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
        })
        outer.addView(TextView(this).apply {
            text = "Unified Customer Vault & Support Desk"
            textSize = 13f
            setTextColor(p.muted)
            setPadding(0, d(3), 0, d(20))
        })

        // Auth Card
        val card = UiKit.card(this, p, 20).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
        }
        val cCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(20), d(22), d(20), d(22))
        }
        cCol.addView(TextView(this).apply {
            text = "Sign In"
            textSize = 18f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(14))
        })

        val (uTil, uEd) = UiKit.inputBox(this, p, "User ID (Customer or ADMIN-1)")
        val (pTil, pEd) = UiKit.inputBox(this, p, "Password", password = true)
        cCol.addView(uTil)
        cCol.addView(pTil)

        val errBanner = TextView(this).apply {
            visibility = View.GONE
            setTextColor(p.rose)
            textSize = 13f
            background = UiKit.roundedBg(Color.argb(30, 251, 113, 133), p.rose, 10, 1, this@MainActivity)
            setPadding(d(12), d(10), d(12), d(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        cCol.addView(errBanner)

        val progress = ProgressBar(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                bottomMargin = d(8)
            }
        }
        cCol.addView(progress)

        val loginBtn = UiKit.pillBtn(this, "Sign In Securely", p.cyan).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
        }
        loginBtn.setOnClickListener {
            val uid = uEd.text?.toString()?.trim().orEmpty()
            val pw = pEd.text?.toString().orEmpty()
            if (uid.isEmpty() || pw.isEmpty()) {
                errBanner.text = "Enter User ID and Password."
                errBanner.visibility = View.VISIBLE
                return@setOnClickListener
            }
            errBanner.visibility = View.GONE
            loginBtn.isEnabled = false
            progress.visibility = View.VISIBLE

            uiScope.launch {
                try {
                    val res = withContext(Dispatchers.IO) { api.signInUnified(uid, pw) }
                    cache.saveSession(res.role, res.token, res.userJson)
                    if (res.role == "admin") showAdminWorkspace(res.userJson)
                    else showCustomerWorkspace(res.userJson)
                } catch (ex: Exception) {
                    errBanner.text = ex.message ?: "Sign in failed"
                    errBanner.visibility = View.VISIBLE
                } finally {
                    loginBtn.isEnabled = true
                    progress.visibility = View.GONE
                }
            }
        }
        cCol.addView(loginBtn)

        val subRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        subRow.addView(UiKit.pillBtn(this, "Create Account", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            setOnClickListener { openRegisterDialog() }
        })
        subRow.addView(UiKit.pillBtn(this, "Forgot Password?", p.cardAlt, p.muted, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { openForgotDialog() }
        })
        cCol.addView(subRow)

        card.addView(cCol)
        outer.addView(card)

        outer.addView(TextView(this).apply {
            text = "AES/CTR + HMAC Encrypted • Dual-Backup Cloud • ADMIN-2 disabled on mobile"
            textSize = 11.5f
            setTextColor(p.muted)
            gravity = Gravity.CENTER
            setPadding(0, d(18), 0, 0)
        })

        scroll.addView(outer)
        hostContainer.addView(scroll)
    }

    private fun openRegisterDialog() {
        val p = UiKit.palette(cache.isDarkMode)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(this, p, "Choose User ID (e.g. CUST-2001)")
        val (nTil, nEd) = UiKit.inputBox(this, p, "Full Name")
        val (phTil, phEd) = UiKit.inputBox(this, p, "Phone Number")
        val (pwTil, pwEd) = UiKit.inputBox(this, p, "Password (min 6 chars)", password = true)
        listOf(uTil, nTil, phTil, pwTil).forEach { col.addView(it) }

        MaterialAlertDialogBuilder(this)
            .setTitle("Create Customer Account")
            .setView(ScrollView(this).apply { addView(col) })
            .setPositiveButton("Create & Sign In") { _, _ ->
                uiScope.launch {
                    try {
                        val res = withContext(Dispatchers.IO) {
                            api.registerCustomer(
                                uEd.text?.toString().orEmpty(),
                                nEd.text?.toString().orEmpty(),
                                phEd.text?.toString().orEmpty(),
                                pwEd.text?.toString().orEmpty(),
                            )
                        }
                        cache.saveSession(res.role, res.token, res.userJson)
                        showCustomerWorkspace(res.userJson)
                    } catch (ex: Exception) {
                        Toast.makeText(this@MainActivity, "Registration failed: ${ex.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openForgotDialog() {
        val p = UiKit.palette(cache.isDarkMode)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(this, p, "User ID")
        val (phTil, phEd) = UiKit.inputBox(this, p, "Registered Phone Number")
        col.addView(uTil)
        col.addView(phTil)

        MaterialAlertDialogBuilder(this)
            .setTitle("Request Password Reset")
            .setView(col)
            .setPositiveButton("Send Request") { _, _ ->
                uiScope.launch {
                    try {
                        val msg = withContext(Dispatchers.IO) {
                            api.forgotPassword(uEd.text?.toString().orEmpty(), phEd.text?.toString().orEmpty())
                        }
                        Toast.makeText(this@MainActivity, msg, Toast.LENGTH_LONG).show()
                    } catch (ex: Exception) {
                        Toast.makeText(this@MainActivity, "Failed: ${ex.message}", Toast.LENGTH_SHORT).show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // WORKSPACE LAUNCHERS
    // ══════════════════════════════════════════════════════════════════════════

    private fun showCustomerWorkspace(customer: JSONObject) {
        UiKit.applySystemBars(this, cache.isDarkMode)
        hostContainer.removeAllViews()
        val presenter = CustomerVaultPresenter(
            context = this,
            scope = uiScope,
            api = api,
            cache = cache,
            customer = customer,
            requestFilePick = { cb -> pickFile(cb) },
            requestGalleryPick = { cb -> pickGallery(cb) },
            requestCameraCapture = { cb -> captureCamera(cb) },
            onToggleTheme = {
                cache.isDarkMode = !cache.isDarkMode
                showCustomerWorkspace(customer)
            },
            onLogoutOrClose = {
                uiScope.launch {
                    withContext(Dispatchers.IO) { api.logout(isAdmin = false) }
                    cache.clearSession()
                    showLoginScreen()
                }
            },
        )
        hostContainer.addView(presenter.buildRootView())
    }

    private fun showAdminWorkspace(admin: JSONObject) {
        UiKit.applySystemBars(this, cache.isDarkMode)
        hostContainer.removeAllViews()
        val presenter = AdminSupportPresenter(
            context = this,
            scope = uiScope,
            api = api,
            cache = cache,
            admin = admin,
            onOpenUnlockedCustomer = { custApi, custObj ->
                openUnlockedCustomerVaultPopup(custApi, custObj)
            },
            onToggleTheme = {
                cache.isDarkMode = !cache.isDarkMode
                showAdminWorkspace(admin)
            },
            onLogout = {
                uiScope.launch {
                    withContext(Dispatchers.IO) { api.logout(isAdmin = true) }
                    cache.clearSession()
                    showLoginScreen()
                }
            },
        )
        hostContainer.addView(presenter.buildRootView())
    }

    private fun openUnlockedCustomerVaultPopup(custApi: PortalApiClient, custObj: JSONObject) {
        val dlg = android.app.Dialog(this, R.style.Theme_CustomerDeskPro)
        val presenter = CustomerVaultPresenter(
            context = dlg.context,
            scope = uiScope,
            api = custApi,
            cache = cache,
            customer = custObj,
            requestFilePick = { cb -> pickFile(cb) },
            requestGalleryPick = { cb -> pickGallery(cb) },
            requestCameraCapture = { cb -> captureCamera(cb) },
            onToggleTheme = null,
            onLogoutOrClose = { dlg.dismiss() },
            closeLabel = "Close Vault",
        )
        dlg.setContentView(presenter.buildRootView())
        dlg.window?.let {
            WindowCompat.setDecorFitsSystemWindows(it, true)
            it.setLayout(
                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                android.view.ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }
        dlg.show()
    }
}
