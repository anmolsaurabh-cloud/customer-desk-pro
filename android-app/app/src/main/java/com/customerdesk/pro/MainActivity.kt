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
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

/**
 * Customer Desk Pro — Unified Android App (v4.1.0).
 * Automatically adapts workspace capabilities based on authenticated credentials.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var api: PortalApiClient
    private lateinit var cache: LocalVaultCache
    private val uiScope = CoroutineScope(Dispatchers.Main + SupervisorJob())
    private lateinit var hostContainer: FrameLayout

    private var pendingPickCallback: ((String, ByteArray) -> Unit)? = null
    private var pendingMultiPickCallback: ((List<Pair<String, ByteArray>>) -> Unit)? = null
    private var pendingCameraUri: Uri? = null

    private val filePickerLauncher =
        registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
            handlePickedUris(uris)
        }

    private val galleryPickerLauncher =
        registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
            handlePickedUris(uris)
        }

    private val takePictureLauncher =
        registerForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
            if (ok) {
                pendingCameraUri?.let {
                    handlePickedUris(listOf(it), overrideName = "camera_${System.currentTimeMillis()}.jpg")
                }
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

    private fun handlePickedUris(uris: List<Uri>?, overrideName: String? = null) {
        val cbSingle = pendingPickCallback
        val cbMulti = pendingMultiPickCallback
        pendingPickCallback = null
        pendingMultiPickCallback = null
        val picked = uris.orEmpty()
        if (picked.isEmpty() || (cbSingle == null && cbMulti == null)) return
        uiScope.launch {
            try {
                val loaded = withContext(Dispatchers.IO) {
                    val out = mutableListOf<Pair<String, ByteArray>>()
                    for ((idx, uri) in picked.withIndex()) {
                        val name = if (idx == 0 && overrideName != null) overrideName else queryFilename(uri)
                        val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                            ?: throw IllegalStateException("Could not read selected file")
                        out.add(name to bytes)
                    }
                    out
                }
                if (loaded.isEmpty()) return@launch
                if (cbMulti != null) {
                    cbMulti(loaded)
                } else if (cbSingle != null) {
                    cbSingle(loaded.first().first, loaded.first().second)
                }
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
        pendingMultiPickCallback = null
        pendingPickCallback = cb
        filePickerLauncher.launch(arrayOf("*/*"))
    }

    private fun pickFilesMulti(cb: (List<Pair<String, ByteArray>>) -> Unit) {
        pendingPickCallback = null
        pendingMultiPickCallback = cb
        filePickerLauncher.launch(arrayOf("*/*"))
    }

    private fun pickGallery(cb: (String, ByteArray) -> Unit) {
        pendingMultiPickCallback = null
        pendingPickCallback = cb
        galleryPickerLauncher.launch("image/*")
    }

    private fun pickGalleryMulti(cb: (List<Pair<String, ByteArray>>) -> Unit) {
        pendingPickCallback = null
        pendingMultiPickCallback = cb
        galleryPickerLauncher.launch("image/*")
    }

    private fun captureCamera(cb: (String, ByteArray) -> Unit) {
        pendingMultiPickCallback = null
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
    // AUTH SCREEN (Unified Sign In / Sign Up & Recovery)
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
            setPadding(d(22), d(16), d(22), d(32))
        }

        // Minimal top-right Theme & Menu controls (no clutter)
        val topUtilRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.END
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        topUtilRow.addView(UiKit.iconSquareBtn(this, R.drawable.ic_action_theme, p.cardAlt, p.amber, 38).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(8)
            setOnClickListener {
                UiKit.showThemePickerDialog(this@MainActivity, p, cache.themeName) { key ->
                    cache.themeName = key
                    showLoginScreen()
                }
            }
        })
        topUtilRow.addView(UiKit.iconSquareBtn(this, R.drawable.ic_more_vert, p.cardAlt, p.text, 38).apply {
            setOnClickListener { anchor ->
                val menuItems = mutableListOf(
                    UiKit.FrostedMenuItem(1, "About App", R.drawable.ic_shield_lock, p.cyan),
                    UiKit.FrostedMenuItem(2, "Check Updates", R.drawable.ic_download, p.emerald),
                    UiKit.FrostedMenuItem(3, "Connection Settings", R.drawable.ic_nav_settings, p.indigo),
                )
                if (!hasAllPermissions()) {
                    menuItems.add(UiKit.FrostedMenuItem(4, "Grant Permissions", R.drawable.ic_check, p.amber))
                }
                UiKit.showFrostedMenu(anchor, p, menuItems) { id ->
                    when (id) {
                        1 -> UiKit.showAboutDialog(this@MainActivity, p, InAppUpdater.CURRENT_APP_VERSION)
                        2 -> InAppUpdater.checkAndPrompt(this@MainActivity, uiScope, api, p) {
                            Toast.makeText(this@MainActivity, it, Toast.LENGTH_SHORT).show()
                        }
                        3 -> openServerUrlDialog()
                        4 -> requestMissingRuntimePermissions()
                    }
                }
            }
        })
        outer.addView(topUtilRow)

        val logo = ImageView(this).apply {
            setImageResource(R.drawable.ic_launcher_cdp)
            layoutParams = LinearLayout.LayoutParams(d(76), d(76)).apply { bottomMargin = d(10) }
        }
        outer.addView(logo)
        outer.addView(UiKit.badge(this, "v${InAppUpdater.CURRENT_APP_VERSION}", p.cyan, p).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        })
        outer.addView(TextView(this).apply {
            text = "Customer Desk Pro"
            textSize = 23f
            typeface = UiKit.fontBold(this@MainActivity)
            setTextColor(p.text)
            setPadding(0, 0, 0, d(18))
        })

        // Auth Frosted Card (Side-by-side Sign In | Sign Up)
        val card = UiKit.card(this, p, 22).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
        }
        val cCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(18), d(18), d(20))
        }

        var isSignUpMode = false
        val tabRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(14) }
        }
        lateinit var tabSignInBtn: TextView
        lateinit var tabSignUpBtn: TextView
        val signInForm = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val signUpForm = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }

        fun syncAuthMode() {
            signInForm.visibility = if (!isSignUpMode) View.VISIBLE else View.GONE
            signUpForm.visibility = if (isSignUpMode) View.VISIBLE else View.GONE
            UiKit.stylePillBtn(tabSignInBtn, if (!isSignUpMode) p.cyan else p.cardAlt, if (!isSignUpMode) Color.WHITE else p.muted, compact = true)
            UiKit.stylePillBtn(tabSignUpBtn, if (isSignUpMode) p.indigo else p.cardAlt, if (isSignUpMode) Color.WHITE else p.muted, compact = true)
        }

        tabSignInBtn = UiKit.pillBtn(this, "Sign In", p.cyan, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            setOnClickListener {
                isSignUpMode = false
                syncAuthMode()
            }
        }
        tabSignUpBtn = UiKit.pillBtn(this, "Sign Up", p.cardAlt, p.muted, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                isSignUpMode = true
                syncAuthMode()
            }
        }
        tabRow.addView(tabSignInBtn)
        tabRow.addView(tabSignUpBtn)
        cCol.addView(tabRow)
        syncAuthMode()

        // ── Sign In Tab Content ──
        val (uTil, uEd) = UiKit.inputBox(this, p, "User ID")
        val (pTil, pEd) = UiKit.inputBox(this, p, "Password", password = true)
        signInForm.addView(uTil)
        signInForm.addView(pTil)

        val errBanner = TextView(this).apply {
            visibility = View.GONE
            setTextColor(p.rose)
            textSize = 13f
            typeface = UiKit.fontRegular(this@MainActivity)
            background = UiKit.roundedBg(Color.argb(30, 251, 113, 133), p.rose, 10, 1, this@MainActivity)
            setPadding(d(12), d(10), d(12), d(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }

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
                errBanner.text = "Please enter your User ID and Password."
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
        signInForm.addView(loginBtn)

        val forgotLink = TextView(this).apply {
            text = "Forgot Password?"
            textSize = 13f
            typeface = UiKit.fontSemiBold(this@MainActivity)
            setTextColor(p.cyan)
            gravity = Gravity.CENTER
            setPadding(d(8), d(6), d(8), d(4))
            setOnClickListener { openForgotDialog() }
        }
        signInForm.addView(forgotLink)
        cCol.addView(signInForm)

        // ── Sign Up Tab Content ──
        val (suUidTil, suUidEd) = UiKit.inputBox(this, p, "User ID")
        val (suNameTil, suNameEd) = UiKit.inputBox(this, p, "Full Name")
        val (suPhTil, suPhEd) = UiKit.inputBox(this, p, "Mobile Number")
        val (suEmTil, suEmEd) = UiKit.inputBox(this, p, "Email (optional)")
        val (suPwTil, suPwEd) = UiKit.inputBox(this, p, "Password (min 8 chars, upper, lower & digit)", password = true)
        listOf(suUidTil, suNameTil, suPhTil, suEmTil, suPwTil).forEach { signUpForm.addView(it) }

        val signUpBtn = UiKit.pillBtn(this, "Sign Up Securely", p.indigo).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(4) }
        }
        signUpBtn.setOnClickListener {
            val uid = suUidEd.text?.toString()?.trim().orEmpty()
            val fname = suNameEd.text?.toString()?.trim().orEmpty()
            val pw = suPwEd.text?.toString().orEmpty()
            if (uid.isEmpty() || fname.isEmpty() || pw.length < 8) {
                errBanner.text = "Enter User ID, Full Name, and a password of at least 8 characters."
                errBanner.visibility = View.VISIBLE
                return@setOnClickListener
            }
            errBanner.visibility = View.GONE
            signUpBtn.isEnabled = false
            progress.visibility = View.VISIBLE
            uiScope.launch {
                try {
                    val res = withContext(Dispatchers.IO) {
                        api.registerCustomer(
                            uid,
                            fname,
                            suPhEd.text?.toString().orEmpty(),
                            suEmEd.text?.toString().orEmpty(),
                            "",
                            "",
                            "",
                            pw,
                        )
                    }
                    cache.saveSession("customer", res.token, res.userJson)
                    cache.saveCustomerProfile(res.userJson.optString("user_id"), res.userJson)
                    showCustomerWorkspace(res.userJson)
                } catch (ex: Exception) {
                    errBanner.text = ex.message ?: "Sign up failed"
                    errBanner.visibility = View.VISIBLE
                } finally {
                    signUpBtn.isEnabled = true
                    progress.visibility = View.GONE
                }
            }
        }
        signUpForm.addView(signUpBtn)
        cCol.addView(signUpForm)

        cCol.addView(errBanner)
        cCol.addView(progress)
        card.addView(cCol)
        outer.addView(card)

        scroll.addView(outer)
        hostContainer.addView(scroll)
    }

    private fun openServerUrlDialog() {
        val p = UiKit.paletteByName(cache.themeName)
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val (uTil, uEd) = UiKit.inputBox(this, p, "Server URL (HTTPS or Local)", cache.portalBaseUrl)
        col.addView(uTil)
        UiKit.frostedDialog(
            ctx = this,
            p = p,
            title = "Connection Settings",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Reset", p.cardAlt) {
                    cache.portalBaseUrl = PortalApiClient.DEFAULT_PORTAL_URL
                    api.baseUrl = cache.portalBaseUrl
                    Toast.makeText(this, "Default server restored", Toast.LENGTH_SHORT).show()
                },
                UiKit.FrostedAction("Save", p.cyan) {
                    val v = uEd.text?.toString()?.trim().orEmpty()
                    if (v.startsWith("http://") || v.startsWith("https://")) {
                        cache.portalBaseUrl = v
                        api.baseUrl = cache.portalBaseUrl
                        Toast.makeText(this, "Server updated", Toast.LENGTH_SHORT).show()
                    } else {
                        Toast.makeText(this, "URL must start with http:// or https://", Toast.LENGTH_SHORT).show()
                    }
                },
            ),
        )
    }

    private fun promptAdminPassword2(preauthToken: String, errBanner: TextView) {
        val p = UiKit.paletteByName(cache.themeName)
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val (p2Til, p2Ed) = UiKit.inputBox(this, p, "Security Verification Key", password = true)
        box.addView(p2Til)

        UiKit.frostedDialog(
            ctx = this,
            p = p,
            title = "Secondary Verification",
            body = box,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {
                    errBanner.text = "Verification cancelled."
                    errBanner.visibility = View.VISIBLE
                },
                UiKit.FrostedAction("Unlock", p.indigo) {
                    val pw2 = p2Ed.text?.toString().orEmpty()
                    uiScope.launch {
                        try {
                            val verified = withContext(Dispatchers.IO) { api.verifyAdminP2(preauthToken, pw2) }
                            cache.saveSession("admin", verified.token, verified.userJson)
                            showAdminWorkspace(verified.userJson)
                        } catch (ex: Exception) {
                            errBanner.text = ex.message ?: "Verification failed"
                            errBanner.visibility = View.VISIBLE
                        }
                    }
                },
            ),
            cancelable = false,
        )
    }

    private fun openForgotDialog() {
        val p = UiKit.paletteByName(cache.themeName)
        val d = { v: Int -> UiKit.dp(this, v) }
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(TextView(this).apply {
            text = "Enter your User ID and registered Mobile Number or Backup Recovery Key to restore access."
            textSize = 12.5f
            typeface = UiKit.fontRegular(this@MainActivity)
            setTextColor(p.muted)
            setPadding(0, 0, 0, d(10))
        })
        val (uTil, uEd) = UiKit.inputBox(this, p, "Account ID")
        val (phTil, phEd) = UiKit.inputBox(this, p, "Registered Phone or Recovery Key")
        val (npTil, npEd) = UiKit.inputBox(this, p, "New Password (optional with Recovery Key)", password = true)
        col.addView(uTil)
        col.addView(phTil)
        col.addView(npTil)

        UiKit.frostedDialog(
            ctx = this,
            p = p,
            title = "Account Recovery",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Continue", p.cyan) {
                    uiScope.launch {
                        try {
                            val (_, msg) = withContext(Dispatchers.IO) {
                                api.unifiedRecover(
                                    uEd.text?.toString().orEmpty(),
                                    phEd.text?.toString().orEmpty(),
                                    npEd.text?.toString().orEmpty(),
                                )
                            }
                            Toast.makeText(this@MainActivity, msg, Toast.LENGTH_LONG).show()
                        } catch (ex: Exception) {
                            Toast.makeText(this@MainActivity, "Recovery failed: ${ex.message}", Toast.LENGTH_LONG).show()
                        }
                    }
                },
            ),
        )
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
            requestMultiFilePick = { cb -> pickFilesMulti(cb) },
            requestMultiGalleryPick = { cb -> pickGalleryMulti(cb) },
            onToggleTheme = {
                val pNow = UiKit.paletteByName(cache.themeName)
                UiKit.showThemePickerDialog(this, pNow, cache.themeName) { key ->
                    cache.themeName = key
                    showCustomerWorkspace(customer)
                }
            },
            onLogoutOrClose = {
                uiScope.launch {
                    withContext(Dispatchers.IO) {
                        api.relockFolders(api.folderTokens)
                        api.folderTokens = emptyList()
                        api.logout(isAdmin = false)
                    }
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
            requestMultiFilePick = { cb -> pickFilesMulti(cb) },
            requestMultiGalleryPick = { cb -> pickGalleryMulti(cb) },
            onToggleTheme = null,
            onLogoutOrClose = { dlg.dismiss() },
            closeLabel = "Close Vault",
        )
        dlg.setOnDismissListener {
            val toks = custApi.folderTokens
            if (toks.isNotEmpty()) {
                custApi.folderTokens = emptyList()
                uiScope.launch(Dispatchers.IO) { custApi.relockFolders(toks) }
            }
        }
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
