package com.customerdesk.pro

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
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
 * Customer Desk Pro — Unified Android App (v2.6.0).
 * Full access for ALL 3 roles:
 * - Customer Vault (Documents, Folders w/ Locks, 3D ID Card, Full Mobile Studio, Billing)
 * - ADMIN-1 Support (+New Customer, Upload Doc, Trash 30 Days, Password Unlock Vault, Tasks, Payments)
 * - ADMIN-2 Master Owner (2nd Master Password 2FA, Direct Open Vault, Edit/Reset PW, Manage Admins, Categories, 5 Themes)
 * Automatically requests runtime Storage/Media & Camera permissions cleanly.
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

    private val multiPermLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { results ->
            val anyGranted = results.values.any { it }
            if (anyGranted) {
                Toast.makeText(this, "Storage / Camera permissions ready!", Toast.LENGTH_SHORT).show()
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        cache = LocalVaultCache(this)
        api = PortalApiClient(cache.portalBaseUrl)
        hostContainer = FrameLayout(this)
        setContentView(hostContainer)
        UiKit.attachSafeInsets(hostContainer)
        UiKit.applySystemBars(this, UiKit.paletteByName(cache.themeName))

        requestMissingRuntimePermissions()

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

    private fun requiredPermissions(): Array<String> {
        val list = mutableListOf(Manifest.permission.CAMERA)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            list.add(Manifest.permission.READ_MEDIA_IMAGES)
        } else {
            list.add(Manifest.permission.READ_EXTERNAL_STORAGE)
            if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.P) {
                list.add(Manifest.permission.WRITE_EXTERNAL_STORAGE)
            }
        }
        return list.toTypedArray()
    }

    private fun hasAllPermissions(): Boolean = requiredPermissions().all {
        ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED
    }

    private fun requestMissingRuntimePermissions() {
        val missing = requiredPermissions().filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            multiPermLauncher.launch(missing.toTypedArray())
        }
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
    // AUTH SCREEN (Unified Login for Customer, ADMIN-1 & ADMIN-2 + Registration)
    // ══════════════════════════════════════════════════════════════════════════

    private fun showLoginScreen() {
        val p = UiKit.paletteByName(cache.themeName)
        UiKit.applySystemBars(this, p)
        val d = { v: Int -> UiKit.dp(this, v) }
        hostContainer.removeAllViews()
        hostContainer.background = UiKit.auroraBackground(p)
        val scroll = ScrollView(this).apply { background = UiKit.auroraBackground(p) }
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(d(22), d(24), d(22), d(32))
        }

        val logo = ImageView(this).apply {
            setImageResource(R.drawable.ic_launcher_cdp)
            layoutParams = LinearLayout.LayoutParams(d(76), d(76)).apply { bottomMargin = d(10) }
        }
        outer.addView(logo)
        outer.addView(UiKit.badge(this, "AES-256-GCM • v4.0", p.cyan, p).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        })
        outer.addView(TextView(this).apply {
            text = "Customer Desk Pro"
            textSize = 24f
            typeface = UiKit.fontBold(this@MainActivity)
            setTextColor(p.text)
        })
        outer.addView(TextView(this).apply {
            text = "Frosted Digital Vault & Identity Studio"
            textSize = 13f
            typeface = UiKit.fontRegular(this@MainActivity)
            setTextColor(p.muted)
            setPadding(0, d(3), 0, d(18))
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
            setPadding(d(18), d(20), d(18), d(20))
        }
        cCol.addView(TextView(this).apply {
            text = "Sign In"
            textSize = 18f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(12))
        })

        val (uTil, uEd) = UiKit.inputBox(this, p, "User ID (Customer, ADMIN-1 or ADMIN-2)")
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
            ).apply { bottomMargin = d(10) }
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
                    when (res.role) {
                        "admin_p2" -> promptAdminPassword2(res.token, errBanner)
                        "admin" -> {
                            cache.saveSession("admin", res.token, res.userJson)
                            showAdminWorkspace(res.userJson)
                        }
                        else -> {
                            cache.saveSession("customer", res.token, res.userJson)
                            cache.saveCustomerProfile(res.userJson.optString("user_id"), res.userJson)
                            showCustomerWorkspace(res.userJson)
                        }
                    }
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

        // Registration (hidden unless server enables public signup) + Forgot PW Row
        val subRow1 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        val regBtn = UiKit.pillBtn(this, "Create Account", p.indigo, Color.WHITE, compact = true).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            setOnClickListener { openRegisterDialog() }
        }
        subRow1.addView(regBtn)
        subRow1.addView(UiKit.pillBtn(this, "Forgot PW", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            setOnClickListener { openForgotDialog() }
        })
        subRow1.addView(UiKit.pillBtn(this, "Server URL", p.cardAlt, p.cyan, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { openServerUrlDialog() }
        })
        cCol.addView(subRow1)

        uiScope.launch {
            try {
                val cfg = withContext(Dispatchers.IO) { api.fetchAuthConfig() }
                if (cfg.optBoolean("public_register_enabled", false)) {
                    regBtn.visibility = View.VISIBLE
                }
            } catch (_: Exception) {}
        }

        val subRow2 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        subRow2.addView(UiKit.pillBtn(this, "Recover Admin PW", p.cardAlt, p.amber, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (!hasAllPermissions()) rightMargin = d(8)
            }
            setOnClickListener { openAdminRecoverDialog() }
        })
        if (!hasAllPermissions()) {
            subRow2.addView(UiKit.pillBtn(this, "Allow Files/Cam", p.emerald, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener { requestMissingRuntimePermissions() }
            })
        }
        cCol.addView(subRow2)

        card.addView(cCol)
        outer.addView(card)

        outer.addView(TextView(this).apply {
            text = "AES-256-GCM + AndroidKeyStore • Usernames assigned by ADMIN-2"
            textSize = 11.5f
            setTextColor(p.muted)
            gravity = Gravity.CENTER
            setPadding(0, d(16), 0, 0)
        })

        scroll.addView(outer)
        hostContainer.addView(scroll)
    }

    private fun openServerUrlDialog() {
        val p = UiKit.paletteByName(cache.themeName)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(this, p, "Portal URL (HTTPS or Local)", cache.portalBaseUrl)
        col.addView(uTil)
        MaterialAlertDialogBuilder(this)
            .setTitle("Portal Server URL")
            .setView(col)
            .setPositiveButton("Save") { _, _ ->
                val v = uEd.text?.toString()?.trim().orEmpty()
                if (v.startsWith("http://") || v.startsWith("https://")) {
                    cache.portalBaseUrl = v
                    api.baseUrl = cache.portalBaseUrl
                    Toast.makeText(this, "Server updated", Toast.LENGTH_SHORT).show()
                } else {
                    Toast.makeText(this, "URL must start with http:// or https://", Toast.LENGTH_SHORT).show()
                }
            }
            .setNeutralButton("Reset Default") { _, _ ->
                cache.portalBaseUrl = PortalApiClient.DEFAULT_PORTAL_URL
                api.baseUrl = cache.portalBaseUrl
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun promptAdminPassword2(preauthToken: String, errBanner: TextView) {
        val p = UiKit.paletteByName(cache.themeName)
        val d = { v: Int -> UiKit.dp(this, v) }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (p2Til, p2Ed) = UiKit.inputBox(this, p, "Enter 2nd Master Password (Password 2)", password = true)
        box.addView(p2Til)

        MaterialAlertDialogBuilder(this)
            .setTitle("ADMIN-2 — 2nd Master Password")
            .setView(box)
            .setCancelable(false)
            .setPositiveButton("Verify & Unlock") { _, _ ->
                val pw2 = p2Ed.text?.toString().orEmpty()
                uiScope.launch {
                    try {
                        val verified = withContext(Dispatchers.IO) { api.verifyAdminP2(preauthToken, pw2) }
                        cache.saveSession("admin", verified.token, verified.userJson)
                        showAdminWorkspace(verified.userJson)
                    } catch (ex: Exception) {
                        errBanner.text = ex.message ?: "Invalid 2nd Master Password"
                        errBanner.visibility = View.VISIBLE
                    }
                }
            }
            .setNegativeButton("Cancel") { _, _ ->
                errBanner.text = "2nd Master Password verification cancelled."
                errBanner.visibility = View.VISIBLE
            }
            .show()
    }

    private fun openRegisterDialog() {
        val p = UiKit.paletteByName(cache.themeName)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(this, p, "Choose User ID (e.g. CUST-2001)")
        val (nTil, nEd) = UiKit.inputBox(this, p, "Full Name")
        val (phTil, phEd) = UiKit.inputBox(this, p, "Phone Number")
        val (emTil, emEd) = UiKit.inputBox(this, p, "Email (optional)")
        val (adTil, adEd) = UiKit.inputBox(this, p, "Address (optional)")
        val (dbTil, dbEd) = UiKit.inputBox(this, p, "DOB YYYY-MM-DD (optional)")
        val (bgTil, bgEd) = UiKit.inputBox(this, p, "Blood Group (optional)")
        val (pwTil, pwEd) = UiKit.inputBox(this, p, "Password (min 6 chars)", password = true)
        listOf(uTil, nTil, phTil, emTil, adTil, dbTil, bgTil, pwTil).forEach { col.addView(it) }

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
                                emEd.text?.toString().orEmpty(),
                                adEd.text?.toString().orEmpty(),
                                dbEd.text?.toString().orEmpty(),
                                bgEd.text?.toString().orEmpty(),
                                pwEd.text?.toString().orEmpty(),
                            )
                        }
                        cache.saveSession("customer", res.token, res.userJson)
                        cache.saveCustomerProfile(res.userJson.optString("user_id"), res.userJson)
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
        val p = UiKit.paletteByName(cache.themeName)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(this, p, "User ID")
        val (phTil, phEd) = UiKit.inputBox(this, p, "Registered Phone Number")
        col.addView(uTil); col.addView(phTil)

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

    private fun openAdminRecoverDialog() {
        val p = UiKit.paletteByName(cache.themeName)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (aTil, aEd) = UiKit.inputBox(this, p, "Admin ID (ADMIN-1 or ADMIN-2)", "ADMIN-1")
        val (rTil, rEd) = UiKit.inputBox(this, p, "Recovery Code")
        val (pTil, pEd) = UiKit.inputBox(this, p, "New Admin Password (min 8 chars)", password = true)
        listOf(aTil, rTil, pTil).forEach { col.addView(it) }

        MaterialAlertDialogBuilder(this)
            .setTitle("Recover Admin Password")
            .setView(ScrollView(this).apply { addView(col) })
            .setPositiveButton("Reset Password") { _, _ ->
                uiScope.launch {
                    try {
                        val msg = withContext(Dispatchers.IO) {
                            api.recoverAdminPassword(
                                aEd.text?.toString().orEmpty(),
                                rEd.text?.toString().orEmpty(),
                                pEd.text?.toString().orEmpty(),
                            )
                        }
                        Toast.makeText(this@MainActivity, msg, Toast.LENGTH_LONG).show()
                    } catch (ex: Exception) {
                        Toast.makeText(this@MainActivity, "Recovery failed: ${ex.message}", Toast.LENGTH_LONG).show()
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
        UiKit.applySystemBars(this, UiKit.paletteByName(cache.themeName))
        cache.saveCustomerProfile(customer.optString("user_id"), customer)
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
                val themes = listOf("frost-obsidian", "crystal-mist", "aurora-velvet", "emerald-glass")
                val next = themes[(themes.indexOf(cache.themeName).coerceAtLeast(0) + 1) % themes.size]
                cache.themeName = next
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
        UiKit.applySystemBars(this, UiKit.paletteByName(cache.themeName))
        hostContainer.removeAllViews()
        val presenter = AdminSupportPresenter(
            context = this,
            scope = uiScope,
            api = api,
            cache = cache,
            admin = admin,
            requestFilePick = { cb -> pickFile(cb) },
            requestGalleryPick = { cb -> pickGallery(cb) },
            requestCameraCapture = { cb -> captureCamera(cb) },
            requestStorageAndCameraPerms = { requestMissingRuntimePermissions() },
            onOpenUnlockedCustomer = { custApi, custObj ->
                openUnlockedCustomerVaultPopup(custApi, custObj)
            },
            onSelectTheme = { themeKey ->
                cache.themeName = themeKey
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
        cache.saveCustomerProfile(custObj.optString("user_id"), custObj)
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
