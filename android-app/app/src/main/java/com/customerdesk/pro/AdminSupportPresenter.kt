package com.customerdesk.pro

import android.app.DatePickerDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.AdapterView
import android.widget.CheckBox
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale

/**
 * Full Unified Admin Console (ADMIN-1 Support & ADMIN-2 Master Owner) for Android v2.6.0.
 * - Fixed 60dp header + 4-tab bottom navigation (Customers, Tasks, Payments, Owner/Settings)
 * - ADMIN-1: +New Customer, Password-Gated Unlock Vault, Admin Upload Doc, Trash 30-Day Recovery, Tasks, Payments, Backup DB
 * - ADMIN-2: All of ADMIN-1 PLUS Direct Open Vault, Edit / Reset PW, Manage Admins (ADMIN-1/ADMIN-2), Categories, 5 Themes
 */
class AdminSupportPresenter(
    private val context: Context,
    private val scope: CoroutineScope,
    private val api: PortalApiClient,
    private val cache: LocalVaultCache,
    private var admin: JSONObject,
    private val requestFilePick: (onPicked: (String, ByteArray) -> Unit) -> Unit,
    private val requestGalleryPick: (onPicked: (String, ByteArray) -> Unit) -> Unit,
    private val requestCameraCapture: (onPicked: (String, ByteArray) -> Unit) -> Unit,
    private val requestStorageAndCameraPerms: () -> Unit,
    private val onOpenUnlockedCustomer: (PortalApiClient, JSONObject) -> Unit,
    private val onSelectTheme: (String) -> Unit,
    private val onLogout: () -> Unit,
) {

    private var palette = UiKit.paletteByName(cache.themeName)
    private var currentTab = 0 // 0=Customers, 1=Tasks, 2=Payments, 3=Tools/Settings
    private val isOwner: Boolean
        get() = admin.optBoolean("is_owner", false) ||
            admin.optString("role") == "backup_admin" ||
            admin.optString("admin_id").equals("ADMIN-2", ignoreCase = true)

    private var customers: List<JSONObject> = emptyList()
    private var categories: List<String> = listOf("ID Proof", "Education", "Finance", "General")
    private var subCategories: Map<String, List<String>> = emptyMap()
    private var securityWarnings: List<String> = emptyList()
    private var tasks: List<JSONObject> = emptyList()
    private var payments: List<JSONObject> = emptyList()
    private var totalCollection = 0.0
    private var searchQuery = ""

    private lateinit var rootLayout: LinearLayout
    private lateinit var bodyContainer: FrameLayout
    private lateinit var bottomNav: BottomNavigationView

    fun buildRootView(): View {
        palette = UiKit.paletteByName(cache.themeName)
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }

        rootLayout = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.bg)
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        // Fixed 60dp Header Bar
        val topBar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(14), d(8), d(14), d(8))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(60))
        }
        val logoIv = ImageView(context).apply {
            setImageResource(R.drawable.ic_launcher_cdp)
            layoutParams = LinearLayout.LayoutParams(d(36), d(36)).apply { rightMargin = d(10) }
        }
        val titleCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                rightMargin = d(8)
            }
            addView(TextView(context).apply {
                text = admin.optString("display_name", if (isOwner) "Master Owner" else "Support Desk")
                textSize = 15.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            addView(TextView(context).apply {
                val roleLbl = if (isOwner) "Master Owner" else "Support Staff"
                text = "${admin.optString("admin_id", "ADMIN")} • $roleLbl • v3.0"
                textSize = 11.5f
                setTextColor(if (isOwner) p.emerald else p.cyan)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
        }
        topBar.addView(logoIv)
        topBar.addView(titleCol)
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_theme, p.cardAlt, p.amber).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener {
                onSelectTheme(if (cache.isDarkMode) "daylight" else "midnight")
            }
        })
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_refresh, p.cardAlt, p.cyan).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener { refreshAll(true) }
        })
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_logout, Color.argb(40, 251, 113, 133), p.rose).apply {
            setOnClickListener { onLogout() }
        })
        rootLayout.addView(topBar)

        // Slim Full-Width Role Indicator Strip
        val roleStrip = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            val accent = if (isOwner) p.emerald else p.cyan
            setBackgroundColor(Color.argb(24, Color.red(accent), Color.green(accent), Color.blue(accent)))
            setPadding(d(14), d(5), d(14), d(5))
            addView(TextView(context).apply {
                text = if (isOwner) {
                    "ADMIN-2 OWNER  •  Vault, Username/PW, Categories, Sub-Categories & Admin Security"
                } else {
                    "ADMIN-1 SUPPORT  •  New Customer, Password-Gated Unlock, Tasks & Payments"
                }
                textSize = 10.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(accent)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
        }
        rootLayout.addView(roleStrip)
        rootLayout.addView(UiKit.hairlineDivider(context, p))

        bodyContainer = FrameLayout(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        rootLayout.addView(bodyContainer)
        rootLayout.addView(UiKit.hairlineDivider(context, p))

        bottomNav = UiKit.styledBottomNav(context, p).apply {
            menu.add(0, 0, 0, "Customers").setIcon(R.drawable.ic_nav_customers)
            menu.add(0, 1, 1, "Tasks").setIcon(R.drawable.ic_nav_tasks)
            menu.add(0, 2, 2, "Payments").setIcon(R.drawable.ic_nav_payments)
            menu.add(0, 3, 3, if (isOwner) "Owner" else "Settings").setIcon(R.drawable.ic_nav_settings)
            setOnItemSelectedListener { item ->
                currentTab = item.itemId
                renderTab()
                true
            }
        }
        rootLayout.addView(bottomNav)

        loadCachedFirst()
        renderTab()
        refreshAll(false)
        return rootLayout
    }

    private fun adminCacheKey(): String =
        "admin_bootstrap_${admin.optString("admin_id", "ADMIN").uppercase()}"

    private fun applyBootstrapJson(res: JSONObject) {
        val cArr = res.optJSONArray("customers") ?: JSONArray()
        customers = (0 until cArr.length()).map { cArr.getJSONObject(it) }
        val catArr = res.optJSONArray("categories")
        if (catArr != null) {
            categories = (0 until catArr.length()).mapNotNull { catArr.optString(it).takeIf { s -> s.isNotBlank() } }
        }
        val tArr = res.optJSONArray("tasks") ?: JSONArray()
        tasks = (0 until tArr.length()).map { tArr.getJSONObject(it) }
        val pArr = res.optJSONArray("payments") ?: JSONArray()
        payments = (0 until pArr.length()).map { pArr.getJSONObject(it) }
        totalCollection = res.optDouble("total_amount", 0.0)
        val subObj = res.optJSONObject("sub_categories")
        if (subObj != null) {
            val map = linkedMapOf<String, List<String>>()
            val keys = subObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                val arr = subObj.optJSONArray(k) ?: JSONArray()
                map[k] = (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
            }
            subCategories = map
        }
        val warnArr = res.optJSONArray("security_warnings")
        securityWarnings = if (warnArr != null) {
            (0 until warnArr.length()).mapNotNull { warnArr.optString(it).takeIf { s -> s.isNotBlank() } }
        } else emptyList()
    }

    private fun loadCachedFirst() {
        cache.loadJsonObject(adminCacheKey())?.let { applyBootstrapJson(it) }
    }

    fun refreshAll(showToast: Boolean = false, force: Boolean = showToast) {
        val syncKey = adminCacheKey()
        if (!force && cache.loadJsonObject(syncKey) != null && !cache.shouldAutoSync(syncKey)) {
            return
        }
        scope.launch {
            try {
                val res = withContext(Dispatchers.IO) {
                    api.adminBootstrap()
                }
                val digest = cache.payloadDigest(res.toString())
                applyBootstrapJson(res)
                cache.saveJsonObject(syncKey, res)
                val changed = cache.markSyncedIfChanged(syncKey, digest)
                if (changed || force) renderTab()
                if (showToast) toast("Synced live data (${customers.size} customers)")
            } catch (ex: Exception) {
                if (showToast) toast("Sync error: ${ex.message}")
            }
        }
    }

    private fun renderTab() {
        if (!::bodyContainer.isInitialized) return
        bodyContainer.removeAllViews()
        when (currentTab) {
            0 -> bodyContainer.addView(buildCustomersTab())
            1 -> bodyContainer.addView(buildTasksTab())
            2 -> bodyContainer.addView(buildPaymentsTab())
            else -> bodyContainer.addView(buildSettingsTab())
        }
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 1: CUSTOMERS (KPIs, Search, +New, Trash, Open/Unlock, Edit, Upload)
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildCustomersTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        if (isOwner && securityWarnings.isNotEmpty()) {
            val warnCard = UiKit.card(context, p, 14).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
            }
            val wCol = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(d(14), d(10), d(14), d(10))
                setBackgroundColor(Color.argb(28, 251, 191, 36))
            }
            wCol.addView(TextView(context).apply {
                text = "Security Hardening Notice"
                textSize = 13f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.amber)
            })
            wCol.addView(TextView(context).apply {
                text = securityWarnings.joinToString("\n• ", prefix = "• ")
                textSize = 11.5f
                setTextColor(p.text)
                setPadding(0, d(3), 0, 0)
            })
            warnCard.addView(wCol)
            col.addView(warnCard)
        }

        val pendingCount = tasks.count { it.optString("status") != "completed" }
        val kpiRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        kpiRow.addView(UiKit.kpiTile(context, p, "Customers", "${customers.size}", p.cyan))
        kpiRow.addView(UiKit.kpiTile(context, p, "Pending Tasks", "$pendingCount", p.amber))
        kpiRow.addView(UiKit.kpiTile(context, p, "Collected", "₹%.0f".format(totalCollection), p.emerald))
        col.addView(kpiRow)

        val topBtns = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        topBtns.addView(UiKit.pillBtn(context, "+ New Customer", p.emerald, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            setOnClickListener { openNewCustomerDialog() }
        })
        topBtns.addView(UiKit.pillBtn(context, "Trash (30 Days)", p.cardAlt, p.amber, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { openTrashDialog() }
        })
        col.addView(topBtns)

        val (sTil, sEd) = UiKit.inputBox(context, p, "Search Customer ID, Name, Phone...", searchQuery)
        val listHolder = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        sEd.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                searchQuery = s?.toString() ?: ""
                renderCustomerCards(listHolder)
            }
            override fun afterTextChanged(s: Editable?) {}
        })
        col.addView(sTil)
        col.addView(listHolder)
        renderCustomerCards(listHolder)

        scroll.addView(col)
        return scroll
    }

    private fun renderCustomerCards(holder: LinearLayout) {
        holder.removeAllViews()
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val q = searchQuery.trim().lowercase()
        val filtered = customers.filter { c ->
            q.isEmpty() ||
                c.optString("full_name").lowercase().contains(q) ||
                c.optString("user_id").lowercase().contains(q) ||
                c.optString("phone").lowercase().contains(q)
        }
        if (filtered.isEmpty()) {
            holder.addView(UiKit.card(context, p, 14).apply {
                addView(TextView(context).apply {
                    text = if (customers.isEmpty()) "Loading customers from Cloud or none added yet.\nTap '+ New Customer' to add one." else "No customers match '$q'."
                    setTextColor(p.muted)
                    gravity = Gravity.CENTER
                    setPadding(d(16), d(20), d(16), d(20))
                })
            })
            return
        }

        for (c in filtered) {
            val card = UiKit.card(context, p, 14).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
            }
            val inner = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(d(14), d(12), d(14), d(12))
            }
            val headerRow = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val cachedProf = cache.loadCustomerProfile(c.optString("user_id"))?.first
            val avatarPhoto = c.optString("photo_base64").ifBlank { cachedProf?.optString("photo_base64").orEmpty() }
            val avatar = UiKit.avatarView(context, c.optString("full_name"), avatarPhoto, p.cyan, 44).apply {
                (layoutParams as LinearLayout.LayoutParams).rightMargin = d(12)
            }
            val infoCol = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                addView(TextView(context).apply {
                    text = c.optString("full_name")
                    textSize = 15.5f
                    typeface = Typeface.DEFAULT_BOLD
                    setTextColor(p.text)
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                addView(TextView(context).apply {
                    val ph = c.optString("phone", "No phone").ifBlank { "No phone" }
                    text = "${c.optString("user_id")}  •  $ph  •  ${c.optInt("doc_count", 0)} docs"
                    textSize = 12f
                    setTextColor(p.muted)
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                    setPadding(0, d(2), 0, 0)
                })
            }
            headerRow.addView(avatar)
            headerRow.addView(infoCol)
            inner.addView(headerRow)

            // Action Rows
            val row1 = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(0, d(10), 0, 0)
            }
            if (isOwner) {
                row1.addView(UiKit.pillBtn(context, "Open Vault", p.cyan, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
                    setOnClickListener { openVaultDirect(c) }
                })
                row1.addView(UiKit.pillBtn(context, "Edit / PW", p.indigo, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    setOnClickListener { openEditCustomerDialog(c) }
                })
            } else {
                row1.addView(UiKit.pillBtn(context, "Unlock Vault", p.cyan, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    setOnClickListener { promptUnlockCustomer(c) }
                })
            }
            inner.addView(row1)

            val row2 = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(0, d(6), 0, 0)
            }
            row2.addView(UiKit.pillBtn(context, "+ Upload Doc", p.emerald, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
                setOnClickListener { openAdminUploadMenu(c) }
            })
            row2.addView(UiKit.pillBtn(context, "Trash", p.rose, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener { confirmTrashCustomer(c) }
            })
            inner.addView(row2)

            card.addView(inner)
            holder.addView(card)
        }
    }

    private fun openVaultDirect(cust: JSONObject) {
        toast("Opening ${cust.optString("full_name")} vault...")
        scope.launch {
            try {
                val res = withContext(Dispatchers.IO) { api.adminImpersonateCustomer(cust.getInt("id")) }
                val custClient = api.cloneWithToken(res.token)
                onOpenUnlockedCustomer(custClient, res.userJson)
            } catch (ex: Exception) {
                toast("Open failed: ${ex.message}")
            }
        }
    }

    private fun promptUnlockCustomer(cust: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Customer Password for ${cust.optString("user_id")}", password = true)
        box.addView(pwTil)
        MaterialAlertDialogBuilder(context)
            .setTitle("Verify & Open Vault")
            .setView(box)
            .setPositiveButton("Unlock") { _, _ ->
                val pw = pwEd.text?.toString().orEmpty()
                scope.launch {
                    try {
                        val res = withContext(Dispatchers.IO) {
                            api.loginCustomerOnly(cust.getString("user_id"), pw)
                        }
                        val custClient = api.cloneWithToken(res.token)
                        onOpenUnlockedCustomer(custClient, res.userJson)
                    } catch (ex: Exception) {
                        toast("Unlock failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openAdminUploadMenu(cust: JSONObject) {
        val opts = arrayOf("Choose Document File (PDF / Image)", "Scan with Camera", "Pick from Gallery")
        MaterialAlertDialogBuilder(context)
            .setTitle("Upload to ${cust.optString("user_id")}")
            .setItems(opts) { _, which ->
                val onPicked: (String, ByteArray) -> Unit = { fname, bytes ->
                    openAdminUploadConfirm(cust, fname, bytes)
                }
                when (which) {
                    0 -> requestFilePick(onPicked)
                    1 -> requestCameraCapture(onPicked)
                    else -> requestGalleryPick(onPicked)
                }
            }
            .show()
    }

    private fun openAdminUploadConfirm(cust: JSONObject, filename: String, bytes: ByteArray) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val defTitle = filename.substringBeforeLast(".").ifBlank { "Document" }
        val (tTil, tEd) = UiKit.inputBox(context, p, "Document Title", defTitle)
        col.addView(tTil)
        val cats = categories.ifEmpty { listOf("ID Proof", "Education", "Finance", "General") }
        val cSpin = Spinner(context).apply { adapter = UiKit.spinnerAdapter(context, p, cats) }
        col.addView(cSpin)

        MaterialAlertDialogBuilder(context)
            .setTitle("Upload (${(bytes.size / 1024).coerceAtLeast(1)} KB) -> ${cust.optString("user_id")}")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Upload Now") { _, _ ->
                val cat = cats.getOrElse(cSpin.selectedItemPosition) { "General" }
                toast("Encrypting & uploading...")
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.adminUploadForCustomer(
                                cust.getInt("id"),
                                filename,
                                tEd.text?.toString()?.trim().orEmpty().ifBlank { defTitle },
                                cat,
                                bytes,
                            )
                        }
                        toast("Uploaded to ${cust.optString("user_id")} vault!")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Upload failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun confirmTrashCustomer(c: JSONObject) {
        MaterialAlertDialogBuilder(context)
            .setTitle("Move to Trash?")
            .setMessage("Move '${c.optString("full_name")}' to 30-day Trash?")
            .setPositiveButton("Move to Trash") { _, _ ->
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) { api.adminSoftDeleteCustomer(c.getInt("id")) }
                        toast("Moved to Trash")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Error: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openNewCustomerDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(context, p, "Customer User ID (e.g. CUST-1005)")
        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name")
        val (phTil, phEd) = UiKit.inputBox(context, p, "Phone")
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email")
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address")
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Password (min 8 chars, mixed types)", password = true)
        listOf(uTil, nTil, phTil, emTil, adTil, pwTil).forEach { col.addView(it) }

        MaterialAlertDialogBuilder(context)
            .setTitle("Create New Customer")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Create") { _, _ ->
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.adminCreateCustomer(
                                uEd.text?.toString().orEmpty(),
                                nEd.text?.toString().orEmpty(),
                                phEd.text?.toString().orEmpty(),
                                emEd.text?.toString().orEmpty(),
                                adEd.text?.toString().orEmpty(),
                                pwEd.text?.toString().orEmpty(),
                            )
                        }
                        toast("Customer created!")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Create failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openEditCustomerDialog(cust: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(context, p, "User ID (ADMIN-2 Assigned)", cust.optString("user_id"))
        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name", cust.optString("full_name"))
        val (phTil, phEd) = UiKit.inputBox(context, p, "Phone", cust.optString("phone"))
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email", cust.optString("email"))
        val (dobTil, dobEd) = UiKit.inputBox(context, p, "Date of Birth (YYYY-MM-DD)", cust.optString("dob"))
        val (bgTil, bgEd) = UiKit.inputBox(context, p, "Blood Group", cust.optString("blood_group"))
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address", cust.optString("address"))
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "New Password (optional, min 8 chars)", password = true)
        listOf(uTil, nTil, phTil, emTil, dobTil, bgTil, adTil, pwTil).forEach { col.addView(it) }

        MaterialAlertDialogBuilder(context)
            .setTitle("Edit / Assign Username / Reset PW")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Save Changes") { _, _ ->
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.adminUpdateCustomer(
                                cust.getInt("id"),
                                uEd.text?.toString().orEmpty(),
                                nEd.text?.toString().orEmpty(),
                                phEd.text?.toString().orEmpty(),
                                emEd.text?.toString().orEmpty(),
                                adEd.text?.toString().orEmpty(),
                                pwEd.text?.toString().orEmpty(),
                                dobEd.text?.toString()?.trim(),
                                bgEd.text?.toString()?.trim(),
                            )
                        }
                        toast("Customer updated!")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Update failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openTrashDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        scope.launch {
            try {
                val deleted = withContext(Dispatchers.IO) { api.adminListTrash() }
                val col = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    setBackgroundColor(p.card)
                    setPadding(d(16), d(10), d(16), d(10))
                }
                if (deleted.length() == 0) {
                    col.addView(TextView(context).apply { text = "Trash is empty."; setTextColor(p.muted) })
                } else {
                    for (i in 0 until deleted.length()) {
                        val c = deleted.getJSONObject(i)
                        val row = LinearLayout(context).apply {
                            orientation = LinearLayout.HORIZONTAL
                            gravity = Gravity.CENTER_VERTICAL
                            setPadding(0, d(6), 0, d(6))
                        }
                        row.addView(TextView(context).apply {
                            text = "${c.optString("full_name")} [${c.optString("user_id")}]\nDeleted: ${c.optString("deleted_at").take(10)}"
                            setTextColor(p.text)
                            textSize = 13f
                            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                        })
                        row.addView(UiKit.pillBtn(context, "Restore", p.emerald, Color.WHITE, compact = true).apply {
                            setOnClickListener {
                                scope.launch {
                                    try {
                                        withContext(Dispatchers.IO) { api.adminRestoreCustomer(c.getInt("id")) }
                                        toast("Restored ${c.optString("full_name")}")
                                        isEnabled = false
                                        refreshAll(showToast = false, force = true)
                                    } catch (ex: Exception) {
                                        toast("Restore failed: ${ex.message}")
                                    }
                                }
                            }
                        })
                        col.addView(row)
                    }
                }
                MaterialAlertDialogBuilder(context)
                    .setTitle("Trash — 30-Day Recovery")
                    .setView(ScrollView(context).apply { addView(col) })
                    .setPositiveButton("Close", null)
                    .show()
            } catch (ex: Exception) {
                toast("Error: ${ex.message}")
            }
        }
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 2: TASKS & CALENDAR
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildTasksTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }
        col.addView(UiKit.pillBtn(context, "+ Add Customer Task (GST / Discount / Due Date)", p.indigo).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
            setOnClickListener { openAddTaskDialog() }
        })

        for (t in tasks) {
            val done = t.optString("status") == "completed"
            val card = UiKit.card(context, p, 14).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
            }
            val inner = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(d(14), d(12), d(14), d(12))
            }
            val custTag = t.optString("customer_user_id").let { if (it.isNotBlank()) " [$it]" else "" }
            val info = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    rightMargin = d(8)
                }
                addView(TextView(context).apply {
                    text = "${t.optString("title")}$custTag"
                    setTextColor(p.text)
                    typeface = Typeface.DEFAULT_BOLD
                    textSize = 14.5f
                })
                addView(TextView(context).apply {
                    val amt = t.optDouble("total_payable", t.optDouble("amount", 0.0))
                    text = "Due: ${t.optString("due_date", "—").ifBlank { "—" }}  •  Payable ₹%.2f".format(amt)
                    setTextColor(p.muted)
                    textSize = 12f
                })
            }
            inner.addView(info)
            if (done) {
                inner.addView(UiKit.badge(context, "DONE", p.emerald, p))
            } else {
                inner.addView(UiKit.pillBtn(context, "Done", p.emerald, Color.WHITE, compact = true).apply {
                    setOnClickListener {
                        scope.launch {
                            try {
                                withContext(Dispatchers.IO) { api.adminCompleteTask(t.getInt("id")) }
                                toast("Task completed")
                                refreshAll(showToast = false, force = true)
                            } catch (ex: Exception) {
                                toast("Error: ${ex.message}")
                            }
                        }
                    }
                })
            }
            card.addView(inner)
            col.addView(card)
        }
        scroll.addView(col)
        return scroll
    }

    private fun openAddTaskDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val labels = listOf("— General / Unassigned —") + customers.map { "${it.optString("full_name")} [${it.optString("user_id")}]" }
        val cSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, labels)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        col.addView(cSpin)
        val (tTil, tEd) = UiKit.inputBox(context, p, "Task Title")
        val (dTil, dEd) = UiKit.inputBox(context, p, "Due Date (YYYY-MM-DD)")
        dEd.setOnClickListener { showDatePicker(dEd) }
        val (aTil, aEd) = UiKit.inputBox(context, p, "Base Fee ₹", numeric = true)
        val (dsTil, dsEd) = UiKit.inputBox(context, p, "Discount ₹", "0", numeric = true)
        val (gTil, gEd) = UiKit.inputBox(context, p, "GST %", "0", numeric = true)
        listOf(tTil, dTil, aTil, dsTil, gTil).forEach { col.addView(it) }

        MaterialAlertDialogBuilder(context)
            .setTitle("Create Task")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Save Task") { _, _ ->
                val cid = if (cSpin.selectedItemPosition > 0) customers[cSpin.selectedItemPosition - 1].optInt("id") else null
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.adminAddTask(
                                customerId = cid,
                                title = tEd.text?.toString().orEmpty(),
                                dueDate = dEd.text?.toString().orEmpty(),
                                amount = aEd.text?.toString()?.toDoubleOrNull() ?: 0.0,
                                discount = dsEd.text?.toString()?.toDoubleOrNull() ?: 0.0,
                                gstPct = gEd.text?.toString()?.toDoubleOrNull() ?: 0.0,
                            )
                        }
                        toast("Task saved")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Task failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 3: PAYMENTS & COLLECTION
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildPaymentsTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }
        val kpiRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        kpiRow.addView(UiKit.kpiTile(context, p, "Total Collection", "₹%.2f".format(totalCollection), p.emerald))
        col.addView(kpiRow)

        col.addView(UiKit.pillBtn(context, "+ Record Payment (Customer & Task)", p.emerald).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
            setOnClickListener { openAddPaymentDialog() }
        })

        for (py in payments) {
            val card = UiKit.card(context, p, 14).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            val custTag = py.optString("customer_user_id").let { if (it.isNotBlank()) " [$it]" else "" }
            val dt = py.optString("paid_date").ifBlank { py.optString("created_at").take(10) }
            card.addView(TextView(context).apply {
                text = "₹%.2f%s  •  %s\n%s".format(py.optDouble("amount", 0.0), custTag, py.optString("note", "Payment").ifBlank { "Payment" }, dt)
                setTextColor(p.text)
                textSize = 13.5f
                setPadding(d(14), d(12), d(14), d(12))
            })
            col.addView(card)
        }
        scroll.addView(col)
        return scroll
    }

    private fun openAddPaymentDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val cLabels = listOf("— Select Customer —") + customers.map { "${it.optString("full_name")} [${it.optString("user_id")}]" }
        val cSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, cLabels)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val tSpin = Spinner(context).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        var filteredTasks: List<JSONObject> = emptyList()
        fun syncTaskSpin() {
            val cid = if (cSpin.selectedItemPosition > 0) customers[cSpin.selectedItemPosition - 1].optInt("id") else 0
            filteredTasks = tasks.filter { cid == 0 || it.optInt("customer_id", 0) == cid }
            val tLabels = listOf("General / Account Payment") + filteredTasks.map {
                "${it.optString("title")} (₹${it.optDouble("total_payable", it.optDouble("amount", 0.0))})"
            }
            tSpin.adapter = UiKit.spinnerAdapter(context, p, tLabels)
        }
        cSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncTaskSpin()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncTaskSpin()

        col.addView(cSpin)
        col.addView(tSpin)
        val (aTil, aEd) = UiKit.inputBox(context, p, "Amount ₹", numeric = true)
        val (dTil, dEd) = UiKit.inputBox(context, p, "Paid Date (YYYY-MM-DD)")
        dEd.setOnClickListener { showDatePicker(dEd) }
        val (nTil, nEd) = UiKit.inputBox(context, p, "Payment Note")
        col.addView(aTil); col.addView(dTil); col.addView(nTil)

        MaterialAlertDialogBuilder(context)
            .setTitle("Record Payment")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Save Payment") { _, _ ->
                val cid = if (cSpin.selectedItemPosition > 0) customers[cSpin.selectedItemPosition - 1].optInt("id") else null
                val tPrefix = if (tSpin.selectedItemPosition > 0) "[${filteredTasks[tSpin.selectedItemPosition - 1].optString("title")}] " else ""
                val note = "$tPrefix${nEd.text?.toString()?.trim().orEmpty()}".trim()
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.adminAddPayment(
                                customerId = cid,
                                amount = aEd.text?.toString()?.toDoubleOrNull() ?: 0.0,
                                paidDate = dEd.text?.toString().orEmpty(),
                                note = note,
                            )
                        }
                        toast("Payment saved")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Payment failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 4: OWNER & SETTINGS (5 Themes, Manage Admins, Categories, Backups)
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildSettingsTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        // Theme Picker Card (5 Themes)
        val themeCard = UiKit.card(context, p, 16).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
        }
        val tCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        tCol.addView(TextView(context).apply {
            text = "Appearance & Themes"
            textSize = 15.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(8))
        })
        val themeRow1 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(6) }
        }
        listOf("midnight" to "Midnight", "ocean" to "Ocean", "emerald" to "Emerald").forEachIndexed { idx, (key, title) ->
            val active = cache.themeName == key
            themeRow1.addView(UiKit.pillBtn(context, title, if (active) p.cyan else p.cardAlt, if (active) Color.WHITE else p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx < 2) rightMargin = d(6)
                }
                setOnClickListener { onSelectTheme(key) }
            })
        }
        val themeRow2 = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        listOf("royal" to "Royal", "daylight" to "Daylight").forEachIndexed { idx, (key, title) ->
            val active = cache.themeName == key
            themeRow2.addView(UiKit.pillBtn(context, title, if (active) p.indigo else p.cardAlt, if (active) Color.WHITE else p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx == 0) rightMargin = d(6)
                }
                setOnClickListener { onSelectTheme(key) }
            })
        }
        tCol.addView(themeRow1)
        tCol.addView(themeRow2)
        themeCard.addView(tCol)
        col.addView(themeCard)

        // Owner Controls (ADMIN-2 Only)
        if (isOwner) {
            val ownerCard = UiKit.card(context, p, 16).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(12) }
            }
            val oCol = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(d(16), d(14), d(16), d(14))
            }
            oCol.addView(TextView(context).apply {
                text = "Master Owner Controls (ADMIN-2)"
                textSize = 15.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.emerald)
                setPadding(0, 0, 0, d(10))
            })
            oCol.addView(UiKit.pillBtn(context, "Manage Admins (ADMIN-1 / ADMIN-2)", p.indigo).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
                setOnClickListener { openManageAdminsDialog() }
            })
            oCol.addView(TextView(context).apply {
                val subCount = subCategories.values.sumOf { it.size }
                text = "Categories: ${categories.joinToString(", ")}\nSub-Categories configured: $subCount"
                textSize = 12.5f
                setTextColor(p.muted)
                setPadding(0, 0, 0, d(8))
            })
            oCol.addView(UiKit.pillBtn(context, "+ Add New Category", p.cyan).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
                setOnClickListener { openAddCategoryDialog() }
            })
            oCol.addView(UiKit.pillBtn(context, "Manage Sub-Categories (Unlimited)", p.emerald).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                )
                setOnClickListener { openManageSubCategoriesDialog() }
            })
            ownerCard.addView(oCol)
            col.addView(ownerCard)
        }

        // System, Permissions & Cloud Backup Card
        val sysCard = UiKit.card(context, p, 16)
        val sCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        val stats = cache.getBackupStats()
        val mbText = "%.2f MB".format(stats.totalBytes / (1024.0 * 1024.0))
        sCol.addView(TextView(context).apply {
            text = "Permissions, Sync & Local Backup"
            textSize = 15.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(4))
        })
        sCol.addView(TextView(context).apply {
            text = "Offline Vault: ${stats.profileCount} profiles • ${stats.docCount} docs • ${stats.previewCount} previews ($mbText)"
            textSize = 12f
            setTextColor(p.emerald)
            setPadding(0, 0, 0, d(10))
        })
        sCol.addView(UiKit.pillBtn(context, "Export Full Local Backup (.zip)", p.cyan).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener {
                scope.launch {
                    try {
                        val msg = withContext(Dispatchers.IO) { cache.exportFullBackupZip(context) }
                        toast(msg)
                    } catch (ex: Exception) {
                        toast("Local backup failed: ${ex.message}")
                    }
                }
            }
        })
        sCol.addView(UiKit.pillBtn(context, "Backup Database to Dual Telegram", p.emerald).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener {
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) { api.adminBackupDb() }
                        toast("Cloud DB backup uploaded to Dual Telegram!")
                    } catch (ex: Exception) {
                        toast("Backup failed: ${ex.message}")
                    }
                }
            }
        })
        sCol.addView(UiKit.pillBtn(context, "Grant Files & Camera Permissions", p.cardAlt, p.text).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener { requestStorageAndCameraPerms() }
        })
        sCol.addView(UiKit.pillBtn(context, "Check App Update (GitHub v3.0.0)", p.indigo).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener {
                scope.launch {
                    try {
                        val found = withContext(Dispatchers.IO) { api.checkLatestApkRelease("3.0.0") }
                        if (found == null) {
                            toast("You are already on the latest Android release (v3.0.0)")
                        } else {
                            val (tag, dlUrl) = found
                            toast("Downloading $tag APK...")
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(dlUrl)))
                        }
                    } catch (ex: Exception) {
                        toast("Update check failed: ${ex.message}")
                    }
                }
            }
        })
        sCol.addView(UiKit.pillBtn(context, "Clear Local Offline Cache", p.rose).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
            setOnClickListener {
                cache.clearBinaryCache()
                toast("Offline document cache cleared")
            }
        })
        sysCard.addView(sCol)
        col.addView(sysCard)

        scroll.addView(col)
        return scroll
    }

    private fun openAddCategoryDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (cTil, cEd) = UiKit.inputBox(context, p, "Category Name (e.g. PAN Card)")
        box.addView(cTil)
        MaterialAlertDialogBuilder(context)
            .setTitle("Add Document Category")
            .setView(box)
            .setPositiveButton("Add") { _, _ ->
                val name = cEd.text?.toString()?.trim().orEmpty()
                if (name.isEmpty()) return@setPositiveButton
                scope.launch {
                    try {
                        val updated = withContext(Dispatchers.IO) { api.adminAddCategory(name) }
                        if (updated.isNotEmpty()) categories = updated
                        toast("Category added!")
                        renderTab()
                    } catch (ex: Exception) {
                        toast("Failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openManageSubCategoriesDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val catNames = categories.ifEmpty { listOf("ID Proof", "Education", "Finance", "General") }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(16), d(12), d(16), d(8))
        }
        col.addView(TextView(context).apply {
            text = "Only ADMIN-2 can add or delete unlimited sub-categories inside any category."
            textSize = 12f
            setTextColor(p.muted)
            setPadding(0, 0, 0, d(8))
        })
        val cSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, catNames)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        col.addView(cSpin)

        val listWrap = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        col.addView(listWrap)

        fun renderSubList() {
            listWrap.removeAllViews()
            val selectedCat = catNames.getOrNull(cSpin.selectedItemPosition) ?: "General"
            val subs = subCategories[selectedCat].orEmpty()
            if (subs.isEmpty()) {
                listWrap.addView(TextView(context).apply {
                    text = "No sub-categories yet under $selectedCat."
                    textSize = 12f
                    setTextColor(p.muted)
                    setPadding(0, d(4), 0, d(8))
                })
            } else {
                subs.forEach { subName ->
                    val row = LinearLayout(context).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        setPadding(0, d(4), 0, d(4))
                    }
                    row.addView(TextView(context).apply {
                        text = "• $subName"
                        textSize = 13f
                        setTextColor(p.text)
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    })
                    row.addView(UiKit.pillBtn(context, "Delete", p.rose, Color.WHITE, compact = true).apply {
                        setOnClickListener {
                            scope.launch {
                                try {
                                    subCategories = withContext(Dispatchers.IO) {
                                        api.adminDeleteSubCategory(selectedCat, subName)
                                    }
                                    toast("Deleted $subName")
                                    renderSubList()
                                    renderTab()
                                } catch (ex: Exception) {
                                    toast("Delete failed: ${ex.message}")
                                }
                            }
                        }
                    })
                    listWrap.addView(row)
                }
            }
        }

        cSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                renderSubList()
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        val (sTil, sEd) = UiKit.inputBox(context, p, "Add Sub-Categories (comma-separated, unlimited)")
        col.addView(sTil)
        col.addView(UiKit.pillBtn(context, "+ Add Sub-Categories", p.emerald).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(4) }
            setOnClickListener {
                val selectedCat = catNames.getOrNull(cSpin.selectedItemPosition) ?: "General"
                val items = sEd.text?.toString().orEmpty()
                    .split(",")
                    .map { it.trim() }
                    .filter { it.isNotEmpty() }
                if (items.isEmpty()) {
                    toast("Enter at least one sub-category name")
                    return@setOnClickListener
                }
                scope.launch {
                    try {
                        subCategories = withContext(Dispatchers.IO) {
                            api.adminAddSubCategories(selectedCat, items)
                        }
                        sEd.setText("")
                        toast("Added ${items.size} sub-categories under $selectedCat!")
                        renderSubList()
                        renderTab()
                    } catch (ex: Exception) {
                        toast("Add failed: ${ex.message}")
                    }
                }
            }
        })

        renderSubList()
        MaterialAlertDialogBuilder(context)
            .setTitle("Sub-Categories Manager (ADMIN-2)")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Done", null)
            .show()
    }

    private fun openManageAdminsDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val targets = listOf("ADMIN-1", "ADMIN-2")
        val tSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, targets)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        col.addView(tSpin)

        val chkU = CheckBox(context).apply { text = "Change Username"; setTextColor(p.text) }
        val (uTil, uEd) = UiKit.inputBox(context, p, "New Admin Username")
        val chkP1 = CheckBox(context).apply { text = "Change Password 1"; setTextColor(p.text) }
        val (p1Til, p1Ed) = UiKit.inputBox(context, p, "New Password 1", password = true)
        val chkP2 = CheckBox(context).apply { text = "Change Password 2 (Master Key)"; setTextColor(p.text) }
        val (p2Til, p2Ed) = UiKit.inputBox(context, p, "New Password 2 (Master Key, min 8 chars)", password = true)
        val chkRec = CheckBox(context).apply { text = "Rotate Recovery Code (min 10 chars)"; setTextColor(p.text) }
        val (recTil, recEd) = UiKit.inputBox(context, p, "New Recovery Code")

        uTil.isEnabled = false; p1Til.isEnabled = false; p2Til.isEnabled = false; recTil.isEnabled = false
        chkU.setOnCheckedChangeListener { _, checked -> uTil.isEnabled = checked }
        chkP1.setOnCheckedChangeListener { _, checked -> p1Til.isEnabled = checked }
        chkP2.setOnCheckedChangeListener { _, checked -> p2Til.isEnabled = checked }
        chkRec.setOnCheckedChangeListener { _, checked -> recTil.isEnabled = checked }

        tSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                val isA2 = pos == 1
                chkP2.visibility = if (isA2) View.VISIBLE else View.GONE
                p2Til.visibility = if (isA2) View.VISIBLE else View.GONE
                if (!isA2) chkP2.isChecked = false
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }

        listOf(chkU, uTil, chkP1, p1Til, chkP2, p2Til, chkRec, recTil).forEach { col.addView(it) }

        MaterialAlertDialogBuilder(context)
            .setTitle("Manage ADMIN-1 / ADMIN-2")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Save Changes") { _, _ ->
                val target = targets[tSpin.selectedItemPosition]
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.adminManageAdmins(
                                targetAdminId = target,
                                newAdminId = if (chkU.isChecked) uEd.text?.toString() else null,
                                newPassword = if (chkP1.isChecked) p1Ed.text?.toString() else null,
                                newPassword2 = if (chkP2.isChecked) p2Ed.text?.toString() else null,
                                newRecoveryCode = if (chkRec.isChecked) recEd.text?.toString() else null,
                            )
                        }
                        toast("$target updated successfully!")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Update failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showDatePicker(target: android.widget.EditText) {
        val cal = Calendar.getInstance()
        DatePickerDialog(
            context,
            { _, y, m, day ->
                val sdf = SimpleDateFormat("yyyy-MM-dd", Locale.US)
                cal.set(y, m, day)
                target.setText(sdf.format(cal.time))
            },
            cal.get(Calendar.YEAR),
            cal.get(Calendar.MONTH),
            cal.get(Calendar.DAY_OF_MONTH),
        ).show()
    }

    private fun toast(msg: String) = Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
}
