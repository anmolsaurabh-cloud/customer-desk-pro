package com.customerdesk.pro

import android.app.DatePickerDialog
import android.content.Context
import android.graphics.Color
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
import eightbitlab.com.blurview.BlurTarget
import eightbitlab.com.blurview.BlurView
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
 * Unified Management Console (v4.1) — Full Frosted Glass UI.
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

    private var chromeTopPx = 0
    private var chromeBottomPx = 0

    private lateinit var rootLayout: FrameLayout
    private lateinit var blurTarget: BlurTarget
    private lateinit var topBlurBar: BlurView
    private lateinit var bottomBlurBar: BlurView
    private lateinit var bodyContainer: FrameLayout
    private lateinit var bottomNav: BottomNavigationView

    fun buildRootView(): View {
        palette = UiKit.paletteByName(cache.themeName)
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        chromeTopPx = d(68)
        chromeBottomPx = d(68)

        rootLayout = FrameLayout(context).apply {
            background = UiKit.auroraBackground(p)
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            )
        }

        blurTarget = BlurTarget(context).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            )
        }
        bodyContainer = FrameLayout(context).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            )
        }
        blurTarget.addView(bodyContainer)
        rootLayout.addView(blurTarget)

        // Frosted Top Header Bar
        topBlurBar = UiKit.frostedBlurBar(context, p, blurTarget, 20f).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP,
            )
        }
        val topChrome = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val topBar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(d(12), d(8), d(12), d(8))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(62))
        }
        val logoIv = ImageView(context).apply {
            setImageResource(R.drawable.ic_launcher_cdp)
            layoutParams = LinearLayout.LayoutParams(d(34), d(34)).apply { rightMargin = d(10) }
        }
        val titleCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                rightMargin = d(8)
            }
            addView(TextView(context).apply {
                text = admin.optString("display_name", if (isOwner) "Owner Console" else "Support Console")
                textSize = 15.5f
                typeface = UiKit.fontBold(context)
                setTextColor(p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            addView(TextView(context).apply {
                text = "${admin.optString("admin_id", "STAFF")} · v${InAppUpdater.CURRENT_APP_VERSION}"
                textSize = 11f
                typeface = UiKit.fontMono(context)
                setTextColor(if (isOwner) p.emerald else p.cyan)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
        }
        topBar.addView(logoIv)
        topBar.addView(titleCol)
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_theme, p.cardAlt, p.amber, 36).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener {
                UiKit.showThemePickerDialog(context, p, cache.themeName, onSelectTheme)
            }
        })
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_refresh, p.cardAlt, p.cyan, 36).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener { refreshAll(true) }
        })
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_more_vert, p.cardAlt, p.text, 36).apply {
            setOnClickListener { anchor ->
                UiKit.showFrostedMenu(
                    anchor,
                    p,
                    listOf(
                        UiKit.FrostedMenuItem(1, "Switch Theme", R.drawable.ic_action_theme, p.amber),
                        UiKit.FrostedMenuItem(2, "Check App Updates", R.drawable.ic_download, p.emerald),
                        UiKit.FrostedMenuItem(3, "About App", R.drawable.ic_shield_lock, p.cyan),
                        UiKit.FrostedMenuItem(4, "Sign Out", R.drawable.ic_action_logout, p.rose),
                    ),
                ) { id ->
                    when (id) {
                        1 -> UiKit.showThemePickerDialog(context, p, cache.themeName, onSelectTheme)
                        2 -> InAppUpdater.checkAndPrompt(context, scope, api, p) { toast(it) }
                        3 -> UiKit.showAboutDialog(context, p, InAppUpdater.CURRENT_APP_VERSION)
                        4 -> onLogout()
                    }
                }
            }
        })
        topChrome.addView(topBar)
        topChrome.addView(UiKit.hairlineDivider(context, p))
        topBlurBar.addView(topChrome)
        rootLayout.addView(topBlurBar)

        // Frosted Bottom Nav
        bottomBlurBar = UiKit.frostedBlurBar(context, p, blurTarget, 20f).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM,
            )
        }
        val bottomCol = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        bottomCol.addView(UiKit.hairlineDivider(context, p))
        bottomNav = UiKit.styledBottomNav(context, p).apply {
            menu.add(0, 0, 0, "Customers").setIcon(R.drawable.ic_nav_customers)
            menu.add(0, 1, 1, "Tasks").setIcon(R.drawable.ic_nav_tasks)
            menu.add(0, 2, 2, "Payments").setIcon(R.drawable.ic_nav_payments)
            menu.add(0, 3, 3, "Settings").setIcon(R.drawable.ic_nav_settings)
            setOnItemSelectedListener { item ->
                currentTab = item.itemId
                renderTab()
                true
            }
        }
        bottomCol.addView(bottomNav)
        bottomBlurBar.addView(bottomCol)
        rootLayout.addView(bottomBlurBar)

        topBlurBar.addOnLayoutChangeListener { v, _, top, _, bottom, _, _, _, _ ->
            val h = (bottom - top).coerceAtLeast(v.height)
            if (h > 0 && h != chromeTopPx) {
                chromeTopPx = h
                applyTabChromePadding(bodyContainer.getChildAt(0))
            }
        }
        bottomBlurBar.addOnLayoutChangeListener { v, _, top, _, bottom, _, _, _, _ ->
            val h = (bottom - top).coerceAtLeast(v.height)
            if (h > 0 && h != chromeBottomPx) {
                chromeBottomPx = h
                applyTabChromePadding(bodyContainer.getChildAt(0))
            }
        }

        loadCachedFirst()
        renderTab()
        refreshAll(false)
        return rootLayout
    }

    private fun applyTabChromePadding(tabView: View?) {
        val scroll = tabView as? ScrollView ?: return
        val d = { v: Int -> UiKit.dp(context, v) }
        scroll.clipToPadding = false
        scroll.getChildAt(0)?.setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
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
        val tabView = when (currentTab) {
            0 -> buildCustomersTab()
            1 -> buildTasksTab()
            2 -> buildPaymentsTab()
            else -> buildSettingsTab()
        }
        applyTabChromePadding(tabView)
        bodyContainer.addView(tabView)
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 1: CUSTOMERS
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildCustomersTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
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
                background = UiKit.frostedSurfaceDrawable(context, p, p.amber, 14, 0.14f)
            }
            wCol.addView(TextView(context).apply {
                text = "Security Notice"
                textSize = 13f
                typeface = UiKit.fontBold(context)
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
                    typeface = UiKit.fontBold(context)
                    setTextColor(p.text)
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                addView(TextView(context).apply {
                    val ph = c.optString("phone", "No phone").ifBlank { "No phone" }
                    text = "${c.optString("user_id")} · $ph · ${c.optInt("doc_count", 0)} docs"
                    textSize = 12f
                    typeface = UiKit.fontRegular(context)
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
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Customer Password for ${cust.optString("user_id")}", password = true)
        box.addView(pwTil)
        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Unlock Customer Vault",
            body = box,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Unlock", p.cyan) {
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
                },
            ),
        )
    }

    private fun openAdminUploadMenu(cust: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        lateinit var dlg: android.app.Dialog

        val onPicked: (String, ByteArray) -> Unit = { fname, bytes ->
            openAdminUploadConfirm(cust, fname, bytes)
        }
        val opts = listOf(
            Triple("Upload File (PDF / Image)", R.drawable.ic_upload, p.cyan) to { requestFilePick(onPicked) },
            Triple("Scan with Camera", R.drawable.ic_camera, p.indigo) to { requestCameraCapture(onPicked) },
            Triple("Choose from Gallery", R.drawable.ic_nav_studio, p.emerald) to { requestGalleryPick(onPicked) },
        )
        opts.forEach { (meta, action) ->
            val (label, iconRes, tint) = meta
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(d(14), d(12), d(14), d(12))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            UiKit.attachFrostedTouch(
                row,
                p,
                UiKit.mixColors(p.cardAlt, tint, 0.20f, if (p.dark) 175 else 220),
                UiKit.mixColors(p.border, tint, 0.50f, 155),
                14,
                1,
            )
            row.addView(ImageView(context).apply {
                setImageResource(iconRes)
                setColorFilter(tint)
                layoutParams = LinearLayout.LayoutParams(d(20), d(20)).apply { rightMargin = d(12) }
            })
            row.addView(TextView(context).apply {
                text = label
                textSize = 14f
                typeface = UiKit.fontSemiBold(context)
                setTextColor(p.text)
            })
            row.setOnClickListener {
                dlg.dismiss()
                action()
            }
            col.addView(row)
        }

        dlg = UiKit.frostedDialog(
            context,
            p,
            "Upload to ${cust.optString("user_id")}",
            col,
            listOf(UiKit.FrostedAction("Cancel", p.cardAlt) {}),
        )
    }

    private fun openAdminUploadConfirm(cust: JSONObject, filename: String, bytes: ByteArray) {
        val p = palette
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val defTitle = filename.substringBeforeLast(".").ifBlank { "Document" }
        val (tTil, tEd) = UiKit.inputBox(context, p, "Document Title", defTitle)
        col.addView(tTil)
        val cats = categories.ifEmpty { listOf("ID Proof", "Education", "Finance", "General") }
        val cSpin = Spinner(context).apply { adapter = UiKit.spinnerAdapter(context, p, cats) }
        col.addView(cSpin)

        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Upload (${(bytes.size / 1024).coerceAtLeast(1)} KB)",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Upload", p.emerald) {
                    val cat = cats.getOrElse(cSpin.selectedItemPosition) { "General" }
                    toast("Uploading...")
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
                            toast("Uploaded to ${cust.optString("user_id")}")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Upload failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun confirmTrashCustomer(c: JSONObject) {
        UiKit.showFrostedConfirm(
            ctx = context,
            p = palette,
            title = "Move to Trash?",
            message = "Move '${c.optString("full_name")}' to 30-day Trash?",
            confirmLabel = "Move to Trash",
            confirmColor = palette.rose,
        ) {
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
    }

    private fun openNewCustomerDialog() {
        val p = palette
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (uTil, uEd) = UiKit.inputBox(context, p, "Customer User ID")
        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name")
        val (fnTil, fnEd) = UiKit.inputBox(context, p, "Father's Name")
        val (mnTil, mnEd) = UiKit.inputBox(context, p, "Mother's Name")
        val (phTil, phEd) = UiKit.inputBox(context, p, "Mobile Number")
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email")
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address")
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Password (min 8 chars, mixed types)", password = true)
        listOf(uTil, nTil, fnTil, mnTil, phTil, emTil, adTil, pwTil).forEach { col.addView(it) }

        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Create New Customer",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Create", p.emerald) {
                    scope.launch {
                        try {
                            withContext(Dispatchers.IO) {
                                api.adminCreateCustomer(
                                    userId = uEd.text?.toString().orEmpty(),
                                    fullName = nEd.text?.toString().orEmpty(),
                                    phone = phEd.text?.toString().orEmpty(),
                                    email = emEd.text?.toString().orEmpty(),
                                    address = adEd.text?.toString().orEmpty(),
                                    password = pwEd.text?.toString().orEmpty(),
                                    fatherName = fnEd.text?.toString().orEmpty(),
                                    motherName = mnEd.text?.toString().orEmpty(),
                                )
                            }
                            toast("Customer created")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Create failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openEditCustomerDialog(cust: JSONObject) {
        val p = palette
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (uTil, uEd) = UiKit.inputBox(context, p, "User ID", cust.optString("user_id"))
        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name", cust.optString("full_name"))
        val (fnTil, fnEd) = UiKit.inputBox(context, p, "Father's Name", cust.optString("father_name"))
        val (mnTil, mnEd) = UiKit.inputBox(context, p, "Mother's Name", cust.optString("mother_name"))
        val (phTil, phEd) = UiKit.inputBox(context, p, "Mobile Number", cust.optString("phone"))
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email", cust.optString("email"))
        val (dobTil, dobEd) = UiKit.inputBox(context, p, "Date of Birth (YYYY-MM-DD)", cust.optString("dob"))
        dobEd.setOnClickListener { showDatePicker(dobEd) }
        val (bgTil, bgEd) = UiKit.inputBox(context, p, "Blood Group", cust.optString("blood_group"))
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address", cust.optString("address"))
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "New Password (optional, min 8 chars)", password = true)
        listOf(uTil, nTil, fnTil, mnTil, phTil, emTil, dobTil, bgTil, adTil, pwTil).forEach { col.addView(it) }

        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Edit Customer",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save", p.indigo) {
                    scope.launch {
                        try {
                            withContext(Dispatchers.IO) {
                                api.adminUpdateCustomer(
                                    customerId = cust.getInt("id"),
                                    userId = uEd.text?.toString().orEmpty(),
                                    fullName = nEd.text?.toString().orEmpty(),
                                    phone = phEd.text?.toString().orEmpty(),
                                    email = emEd.text?.toString().orEmpty(),
                                    address = adEd.text?.toString().orEmpty(),
                                    newPassword = pwEd.text?.toString().orEmpty(),
                                    dob = dobEd.text?.toString()?.trim(),
                                    bloodGroup = bgEd.text?.toString()?.trim(),
                                    fatherName = fnEd.text?.toString()?.trim(),
                                    motherName = mnEd.text?.toString()?.trim(),
                                )
                            }
                            toast("Customer updated")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Update failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openTrashDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        scope.launch {
            try {
                val deleted = withContext(Dispatchers.IO) { api.adminListTrash() }
                val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
                if (deleted.length() == 0) {
                    col.addView(TextView(context).apply {
                        text = "Trash is empty."
                        typeface = UiKit.fontRegular(context)
                        setTextColor(p.muted)
                        setPadding(d(4), d(8), d(4), d(8))
                    })
                } else {
                    for (i in 0 until deleted.length()) {
                        val c = deleted.getJSONObject(i)
                        val row = LinearLayout(context).apply {
                            orientation = LinearLayout.HORIZONTAL
                            gravity = Gravity.CENTER_VERTICAL
                            background = UiKit.frostedSurfaceDrawable(context, p, p.amber, 12, 0.10f)
                            setPadding(d(12), d(10), d(12), d(10))
                            layoutParams = LinearLayout.LayoutParams(
                                LinearLayout.LayoutParams.MATCH_PARENT,
                                LinearLayout.LayoutParams.WRAP_CONTENT,
                            ).apply { bottomMargin = d(8) }
                        }
                        row.addView(TextView(context).apply {
                            text = "${c.optString("full_name")} [${c.optString("user_id")}]\nDeleted: ${c.optString("deleted_at").take(10)}"
                            setTextColor(p.text)
                            textSize = 13f
                            typeface = UiKit.fontRegular(context)
                            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                                rightMargin = d(8)
                            }
                        })
                        row.addView(UiKit.pillBtn(context, "Restore", p.emerald, Color.WHITE, compact = true).apply {
                            setOnClickListener { btn ->
                                btn.isEnabled = false
                                scope.launch {
                                    try {
                                        withContext(Dispatchers.IO) { api.adminRestoreCustomer(c.getInt("id")) }
                                        toast("Restored ${c.optString("full_name")}")
                                        col.removeView(row)
                                        refreshAll(showToast = false, force = true)
                                    } catch (ex: Exception) {
                                        btn.isEnabled = true
                                        toast("Restore failed: ${ex.message}")
                                    }
                                }
                            }
                        })
                        col.addView(row)
                    }
                }
                UiKit.frostedDialog(
                    ctx = context,
                    p = p,
                    title = "Trash · 30-Day Recovery",
                    body = col,
                    actions = listOf(UiKit.FrostedAction("Close", p.cardAlt) {}),
                )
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
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
        }
        col.addView(UiKit.pillBtn(context, "+ Add Customer Task", p.indigo).apply {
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
                    typeface = UiKit.fontBold(context)
                    textSize = 14.5f
                })
                addView(TextView(context).apply {
                    val amt = t.optDouble("total_payable", t.optDouble("amount", 0.0))
                    text = "Due: ${t.optString("due_date", "—").ifBlank { "—" }} · Payable ₹%.2f".format(amt)
                    setTextColor(p.muted)
                    typeface = UiKit.fontRegular(context)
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
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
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

        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Create Task",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save Task", p.indigo) {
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
                },
            ),
        )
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
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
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

        col.addView(UiKit.pillBtn(context, "+ Record Payment", p.emerald).apply {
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
                text = "₹%.2f%s · %s\n%s".format(py.optDouble("amount", 0.0), custTag, py.optString("note", "Payment").ifBlank { "Payment" }, dt)
                setTextColor(p.text)
                typeface = UiKit.fontRegular(context)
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
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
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

        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Record Payment",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save Payment", p.emerald) {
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
                },
            ),
        )
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 4: OWNER & SETTINGS
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildSettingsTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
        }

        // Theme Picker Card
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
            typeface = UiKit.fontBold(context)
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
        UiKit.THEME_CHOICES.take(2).forEachIndexed { idx, (key, title) ->
            val active = cache.themeName == key || (key == "frost-obsidian" && cache.themeName == "midnight")
            themeRow1.addView(UiKit.pillBtn(context, title, if (active) p.cyan else p.cardAlt, if (active) Color.WHITE else p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx == 0) rightMargin = d(6)
                }
                setOnClickListener { onSelectTheme(key) }
            })
        }
        val themeRow2 = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        UiKit.THEME_CHOICES.drop(2).forEachIndexed { idx, (key, title) ->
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

        // Owner Controls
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
                text = "Owner Controls"
                textSize = 15.5f
                typeface = UiKit.fontBold(context)
                setTextColor(p.emerald)
                setPadding(0, 0, 0, d(10))
            })
            oCol.addView(UiKit.pillBtn(context, "Manage Admin Accounts", p.indigo).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
                setOnClickListener { openManageAdminsDialog() }
            })
            oCol.addView(TextView(context).apply {
                val subCount = subCategories.values.sumOf { it.size }
                text = "Categories: ${categories.joinToString(", ")}\nSub-Categories: $subCount"
                textSize = 12.5f
                typeface = UiKit.fontRegular(context)
                setTextColor(p.muted)
                setPadding(0, 0, 0, d(8))
            })
            oCol.addView(UiKit.pillBtn(context, "+ Add Category", p.cyan).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
                setOnClickListener { openAddCategoryDialog() }
            })
            oCol.addView(UiKit.pillBtn(context, "Manage Sub-Categories", p.emerald).apply {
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
            text = "System & Backups"
            textSize = 15.5f
            typeface = UiKit.fontBold(context)
            setTextColor(p.text)
            setPadding(0, 0, 0, d(4))
        })
        sCol.addView(TextView(context).apply {
            text = "Offline Vault: ${stats.profileCount} profiles · ${stats.docCount} docs · ${stats.previewCount} previews ($mbText)"
            textSize = 12f
            typeface = UiKit.fontRegular(context)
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
        sCol.addView(UiKit.pillBtn(context, "Check App Update (v${InAppUpdater.CURRENT_APP_VERSION})", p.indigo).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener {
                InAppUpdater.checkAndPrompt(context, scope, api, p) { toast(it) }
            }
        })
        sCol.addView(UiKit.pillBtn(context, "About App", p.cardAlt, p.cyan).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener { UiKit.showAboutDialog(context, p, InAppUpdater.CURRENT_APP_VERSION) }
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
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (cTil, cEd) = UiKit.inputBox(context, p, "Category Name")
        box.addView(cTil)
        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Add Category",
            body = box,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Add", p.cyan) {
                    val name = cEd.text?.toString()?.trim().orEmpty()
                    if (name.isEmpty()) return@FrostedAction
                    scope.launch {
                        try {
                            val updated = withContext(Dispatchers.IO) { api.adminAddCategory(name) }
                            if (updated.isNotEmpty()) categories = updated
                            toast("Category added")
                            renderTab()
                        } catch (ex: Exception) {
                            toast("Failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openManageSubCategoriesDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val catNames = categories.ifEmpty { listOf("ID Proof", "Education", "Finance", "General") }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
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
                    textSize = 12.5f
                    typeface = UiKit.fontRegular(context)
                    setTextColor(p.muted)
                    setPadding(0, d(4), 0, d(8))
                })
            } else {
                subs.forEach { subName ->
                    val row = LinearLayout(context).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        background = UiKit.frostedSurfaceDrawable(context, p, p.cyan, 12, 0.10f)
                        setPadding(d(10), d(7), d(10), d(7))
                        layoutParams = LinearLayout.LayoutParams(
                            LinearLayout.LayoutParams.MATCH_PARENT,
                            LinearLayout.LayoutParams.WRAP_CONTENT,
                        ).apply { bottomMargin = d(6) }
                    }
                    row.addView(TextView(context).apply {
                        text = subName
                        textSize = 13.5f
                        typeface = UiKit.fontSemiBold(context)
                        setTextColor(p.text)
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    })
                    row.addView(UiKit.iconSquareBtn(context, R.drawable.ic_delete, p.cardAlt, p.rose, 30).apply {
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

        val (sTil, sEd) = UiKit.inputBox(context, p, "Add Sub-Categories (comma separated)")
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
                        toast("Added ${items.size} sub-categories")
                        renderSubList()
                        renderTab()
                    } catch (ex: Exception) {
                        toast("Add failed: ${ex.message}")
                    }
                }
            }
        })

        renderSubList()
        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Sub-Categories Manager",
            body = col,
            actions = listOf(UiKit.FrostedAction("Done", p.indigo) {}),
        )
    }

    private fun openManageAdminsDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val targets = listOf("ADMIN-1", "ADMIN-2")
        val tSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, targets)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        col.addView(tSpin)

        val chkU = CheckBox(context).apply { text = "Change Username"; setTextColor(p.text); typeface = UiKit.fontSemiBold(context) }
        val (uTil, uEd) = UiKit.inputBox(context, p, "New Username")
        val chkP1 = CheckBox(context).apply { text = "Change Primary Password"; setTextColor(p.text); typeface = UiKit.fontSemiBold(context) }
        val (p1Til, p1Ed) = UiKit.inputBox(context, p, "New Password", password = true)
        val chkP2 = CheckBox(context).apply { text = "Change Secondary Key"; setTextColor(p.text); typeface = UiKit.fontSemiBold(context) }
        val (p2Til, p2Ed) = UiKit.inputBox(context, p, "New Secondary Key (min 8 chars)", password = true)
        val chkRec = CheckBox(context).apply { text = "Rotate Recovery Code (min 10 chars)"; setTextColor(p.text); typeface = UiKit.fontSemiBold(context) }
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

        UiKit.frostedDialog(
            ctx = context,
            p = p,
            title = "Manage Admin Accounts",
            body = col,
            actions = listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save Changes", p.indigo) {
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
                            toast("Updated successfully")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Update failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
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
