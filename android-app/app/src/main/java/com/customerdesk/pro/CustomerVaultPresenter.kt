package com.customerdesk.pro

import android.app.DatePickerDialog
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.MimeTypeMap
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.android.material.switchmaterial.SwitchMaterial
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

/**
 * Reusable Full Customer Vault Workspace (used both for Customer Login AND ADMIN-1 Password-Gated Unlock).
 * Tabs: Vault (Folders + Locks + Docs + Viewer + Upload) | ID Card (3D Card + Profile + Security) | Studio | Billing
 */
class CustomerVaultPresenter(
    private val context: Context,
    private val scope: CoroutineScope,
    private val api: PortalApiClient,
    private val cache: LocalVaultCache,
    private var customer: JSONObject,
    private val requestFilePick: (onPicked: (String, ByteArray) -> Unit) -> Unit,
    private val requestGalleryPick: (onPicked: (String, ByteArray) -> Unit) -> Unit,
    private val requestCameraCapture: (onPicked: (String, ByteArray) -> Unit) -> Unit,
    private val onToggleTheme: (() -> Unit)? = null,
    private val onLogoutOrClose: () -> Unit,
    private val closeLabel: String = "Sign Out",
) {

    private var palette = UiKit.paletteByName(cache.themeName)
    private var currentTab = 0 // 0=Vault, 1=Card, 2=Studio, 3=Billing
    private var docs: List<JSONObject> = emptyList()
    private var categories: List<String> = listOf("ID Proof", "Education", "Finance", "General")
    private var subCategories: Map<String, List<String>> = emptyMap()
    private var ledger: JSONObject = JSONObject()
    private var recentActivity: List<JSONObject> = emptyList()

    private var searchQuery = ""
    private var selectedCat = "ALL"
    private var selectedSubCat = "ALL"
    private var sortMode = 0 // 0=Newest, 1=Name, 2=Category, 3=Size
    private val expandedFolders = mutableSetOf<String>()
    private val unlockedFolders = mutableSetOf<String>()

    private var studioSelectedDocUid: String? = null
    private var studioBitmap: Bitmap? = null
    private var studioCropView: UiKit.CropPreviewView? = null
    private var syncStatusText = "Local Cache Ready"
    @Volatile
    private var backupJobActive = false

    private lateinit var rootLayout: LinearLayout
    private lateinit var headerBadge: TextView
    private lateinit var syncBadge: TextView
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

        // Fixed 60dp Header Bar (physically bounded so content never collapses)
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
                text = customer.optString("full_name", "Customer Vault")
                textSize = 16f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            headerBadge = TextView(context).apply {
                text = "${customer.optString("user_id", "")} • Private Vault"
                textSize = 12f
                setTextColor(p.cyan)
                typeface = Typeface.MONOSPACE
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            addView(headerBadge)
        }
        topBar.addView(logoIv)
        topBar.addView(titleCol)

        if (onToggleTheme != null) {
            topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_theme, p.cardAlt, p.amber).apply {
                (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
                setOnClickListener { onToggleTheme.invoke() }
            })
        }
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_refresh, p.cardAlt, p.cyan).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener { refreshAll(showToast = true) }
        })
        if (closeLabel == "Sign Out") {
            topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_logout, Color.argb(40, 251, 113, 133), p.rose).apply {
                setOnClickListener { onLogoutOrClose() }
            })
        } else {
            topBar.addView(UiKit.pillBtn(context, "Close", p.rose, Color.WHITE, compact = true).apply {
                setOnClickListener { onLogoutOrClose() }
            })
        }
        rootLayout.addView(topBar)

        // Slim Full-Width Cloud Sync Strip
        val syncStrip = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.argb(20, 56, 189, 248))
            setPadding(d(14), d(5), d(14), d(5))
        }
        syncBadge = TextView(context).apply {
            text = syncStatusText
            textSize = 11f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.emerald)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        syncStrip.addView(syncBadge)
        syncStrip.addView(TextView(context).apply {
            text = "AES-256-GCM • v3.0"
            textSize = 10.5f
            setTextColor(p.muted)
        })
        rootLayout.addView(syncStrip)
        rootLayout.addView(UiKit.hairlineDivider(context, p))

        bodyContainer = FrameLayout(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        rootLayout.addView(bodyContainer)
        rootLayout.addView(UiKit.hairlineDivider(context, p))

        bottomNav = UiKit.styledBottomNav(context, p).apply {
            menu.add(0, 0, 0, "Vault").setIcon(R.drawable.ic_nav_vault)
            menu.add(0, 1, 1, "ID Card").setIcon(R.drawable.ic_nav_card)
            menu.add(0, 2, 2, "Studio").setIcon(R.drawable.ic_nav_studio)
            menu.add(0, 3, 3, "Billing").setIcon(R.drawable.ic_nav_billing)
            setOnItemSelectedListener { item ->
                currentTab = item.itemId
                renderCurrentTab()
                true
            }
        }
        rootLayout.addView(bottomNav)

        loadCachedFirst()
        refreshAll(showToast = false, force = false)
        return rootLayout
    }

    private fun userIdKey(): String = customer.optString("user_id", "CUST").uppercase()

    private fun updateBackupBadgeSummary() {
        if (docs.isEmpty()) {
            updateSyncBadge("Local Backup ✓ (0 files)", palette.emerald)
            return
        }
        val cachedCount = docs.count { cache.hasDocCached(it.optString("doc_uid")) }
        if (cachedCount >= docs.size) {
            updateSyncBadge("Local Backup ✓ (${docs.size}/${docs.size} files)", palette.emerald)
        } else {
            updateSyncBadge("Cached $cachedCount/${docs.size} • Syncing Backup...", palette.cyan)
        }
    }

    private fun loadCachedFirst() {
        cache.loadCustomerProfile(userIdKey())?.let { (cachedCust, cachedAct) ->
            if (cachedCust != null) {
                val merged = JSONObject(cachedCust.toString())
                val it = customer.keys()
                while (it.hasNext()) {
                    val k = it.next()
                    val v = customer.opt(k)
                    if (v != null && v.toString().isNotBlank() && v.toString() != "null") {
                        merged.put(k, v)
                    }
                }
                customer = merged
            }
            if (cachedAct != null) {
                recentActivity = (0 until cachedAct.length()).map { cachedAct.getJSONObject(it) }
            }
        }
        cache.loadJsonArray("docs_${userIdKey()}")?.let { arr ->
            docs = (0 until arr.length()).map { arr.getJSONObject(it) }
        }
        cache.loadJsonObject("ledger_${userIdKey()}")?.let { ledger = it }
        cache.loadJsonArray("categories_all")?.let { arr ->
            val list = (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
            if (list.isNotEmpty()) categories = list
        }
        cache.loadJsonObject("sub_categories_all")?.let { obj ->
            val map = linkedMapOf<String, List<String>>()
            val keys = obj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                val arr = obj.optJSONArray(k) ?: continue
                map[k] = (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
            }
            subCategories = map
        }
        // Expand first couple folders by default for instant browsing
        allKnownFolders().take(3).forEach { expandedFolders.add(it) }
        updateBackupBadgeSummary()
        renderCurrentTab()
    }

    private fun backupUncachedDocsInBackground() {
        if (backupJobActive || docs.isEmpty()) {
            updateBackupBadgeSummary()
            return
        }
        val targets = docs.filter { d ->
            val uid = d.optString("doc_uid")
            val isPdf = d.optString("ext").equals(".pdf", ignoreCase = true)
            uid.isNotBlank() && (!cache.hasDocCached(uid) || (isPdf && !cache.hasPreviewCached(uid, 1)))
        }
        if (targets.isEmpty()) {
            updateBackupBadgeSummary()
            return
        }
        backupJobActive = true
        val total = docs.size
        scope.launch {
            var newSaved = 0
            try {
                for ((idx, doc) in targets.withIndex()) {
                    val uid = doc.optString("doc_uid")
                    val isPdf = doc.optString("ext").equals(".pdf", ignoreCase = true)
                    val doneNow = docs.count { cache.hasDocCached(it.optString("doc_uid")) }
                    updateSyncBadge("Backing up local ${doneNow}/$total...", palette.cyan)
                    withContext(Dispatchers.IO) {
                        if (!cache.hasDocCached(uid)) {
                            val bytes = api.downloadDocumentBytes(uid)
                            if (bytes.isNotEmpty()) {
                                cache.putDoc(uid, bytes)
                                newSaved++
                            }
                        }
                        if (isPdf && !cache.hasPreviewCached(uid, 1)) {
                            val prev = api.downloadPreviewImageBytes(uid, 1)
                            if (prev.isNotEmpty()) cache.putPreview(uid, 1, prev)
                        }
                    }
                    if ((idx + 1) % 2 == 0) updateBackupBadgeSummary()
                }
                updateBackupBadgeSummary()
                if (newSaved > 0 && currentTab == 0) renderCurrentTab()
            } catch (_: Exception) {
                updateBackupBadgeSummary()
            } finally {
                backupJobActive = false
            }
        }
    }

    fun refreshAll(showToast: Boolean = false, force: Boolean = showToast) {
        val syncKey = "cust_${userIdKey()}"
        if (!force && cache.loadJsonArray("docs_${userIdKey()}") != null && !cache.shouldAutoSync(syncKey)) {
            updateBackupBadgeSummary()
            backupUncachedDocsInBackground()
            return
        }
        updateSyncBadge("Syncing delta...", palette.amber)
        scope.launch {
            try {
                val boot = withContext(Dispatchers.IO) {
                    api.customerBootstrap()
                }
                val actArr = boot.optJSONArray("recent_activity") ?: JSONArray()
                boot.optJSONObject("customer")?.let {
                    customer = it
                    cache.updateSessionUser(it)
                    cache.saveCustomerProfile(userIdKey(), it, actArr)
                }
                recentActivity = (0 until actArr.length()).map { actArr.getJSONObject(it) }

                val docsArr = boot.optJSONArray("documents") ?: JSONArray()
                docs = (0 until docsArr.length()).map { docsArr.getJSONObject(it) }
                cache.saveJsonArray("docs_${userIdKey()}", docsArr)

                val catArr = boot.optJSONArray("categories")
                val cats = if (catArr != null) {
                    (0 until catArr.length()).mapNotNull { catArr.optString(it).takeIf { s -> s.isNotBlank() } }
                } else {
                    emptyList()
                }
                categories = cats.ifEmpty { categories }
                cache.saveJsonArray("categories_all", JSONArray(categories))

                val subObj = boot.optJSONObject("sub_categories")
                if (subObj != null) {
                    val map = linkedMapOf<String, List<String>>()
                    val keys = subObj.keys()
                    while (keys.hasNext()) {
                        val k = keys.next()
                        val arr = subObj.optJSONArray(k) ?: continue
                        map[k] = (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
                    }
                    subCategories = map
                    cache.saveJsonObject("sub_categories_all", subObj)
                }

                val lg = boot.optJSONObject("ledger") ?: JSONObject()
                ledger = lg
                cache.saveJsonObject("ledger_${userIdKey()}", lg)

                val digest = cache.payloadDigest(
                    "${customer}|${docsArr}|${lg}|${categories.joinToString(",")}",
                )
                val changed = cache.markSyncedIfChanged(syncKey, digest)
                updateBackupBadgeSummary()
                if (changed || force) renderCurrentTab()
                backupUncachedDocsInBackground()
                if (showToast) toast("Synced & backed up locally (${docs.size} docs)")
            } catch (ex: Exception) {
                updateSyncBadge("Offline Local Backup", palette.amber)
                if (showToast) toast("Offline mode: ${ex.message}")
            }
        }
    }

    private fun updateSyncBadge(text: String, color: Int) {
        syncStatusText = text
        if (::syncBadge.isInitialized) {
            syncBadge.text = text
            syncBadge.setTextColor(color)
        }
    }

    private fun renderCurrentTab() {
        if (!::bodyContainer.isInitialized) return
        bodyContainer.removeAllViews()
        when (currentTab) {
            0 -> bodyContainer.addView(buildVaultTab())
            1 -> bodyContainer.addView(buildCardTab())
            2 -> bodyContainer.addView(buildStudioTab())
            else -> bodyContainer.addView(buildBillingTab())
        }
    }

    private fun allKnownFolders(): List<String> {
        val set = linkedSetOf<String>()
        set.addAll(categories)
        set.addAll(cache.getCustomFolders(userIdKey()).keys)
        docs.mapNotNull { it.optString("category").takeIf { c -> c.isNotBlank() } }.forEach { set.add(it) }
        return set.toList()
    }

    private fun subCatsFor(category: String): List<String> {
        val key = subCategories.keys.firstOrNull { it.equals(category, ignoreCase = true) } ?: return emptyList()
        return subCategories[key].orEmpty()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 1: VAULT (Search, Folders + Password Locks, Upload, View, Edit)
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildVaultTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        // Quick 2x2 Action Grid (never cramped)
        val actGrid = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val rowA = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(6) }
        }
        rowA.addView(UiKit.pillBtn(context, "Upload File", p.cyan, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { requestFilePick { name, bytes -> openUploadConfirmDialog(name, bytes) } }
        })
        rowA.addView(UiKit.pillBtn(context, "Scan Camera", p.indigo, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { requestCameraCapture { name, bytes -> openUploadConfirmDialog(name, bytes) } }
        })
        val rowB = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(6) }
        }
        rowB.addView(UiKit.pillBtn(context, "Pick Gallery", p.emerald, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { requestGalleryPick { name, bytes -> openUploadConfirmDialog(name, bytes) } }
        })
        rowB.addView(UiKit.pillBtn(context, "+ Category", p.amber, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { openNewFolderDialog() }
        })
        val rowC = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        rowC.addView(UiKit.pillBtn(context, "Delete Category", p.cardAlt, p.rose, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            setOnClickListener { openDeleteCategoryDialog() }
        })
        actGrid.addView(rowA)
        actGrid.addView(rowB)
        actGrid.addView(rowC)
        col.addView(actGrid)

        // Search + Sort Row
        val filterCard = UiKit.card(context, p, 14).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val fInner = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(12), d(10), d(12), d(10))
        }
        val (searchTil, searchEdit) = UiKit.inputBox(context, p, "Search title, UID, sub-category...", searchQuery)
        searchEdit.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                searchQuery = s?.toString() ?: ""
                renderDocFoldersOnly(col, docsListSlotIndex = col.childCount - 1)
            }
            override fun afterTextChanged(s: Editable?) {}
        })
        fInner.addView(searchTil)

        val sortSpin = Spinner(context).apply {
            val sortOpts = listOf("Sort: Newest First", "Sort: Name A → Z", "Sort: Category", "Sort: Largest First")
            adapter = UiKit.spinnerAdapter(context, p, sortOpts)
            setSelection(sortMode, false)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                    if (sortMode != pos) {
                        sortMode = pos
                        renderDocFoldersOnly(col, docsListSlotIndex = col.childCount - 1)
                    }
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        fInner.addView(sortSpin)
        filterCard.addView(fInner)
        col.addView(filterCard)

        // Category Filter Chips
        val chipScroll = HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val chipGroup = ChipGroup(context).apply { isSingleSelection = true }
        val chipCats = listOf("ALL") + allKnownFolders()
        for (cat in chipCats) {
            val csl = android.content.res.ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(p.indigo, p.cardAlt),
            )
            val txtCsl = android.content.res.ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(Color.WHITE, p.text),
            )
            val ch = Chip(context).apply {
                text = cat
                isCheckable = true
                isChecked = selectedCat == cat
                setTextColor(txtCsl)
                chipBackgroundColor = csl
                setOnClickListener {
                    selectedCat = cat
                    selectedSubCat = "ALL"
                    renderCurrentTab()
                }
            }
            chipGroup.addView(ch)
        }
        chipScroll.addView(chipGroup)
        col.addView(chipScroll)

        // Sub-Category Filter Chips (when active category has ADMIN-2 sub-categories)
        val activeSubs = if (selectedCat != "ALL") subCatsFor(selectedCat) else emptyList()
        if (activeSubs.isNotEmpty()) {
            val subScroll = HorizontalScrollView(context).apply {
                isHorizontalScrollBarEnabled = false
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
            }
            val subGroup = ChipGroup(context).apply { isSingleSelection = true }
            for (sc in listOf("ALL") + activeSubs) {
                val csl = android.content.res.ColorStateList(
                    arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                    intArrayOf(p.cyan, p.cardAlt),
                )
                val txtCsl = android.content.res.ColorStateList(
                    arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                    intArrayOf(Color.WHITE, p.text),
                )
                subGroup.addView(Chip(context).apply {
                    text = if (sc == "ALL") "All Sub-Cats" else sc
                    isCheckable = true
                    isChecked = selectedSubCat == sc
                    setTextColor(txtCsl)
                    chipBackgroundColor = csl
                    setOnClickListener {
                        selectedSubCat = sc
                        renderDocFoldersOnly(col, docsListSlotIndex = col.childCount - 1)
                    }
                })
            }
            subScroll.addView(subGroup)
            col.addView(subScroll)
        }

        // Documents Container
        val docsContainer = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        col.addView(docsContainer)
        renderDocFolders(docsContainer)

        scroll.addView(col)
        return scroll
    }

    private fun renderDocFoldersOnly(parentCol: LinearLayout, docsListSlotIndex: Int) {
        val holder = parentCol.getChildAt(docsListSlotIndex) as? LinearLayout ?: return
        renderDocFolders(holder)
    }

    private fun renderDocFolders(container: LinearLayout) {
        container.removeAllViews()
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val q = searchQuery.trim().lowercase()

        var filtered = docs.filter { doc ->
            val cat = doc.optString("category", "General")
            val sub = doc.optString("sub_category", "")
            val catMatch = selectedCat == "ALL" || cat.equals(selectedCat, ignoreCase = true)
            val subMatch = selectedSubCat == "ALL" || sub.equals(selectedSubCat, ignoreCase = true)
            val qMatch = q.isEmpty() ||
                doc.optString("title").lowercase().contains(q) ||
                doc.optString("doc_uid").lowercase().contains(q) ||
                sub.lowercase().contains(q) ||
                cat.lowercase().contains(q)
            catMatch && subMatch && qMatch
        }
        filtered = when (sortMode) {
            1 -> filtered.sortedBy { it.optString("title").lowercase() }
            2 -> filtered.sortedBy { it.optString("category").lowercase() }
            3 -> filtered.sortedByDescending { it.optInt("size_bytes", 0) }
            else -> filtered
        }

        val locks = cache.getCustomFolders(userIdKey())
        val grouped = linkedMapOf<String, MutableList<JSONObject>>()
        if (selectedCat == "ALL" && q.isEmpty()) {
            allKnownFolders().forEach { grouped[it] = mutableListOf() }
        }
        for (doc in filtered) {
            val cat = doc.optString("category", "General").ifBlank { "General" }
            grouped.getOrPut(cat) { mutableListOf() }.add(doc)
        }

        if (grouped.isEmpty() || (filtered.isEmpty() && q.isNotEmpty())) {
            container.addView(UiKit.card(context, p, 14).apply {
                addView(TextView(context).apply {
                    text = "No documents match your filter yet.\nTap ↑ File, 📷 Camera, or 🖼 Photo to upload securely."
                    setTextColor(p.muted)
                    gravity = Gravity.CENTER
                    setPadding(d(20), d(24), d(20), d(24))
                })
            })
            return
        }

        for ((folder, items) in grouped) {
            if (selectedCat != "ALL" && !folder.equals(selectedCat, ignoreCase = true)) continue
            val isLocked = (locks[folder] == true) && !unlockedFolders.contains(folder)
            val isExpanded = q.isNotEmpty() || expandedFolders.contains(folder)

            val folderCard = UiKit.card(context, p, 14).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(10) }
            }
            val fCol = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }

            val hdr = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setBackgroundColor(p.cardAlt)
                setPadding(d(14), d(12), d(14), d(12))
                setOnClickListener {
                    if (isLocked) {
                        promptUnlockFolder(folder, container)
                    } else {
                        if (expandedFolders.contains(folder)) expandedFolders.remove(folder) else expandedFolders.add(folder)
                        renderDocFolders(container)
                    }
                }
            }
            val arrow = if (isLocked) "🔒" else if (isExpanded) "▾" else "▸"
            hdr.addView(TextView(context).apply {
                text = "$arrow  📁 $folder"
                textSize = 14.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.text)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            hdr.addView(UiKit.badge(context, "${items.size} file${if (items.size == 1) "" else "s"}", p.cyan, p))
            fCol.addView(hdr)

            if (isExpanded && !isLocked) {
                if (items.isEmpty()) {
                    fCol.addView(TextView(context).apply {
                        text = "Empty folder — upload or move documents into '$folder'"
                        textSize = 12f
                        setTextColor(p.muted)
                        setPadding(d(14), d(12), d(14), d(12))
                    })
                } else {
                    for (doc in items) {
                        fCol.addView(buildDocItemView(doc, container))
                    }
                }
            }
            folderCard.addView(fCol)
            container.addView(folderCard)
        }
    }

    private fun buildDocItemView(doc: JSONObject, folderContainer: LinearLayout): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val uid = doc.optString("doc_uid")
        val title = doc.optString("title", uid)
        val ext = doc.optString("ext", "").uppercase()
        val kb = (doc.optInt("size_bytes", 0) / 1024).coerceAtLeast(1)
        val ver = doc.optInt("version_num", 1)
        val sub = doc.optString("sub_category")
        val exp = doc.optString("expiry_date")
        val cached = cache.hasDocCached(uid)

        val itemBox = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(12))
            background = UiKit.roundedBg(p.card, p.border, 0, 1, context)
        }

        val top = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val infoCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            addView(TextView(context).apply {
                text = "$title  (v$ver)"
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.text)
            })
            val metaParts = mutableListOf("$ext • ${kb} KB")
            if (sub.isNotBlank()) metaParts.add(sub)
            if (exp.isNotBlank()) metaParts.add("Exp: $exp")
            addView(TextView(context).apply {
                text = metaParts.joinToString("  •  ")
                textSize = 11.5f
                setTextColor(p.muted)
                setPadding(0, d(2), 0, 0)
            })
        }
        top.addView(infoCol)
        top.addView(UiKit.badge(context, if (cached) "Offline ✓" else "Cloud", if (cached) p.emerald else p.indigo, p))
        itemBox.addView(top)

        // Balanced 2-Row Action Pills (generous tap targets, zero text clipping)
        val actRow1 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, d(10), 0, 0)
        }
        listOf(
            Triple("View", p.cyan) { openDocViewer(doc) },
            Triple("Edit Studio", p.indigo) { jumpToStudio(doc) },
            Triple("Details", p.cardAlt) { openEditDocDialog(doc) },
        ).forEachIndexed { idx, (label, bg, fn) ->
            val fg = if (bg == p.cardAlt) p.text else Color.WHITE
            actRow1.addView(UiKit.pillBtn(context, label, bg, fg, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx < 2) rightMargin = d(6)
                }
                setOnClickListener { fn() }
            })
        }
        val actRow2 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, d(6), 0, 0)
        }
        listOf(
            Triple("Download", p.emerald) { saveDocToDevice(doc) },
            Triple("Delete", p.rose) { confirmDeleteDoc(doc, folderContainer) },
        ).forEachIndexed { idx, (label, bg, fn) ->
            actRow2.addView(UiKit.pillBtn(context, label, bg, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx == 0) rightMargin = d(6)
                }
                setOnClickListener { fn() }
            })
        }
        itemBox.addView(actRow1)
        itemBox.addView(actRow2)
        return itemBox
    }

    private fun openNewFolderDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (nameTil, nameEd) = UiKit.inputBox(context, p, "Category Name (e.g. Property, Tax)")
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Optional Local Folder Lock Password", password = true)
        box.addView(nameTil)
        box.addView(pwTil)

        MaterialAlertDialogBuilder(context)
            .setTitle("Add Category")
            .setView(box)
            .setPositiveButton("Create") { _, _ ->
                val fn = nameEd.text?.toString()?.trim().orEmpty()
                if (fn.isEmpty()) return@setPositiveButton
                val pw = pwEd.text?.toString()
                scope.launch {
                    try {
                        val (cats, subs) = withContext(Dispatchers.IO) { api.addCustomerCategory(fn) }
                        if (cats.isNotEmpty()) categories = cats
                        if (subs.isNotEmpty()) subCategories = subs
                        cache.saveJsonArray("categories_all", JSONArray(categories))
                        if (!pw.isNullOrBlank()) cache.addCustomFolder(userIdKey(), fn, pw)
                        expandedFolders.add(fn)
                        unlockedFolders.add(fn)
                        renderCurrentTab()
                        toast("Category '$fn' added")
                    } catch (ex: Exception) {
                        toast("Category error: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openDeleteCategoryDialog() {
        val deletable = categories.filter { !it.equals("General", ignoreCase = true) }
        if (deletable.isEmpty()) {
            toast("Only custom categories can be deleted ('General' is protected).")
            return
        }
        val arr = deletable.toTypedArray()
        MaterialAlertDialogBuilder(context)
            .setTitle("Delete Category (Docs move to General)")
            .setItems(arr) { _, idx ->
                val target = arr[idx]
                MaterialAlertDialogBuilder(context)
                    .setTitle("Delete '$target'?")
                    .setMessage("Any documents inside '$target' will move safely to 'General'.")
                    .setPositiveButton("Delete") { _, _ ->
                        scope.launch {
                            try {
                                val (cats, subs) = withContext(Dispatchers.IO) { api.deleteCustomerCategory(target) }
                                if (cats.isNotEmpty()) categories = cats
                                subCategories = subs
                                if (selectedCat.equals(target, ignoreCase = true)) {
                                    selectedCat = "ALL"
                                    selectedSubCat = "ALL"
                                }
                                cache.saveJsonArray("categories_all", JSONArray(categories))
                                toast("Deleted category '$target'")
                                refreshAll(showToast = false, force = true)
                            } catch (ex: Exception) {
                                toast("Delete failed: ${ex.message}")
                            }
                        }
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun promptUnlockFolder(folder: String, container: LinearLayout) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Folder Password for $folder", password = true)
        box.addView(pwTil)
        MaterialAlertDialogBuilder(context)
            .setTitle("🔒 Unlock Folder")
            .setView(box)
            .setPositiveButton("Unlock") { _, _ ->
                if (cache.verifyFolderPassword(userIdKey(), folder, pwEd.text?.toString().orEmpty())) {
                    unlockedFolders.add(folder)
                    expandedFolders.add(folder)
                    renderDocFolders(container)
                } else {
                    toast("Incorrect folder password")
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openUploadConfirmDialog(filename: String, bytes: ByteArray) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val defaultTitle = filename.substringBeforeLast(".").ifBlank { "Document" }
        val (tTil, tEd) = UiKit.inputBox(context, p, "Document Title", defaultTitle)
        col.addView(tTil)

        val folders = allKnownFolders()
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        col.addView(catSpin)

        val subSpin = Spinner(context).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        var activeSubOpts = listOf("— Sub-Category (optional) —")
        fun syncUploadSubSpin() {
            val chosen = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            val subs = subCatsFor(chosen)
            activeSubOpts = listOf(if (subs.isEmpty()) "— No Sub-Categories —" else "— Sub-Category (optional) —") + subs
            subSpin.adapter = UiKit.spinnerAdapter(context, p, activeSubOpts)
        }
        catSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncUploadSubSpin()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncUploadSubSpin()
        col.addView(subSpin)

        val (iTil, iEd) = UiKit.inputBox(context, p, "Issue Date (YYYY-MM-DD)")
        val (eTil, eEd) = UiKit.inputBox(context, p, "Expiry Date (YYYY-MM-DD)")
        iEd.setOnClickListener { showDatePicker(iEd) }
        eEd.setOnClickListener { showDatePicker(eEd) }
        col.addView(iTil)
        col.addView(eTil)

        MaterialAlertDialogBuilder(context)
            .setTitle("Encrypt & Upload (${(bytes.size / 1024).coerceAtLeast(1)} KB)")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Upload") { _, _ ->
                val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                val subCat = if (subSpin.selectedItemPosition > 0) activeSubOpts.getOrElse(subSpin.selectedItemPosition) { "" } else ""
                val docTitle = tEd.text?.toString()?.trim().orEmpty().ifBlank { defaultTitle }
                toast("Encrypting & uploading...")
                scope.launch {
                    try {
                        val doc = withContext(Dispatchers.IO) {
                            val dObj = api.uploadDocument(
                                filename = filename,
                                title = docTitle,
                                category = cat,
                                bytes = bytes,
                                subCategory = subCat,
                                issueDate = iEd.text?.toString()?.trim().orEmpty(),
                                expiryDate = eEd.text?.toString()?.trim().orEmpty(),
                            )
                            cache.putDoc(dObj.getString("doc_uid"), bytes)
                            dObj
                        }
                        expandedFolders.add(cat)
                        toast("Uploaded: ${doc.optString("title")}")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Upload failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openEditDocDialog(doc: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (tTil, tEd) = UiKit.inputBox(context, p, "Document Title", doc.optString("title"))
        col.addView(tTil)
        val folders = allKnownFolders()
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            val idx = folders.indexOfFirst { it.equals(doc.optString("category"), ignoreCase = true) }
            if (idx >= 0) setSelection(idx)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        col.addView(catSpin)

        val subSpin = Spinner(context).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val curSub = doc.optString("sub_category")
        var subOpts = listOf("— Optional —")
        fun syncEditSubs(initial: Boolean = false) {
            val chosen = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            val list = subCatsFor(chosen).toMutableList()
            if (initial && curSub.isNotBlank() && list.none { it.equals(curSub, ignoreCase = true) }) {
                list.add(curSub)
            }
            subOpts = listOf("— Optional —") + list
            subSpin.adapter = UiKit.spinnerAdapter(context, p, subOpts)
            if (initial && curSub.isNotBlank()) {
                val si = subOpts.indexOfFirst { it.equals(curSub, ignoreCase = true) }
                if (si > 0) subSpin.setSelection(si)
            }
        }
        catSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncEditSubs(false)
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncEditSubs(true)
        col.addView(subSpin)

        val (iTil, iEd) = UiKit.inputBox(context, p, "Issue Date (YYYY-MM-DD)", doc.optString("issue_date"))
        val (eTil, eEd) = UiKit.inputBox(context, p, "Expiry Date (YYYY-MM-DD)", doc.optString("expiry_date"))
        iEd.setOnClickListener { showDatePicker(iEd) }
        eEd.setOnClickListener { showDatePicker(eEd) }
        col.addView(iTil)
        col.addView(eTil)

        MaterialAlertDialogBuilder(context)
            .setTitle("Edit Metadata")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Save") { _, _ ->
                val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                val subCat = if (subSpin.selectedItemPosition > 0) subOpts.getOrElse(subSpin.selectedItemPosition) { "" } else ""
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            api.updateDocumentMeta(
                                doc.getString("doc_uid"),
                                title = tEd.text?.toString()?.trim().orEmpty(),
                                category = cat,
                                subCategory = subCat,
                                issueDate = iEd.text?.toString()?.trim().orEmpty(),
                                expiryDate = eEd.text?.toString()?.trim().orEmpty(),
                            )
                        }
                        toast("Document updated")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Update failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openDocViewer(doc: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val uid = doc.getString("doc_uid")
        val ext = doc.optString("ext", "").lowercase()
        val isPdf = ext == ".pdf"
        val isTxt = ext == ".txt"
        var page = 1

        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.bg)
            setPadding(d(10), d(10), d(10), d(10))
        }
        val statusLbl = TextView(context).apply {
            text = "Loading preview..."
            setTextColor(p.cyan)
            gravity = Gravity.CENTER
            setPadding(0, d(6), 0, d(6))
        }
        box.addView(statusLbl)

        val zoomView = UiKit.PinchZoomImageView(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(420))
        }
        val txtView = TextView(context).apply {
            setTextColor(p.text)
            textSize = 13f
            visibility = View.GONE
            setPadding(d(12), d(12), d(12), d(12))
        }
        box.addView(zoomView)
        box.addView(ScrollView(context).apply { addView(txtView) })

        val pageBar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            visibility = if (isPdf) View.VISIBLE else View.GONE
            setPadding(0, d(8), 0, 0)
        }
        val prevBtn = UiKit.pillBtn(context, "◀ Prev", p.cardAlt, p.text, compact = true)
        val pageLbl = TextView(context).apply {
            text = "  Page 1  "
            setTextColor(p.text)
            typeface = Typeface.DEFAULT_BOLD
        }
        val nextBtn = UiKit.pillBtn(context, "Next ▶", p.cardAlt, p.text, compact = true)
        pageBar.addView(prevBtn)
        pageBar.addView(pageLbl)
        pageBar.addView(nextBtn)
        box.addView(pageBar)

        fun loadPage(pg: Int) {
            statusLbl.text = if (isPdf) "Rendering PDF Page $pg..." else "Loading from Vault..."
            scope.launch {
                try {
                    if (isTxt) {
                        val raw = withContext(Dispatchers.IO) { cache.getDocOrFetch(uid, api) }
                        zoomView.visibility = View.GONE
                        txtView.visibility = View.VISIBLE
                        txtView.text = raw.toString(Charsets.UTF_8)
                        statusLbl.text = "${doc.optString("title")} (TXT)"
                    } else {
                        val imgBytes = withContext(Dispatchers.IO) {
                            if (isPdf) cache.getPreviewOrFetch(uid, pg, api)
                            else {
                                cache.getDocOrNull(uid) ?: run {
                                    val fetched = api.downloadPreviewImageBytes(uid, 1)
                                    cache.putDoc(uid, fetched)
                                    fetched
                                }
                            }
                        }
                        val bmp = withContext(Dispatchers.Default) {
                            decodeSampledBitmap(imgBytes, 1400)
                        } ?: run {
                            val prevBytes = withContext(Dispatchers.IO) { cache.getPreviewOrFetch(uid, pg, api) }
                            withContext(Dispatchers.Default) { decodeSampledBitmap(prevBytes, 1400) }
                        } ?: throw IllegalStateException("Could not decode image preview")
                        zoomView.setBitmap(bmp)
                        statusLbl.text = "Pinch to Zoom • Double-tap to Reset"
                        pageLbl.text = "  Page $pg  "
                    }
                } catch (ex: Exception) {
                    statusLbl.text = "Preview error: ${ex.message}"
                }
            }
        }

        prevBtn.setOnClickListener {
            if (page > 1) { page--; loadPage(page) }
        }
        nextBtn.setOnClickListener {
            page++; loadPage(page)
        }
        loadPage(1)

        MaterialAlertDialogBuilder(context)
            .setTitle(doc.optString("title", uid))
            .setView(box)
            .setNeutralButton("Open External / Share") { _, _ -> shareDocExternal(doc) }
            .setPositiveButton("Open in Studio") { _, _ -> jumpToStudio(doc) }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun shareDocExternal(doc: JSONObject) {
        val uid = doc.getString("doc_uid")
        val orig = doc.optString("original_name", "$uid${doc.optString("ext")}").ifBlank { "$uid.pdf" }
        scope.launch {
            try {
                val bytes = withContext(Dispatchers.IO) { cache.getDocOrFetch(uid, api) }
                val tmp = File(context.cacheDir, orig).apply { writeBytes(bytes) }
                val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", tmp)
                val mime = MimeTypeMap.getSingleton()
                    .getMimeTypeFromExtension(orig.substringAfterLast(".", "").lowercase())
                    ?: "*/*"
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, mime)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                context.startActivity(Intent.createChooser(intent, "Open $orig"))
            } catch (ex: Exception) {
                toast("Open failed: ${ex.message}")
            }
        }
    }

    private fun saveDocToDevice(doc: JSONObject) {
        val uid = doc.getString("doc_uid")
        val orig = doc.optString("original_name", "$uid${doc.optString("ext")}").ifBlank { "$uid.bin" }
        scope.launch {
            try {
                val bytes = withContext(Dispatchers.IO) { cache.getDocOrFetch(uid, api) }
                val msg = saveBytesToDownloads(orig, bytes)
                toast(msg)
            } catch (ex: Exception) {
                toast("Download failed: ${ex.message}")
            }
        }
    }

    private fun saveBytesToDownloads(filename: String, bytes: ByteArray): String {
        val ext = filename.substringAfterLast(".", "").lowercase()
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "application/octet-stream"
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val cv = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
                put(MediaStore.MediaColumns.MIME_TYPE, mime)
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv)
                ?: throw IllegalStateException("Cannot create Downloads entry")
            context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
            "Saved to Downloads/$filename"
        } else {
            val out = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), filename)
            out.writeBytes(bytes)
            "Saved: ${out.absolutePath}"
        }
    }

    private fun confirmDeleteDoc(doc: JSONObject, container: LinearLayout) {
        MaterialAlertDialogBuilder(context)
            .setTitle("Delete Document?")
            .setMessage("Permanently remove '${doc.optString("title")}' from Vault?")
            .setPositiveButton("Delete") { _, _ ->
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) { api.deleteDocument(doc.getString("doc_uid")) }
                        toast("Document deleted")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Delete failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 2: 3D ID CARD, PROFILE PHOTO & SECURITY
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildCardTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        val cardView = UiKit.Cr80IdCardView(context).apply {
            customer = this@CustomerVaultPresenter.customer
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        col.addView(cardView)

        // Card Actions
        val cActs = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(14) }
        }
        cActs.addView(UiKit.pillBtn(context, "🔄 Flip Card", p.indigo, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { cardView.flip() }
        })
        cActs.addView(UiKit.pillBtn(context, "📷 Photo", p.cyan, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener {
                requestGalleryPick { _, bytes ->
                    uploadIdCardPhoto(bytes, cardView)
                }
            }
        })
        cActs.addView(UiKit.pillBtn(context, "⬇ Save PNG", p.emerald, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                val bmp = cardView.exportHighResPng()
                val bos = ByteArrayOutputStream()
                bmp.compress(Bitmap.CompressFormat.PNG, 100, bos)
                val msg = saveBytesToDownloads("${customer.optString("user_id", "ID")}_Card.png", bos.toByteArray())
                toast(msg)
            }
        })
        col.addView(cActs)

        // Profile Details Card
        val profCard = UiKit.card(context, p, 16).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(14) }
        }
        val pCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        pCol.addView(TextView(context).apply {
            text = "Member Profile"
            textSize = 15.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(8))
        })
        val details = mutableListOf(
            "Username (Locked • ADMIN-2 Only)" to customer.optString("user_id", "—"),
            "Full Name (Constant)" to customer.optString("full_name", "—"),
            "Mobile (Constant)" to customer.optString("phone", "—").ifBlank { "—" },
            "DOB (Constant)" to customer.optString("dob", "—").ifBlank { "—" },
            "Address (Constant)" to customer.optString("address", "—").ifBlank { "—" },
            "Email" to customer.optString("email", "—").ifBlank { "—" },
            "Blood Group" to customer.optString("blood_group", "—").ifBlank { "—" },
        )
        val cfArr = customer.optJSONArray("custom_fields") ?: JSONArray()
        for (i in 0 until cfArr.length()) {
            val cf = cfArr.optJSONObject(i) ?: continue
            val k = cf.optString("key")
            if (k.isNotBlank()) details.add(k to cf.optString("value", "—").ifBlank { "—" })
        }
        for ((k, v) in details) {
            pCol.addView(TextView(context).apply {
                text = "$k:  $v"
                textSize = 13.5f
                setTextColor(p.muted)
                setPadding(0, d(3), 0, d(3))
            })
        }
        pCol.addView(UiKit.pillBtn(context, "Edit Profile & Custom Fields", p.indigo, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(10) }
            setOnClickListener { openEditProfileDialog() }
        })
        pCol.addView(UiKit.pillBtn(context, "Change Account Password", p.cardAlt, p.cyan, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(8) }
            setOnClickListener { openChangePasswordDialog() }
        })
        val st = cache.getBackupStats()
        val cachedMine = docs.count { cache.hasDocCached(it.optString("doc_uid")) }
        pCol.addView(TextView(context).apply {
            text = "Local Backup: $cachedMine/${docs.size} files offline (${"%.2f".format(st.totalBytes / (1024.0 * 1024.0))} MB total cached)"
            textSize = 12f
            setTextColor(p.emerald)
            setPadding(0, d(10), 0, d(4))
        })
        pCol.addView(UiKit.pillBtn(context, "Save Offline Local Backup (.zip)", p.emerald, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
            setOnClickListener {
                scope.launch {
                    try {
                        val msg = withContext(Dispatchers.IO) { cache.exportFullBackupZip(context) }
                        toast(msg)
                    } catch (ex: Exception) {
                        toast("Backup export failed: ${ex.message}")
                    }
                }
            }
        })
        profCard.addView(pCol)
        col.addView(profCard)

        // Activity Log Card
        val actCard = UiKit.card(context, p, 16)
        val aCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        aCol.addView(TextView(context).apply {
            text = "Recent Vault Activity"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(6))
        })
        if (recentActivity.isEmpty()) {
            aCol.addView(TextView(context).apply { text = "No recent activity logged."; setTextColor(p.muted) })
        } else {
            for (log in recentActivity.take(8)) {
                aCol.addView(TextView(context).apply {
                    text = "• ${log.optString("action")} — ${log.optString("detail")} (${log.optString("created_at").take(16)})"
                    textSize = 12f
                    setTextColor(p.muted)
                    setPadding(0, d(3), 0, d(3))
                })
            }
        }
        actCard.addView(aCol)
        col.addView(actCard)

        scroll.addView(col)
        return scroll
    }

    private fun decodeSampledBitmap(bytes: ByteArray, maxDim: Int = 1280): Bitmap? {
        if (bytes.isEmpty()) return null
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        var sample = 1
        while (bounds.outWidth / sample > maxDim * 2 || bounds.outHeight / sample > maxDim * 2) {
            sample *= 2
        }
        val opts = BitmapFactory.Options().apply { inSampleSize = sample }
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts)
    }

    private fun uploadIdCardPhoto(bytes: ByteArray, cardView: UiKit.Cr80IdCardView) {
        scope.launch {
            try {
                val dataUrl = withContext(Dispatchers.Default) {
                    val bmp = decodeSampledBitmap(bytes, 480) ?: return@withContext null
                    val scaled = Bitmap.createScaledBitmap(bmp, 320, (320f * bmp.height / bmp.width.coerceAtLeast(1)).toInt().coerceAtLeast(120), true)
                    val bos = ByteArrayOutputStream()
                    scaled.compress(Bitmap.CompressFormat.JPEG, 86, bos)
                    "data:image/jpeg;base64," + Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP)
                } ?: return@launch
                withContext(Dispatchers.IO) { api.uploadPhoto(dataUrl) }
                customer.put("photo_base64", dataUrl)
                cache.updateSessionUser(customer)
                cache.saveCustomerProfile(userIdKey(), customer)
                cardView.customer = customer
                toast("ID Card photo updated!")
            } catch (ex: Exception) {
                toast("Photo upload failed: ${ex.message}")
            }
        }
    }

    private fun openEditProfileDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(8))
        }
        val (uTil, uEd) = UiKit.inputBox(context, p, "Username (Locked • ADMIN-2 Only)", customer.optString("user_id"))
        uEd.isEnabled = false
        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name * (Constant)", customer.optString("full_name"))
        val (phTil, phEd) = UiKit.inputBox(context, p, "Mobile Number (Constant)", customer.optString("phone"))
        val (dbTil, dbEd) = UiKit.inputBox(context, p, "DOB YYYY-MM-DD (Constant)", customer.optString("dob"))
        dbEd.setOnClickListener { showDatePicker(dbEd) }
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address (Constant)", customer.optString("address"))
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email", customer.optString("email"))
        val (bgTil, bgEd) = UiKit.inputBox(context, p, "Blood Group", customer.optString("blood_group"))
        listOf(uTil, nTil, phTil, dbTil, adTil, emTil, bgTil).forEach { col.addView(it) }

        col.addView(TextView(context).apply {
            text = "Custom Profile Fields (Name, DOB, Address, Mobile & Photo cannot be deleted)"
            textSize = 12f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.cyan)
            setPadding(0, d(6), 0, d(6))
        })

        val cfListLayout = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val cfEntries = mutableListOf<Triple<View, android.widget.EditText, android.widget.EditText>>()

        fun addCustomFieldRow(kVal: String = "", vVal: String = "") {
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                background = UiKit.roundedBg(p.cardAlt, p.border, 12, 1, context)
                setPadding(d(10), d(8), d(10), d(8))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            val (kTil, kEd) = UiKit.inputBox(context, p, "Field Name (e.g. Father Name)", kVal)
            val (vTil, vEd) = UiKit.inputBox(context, p, "Value", vVal)
            val delBtn = UiKit.pillBtn(context, "Delete Field", p.rose, Color.WHITE, compact = true)
            row.addView(kTil); row.addView(vTil); row.addView(delBtn)
            val triple = Triple(row as View, kEd as android.widget.EditText, vEd as android.widget.EditText)
            delBtn.setOnClickListener {
                cfEntries.remove(triple)
                cfListLayout.removeView(row)
            }
            cfEntries.add(triple)
            cfListLayout.addView(row)
        }

        val existingCf = customer.optJSONArray("custom_fields") ?: JSONArray()
        for (i in 0 until existingCf.length()) {
            val obj = existingCf.optJSONObject(i) ?: continue
            if (obj.optString("key").isNotBlank()) {
                addCustomFieldRow(obj.optString("key"), obj.optString("value"))
            }
        }
        col.addView(cfListLayout)
        col.addView(UiKit.pillBtn(context, "+ Add Custom Field", p.emerald, Color.WHITE, compact = true).apply {
            setOnClickListener { addCustomFieldRow() }
        })

        MaterialAlertDialogBuilder(context)
            .setTitle("Edit Profile & Custom Fields")
            .setView(ScrollView(context).apply { addView(col) })
            .setPositiveButton("Save Profile") { _, _ ->
                val cfArr = JSONArray()
                for ((_, kEd, vEd) in cfEntries) {
                    val k = kEd.text?.toString()?.trim().orEmpty()
                    if (k.isNotEmpty()) {
                        cfArr.put(JSONObject().put("key", k).put("value", vEd.text?.toString()?.trim().orEmpty()))
                    }
                }
                scope.launch {
                    try {
                        val updated = withContext(Dispatchers.IO) {
                            api.updateMyProfile(
                                fullName = nEd.text?.toString().orEmpty(),
                                phone = phEd.text?.toString().orEmpty(),
                                email = emEd.text?.toString().orEmpty(),
                                address = adEd.text?.toString().orEmpty(),
                                dob = dbEd.text?.toString().orEmpty(),
                                bloodGroup = bgEd.text?.toString().orEmpty(),
                                customFields = cfArr,
                            )
                        }
                        customer = updated
                        cache.updateSessionUser(updated)
                        cache.saveCustomerProfile(userIdKey(), updated)
                        toast("Profile saved & encrypted!")
                        renderCurrentTab()
                    } catch (ex: Exception) {
                        toast("Profile error: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun openChangePasswordDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (cTil, cEd) = UiKit.inputBox(context, p, "Current Password", password = true)
        val (nTil, nEd) = UiKit.inputBox(context, p, "New Password (min 8 chars)", password = true)
        col.addView(cTil)
        col.addView(nTil)
        MaterialAlertDialogBuilder(context)
            .setTitle("Security — Change Password")
            .setView(col)
            .setPositiveButton("Update") { _, _ ->
                scope.launch {
                    try {
                        val newTok = withContext(Dispatchers.IO) {
                            api.changePassword(cEd.text?.toString().orEmpty(), nEd.text?.toString().orEmpty())
                        }
                        if (!newTok.isNullOrBlank()) {
                            cache.updateSessionToken(newTok)
                        }
                        toast("Password changed & old sessions signed out!")
                    } catch (ex: Exception) {
                        toast("Error: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 3: DOCUMENT STUDIO (Live Preview, Crop Touch Box, Rotate, Filters, KB)
    // ══════════════════════════════════════════════════════════════════════════

    private fun jumpToStudio(doc: JSONObject) {
        studioSelectedDocUid = doc.optString("doc_uid")
        currentTab = 2
        bottomNav.selectedItemId = 2
        renderCurrentTab()
    }

    private fun loadStudioPreviewBitmap(docUid: String) {
        scope.launch {
            try {
                val imgBytes = withContext(Dispatchers.IO) {
                    val doc = docs.firstOrNull { it.optString("doc_uid") == docUid }
                    val isPdf = doc?.optString("ext")?.equals(".pdf", ignoreCase = true) == true
                    if (isPdf) cache.getPreviewOrFetch(docUid, 1, api)
                    else cache.getDocOrNull(docUid) ?: run {
                        val fetched = api.downloadPreviewImageBytes(docUid, 1)
                        cache.putDoc(docUid, fetched)
                        fetched
                    }
                }
                studioBitmap = withContext(Dispatchers.Default) { decodeSampledBitmap(imgBytes, 1080) } ?: run {
                    val prevBytes = withContext(Dispatchers.IO) { cache.getPreviewOrFetch(docUid, 1, api) }
                    withContext(Dispatchers.Default) { decodeSampledBitmap(prevBytes, 1080) }
                }
                studioCropView?.setBitmap(studioBitmap)
            } catch (ex: Exception) {
                toast("Studio load error: ${ex.message}")
            }
        }
    }

    private fun buildStudioTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        val editableDocs = docs.filter { !it.optString("ext").equals(".txt", ignoreCase = true) }
        if (editableDocs.isEmpty()) {
            col.addView(UiKit.card(context, p, 16).apply {
                addView(TextView(context).apply {
                    text = "Upload an Image or PDF in Vault first to edit, crop, enhance, convert, or resize it in Document Studio."
                    setTextColor(p.muted)
                    gravity = Gravity.CENTER
                    setPadding(d(20), d(28), d(20), d(28))
                })
            })
            scroll.addView(col)
            return scroll
        }

        if (studioSelectedDocUid == null || editableDocs.none { it.optString("doc_uid") == studioSelectedDocUid }) {
            studioSelectedDocUid = editableDocs.first().optString("doc_uid")
        }

        // Document Selector
        val docNames = editableDocs.map { "${it.optString("title")} (v${it.optInt("version_num", 1)})" }
        val selIdx = editableDocs.indexOfFirst { it.optString("doc_uid") == studioSelectedDocUid }.coerceAtLeast(0)
        val docSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, docNames)
            setSelection(selIdx, false)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                    val uid = editableDocs[pos].optString("doc_uid")
                    if (studioSelectedDocUid != uid) {
                        studioSelectedDocUid = uid
                        loadStudioPreviewBitmap(uid)
                    }
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        col.addView(UiKit.card(context, p, 12).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
            addView(docSpin)
        })

        // Interactive Crop + Live Filter Preview Canvas
        val cropView = UiKit.CropPreviewView(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(260))
        }
        studioCropView = cropView
        val canvasCard = UiKit.card(context, p, 16).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
            addView(cropView)
        }
        col.addView(canvasCard)
        studioSelectedDocUid?.let { loadStudioPreviewBitmap(it) }

        // Crop Quick Buttons
        val cropBtns = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        cropBtns.addView(UiKit.pillBtn(context, "Reset Crop", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { cropView.resetCrop() }
        })
        cropBtns.addView(UiKit.pillBtn(context, "ID Ratio (CR80)", p.cardAlt, p.cyan, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { cropView.applyIdAspectCrop() }
        })
        col.addView(cropBtns)

        // Controls Card
        val ctrlCard = UiKit.card(context, p, 16)
        val cCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(14), d(14), d(14))
        }

        // Output Format Chips
        var chosenFmt = "jpg"
        cCol.addView(TextView(context).apply {
            text = "Output Format"
            setTextColor(p.muted)
            textSize = 12f
        })
        val fmtGroup = ChipGroup(context).apply { isSingleSelection = true }
        for (fmt in listOf("jpg", "png", "pdf")) {
            val csl = android.content.res.ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(p.cyan, p.cardAlt),
            )
            val txtCsl = android.content.res.ColorStateList(
                arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(Color.WHITE, p.text),
            )
            val ch = Chip(context).apply {
                text = fmt.uppercase()
                isCheckable = true
                isChecked = fmt == chosenFmt
                setTextColor(txtCsl)
                chipBackgroundColor = csl
                setOnClickListener { chosenFmt = fmt }
            }
            fmtGroup.addView(ch)
        }
        cCol.addView(fmtGroup)

        // Rotation Quick + Fine Slider
        var rotDeg = 0
        val rotLabel = TextView(context).apply {
            text = "Rotate: 0°"
            setTextColor(p.text)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(0, d(8), 0, d(4))
        }
        val rotSeek = SeekBar(context).apply {
            max = 360
            progress = 180
        }
        fun applyRot(deg: Int) {
            rotDeg = deg.coerceIn(-180, 180)
            rotLabel.text = "Rotate: ${rotDeg}°"
            cropView.rotateDeg = rotDeg.toFloat()
            cropView.invalidate()
        }
        rotSeek.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, prog: Int, fromUser: Boolean) {
                if (fromUser) applyRot(prog - 180)
            }
            override fun onStartTrackingTouch(sb: SeekBar?) {}
            override fun onStopTrackingTouch(sb: SeekBar?) {}
        })
        cCol.addView(rotLabel)
        cCol.addView(rotSeek)
        val rotQuick = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        for (delta in listOf(-90, 90, 180, 0)) {
            val lbl = if (delta == 0) "0°" else if (delta == 180) "180°" else if (delta < 0) "-90°" else "+90°"
            rotQuick.addView(UiKit.pillBtn(context, lbl, p.cardAlt, p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(4) }
                setOnClickListener {
                    val next = if (delta == 0) 0 else ((rotDeg + delta + 180) % 360) - 180
                    rotSeek.progress = next + 180
                    applyRot(next)
                }
            })
        }
        cCol.addView(rotQuick)

        // Enhancement SeekBars
        var br = 1.0; var ct = 1.0; var sat = 1.0; var sh = 1.0; var sm = 0.0
        fun addSlider(name: String, maxVal: Int, initVal: Int, fmtVal: (Int) -> String, onChange: (Int) -> Unit) {
            val tv = TextView(context).apply {
                text = "$name: ${fmtVal(initVal)}"
                setTextColor(p.text)
                textSize = 12.5f
                setPadding(0, d(8), 0, d(2))
            }
            val sb = SeekBar(context).apply {
                max = maxVal
                progress = initVal
                setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                    override fun onProgressChanged(s: SeekBar?, prog: Int, fromUser: Boolean) {
                        tv.text = "$name: ${fmtVal(prog)}"
                        onChange(prog)
                    }
                    override fun onStartTrackingTouch(s: SeekBar?) {}
                    override fun onStopTrackingTouch(s: SeekBar?) {}
                })
            }
            cCol.addView(tv); cCol.addView(sb)
        }
        addSlider("Brightness", 150, 50, { "${it + 50}%" }) {
            br = (it + 50) / 100.0
            cropView.brightness = br.toFloat(); cropView.invalidate()
        }
        addSlider("Contrast", 150, 50, { "${it + 50}%" }) {
            ct = (it + 50) / 100.0
            cropView.contrast = ct.toFloat(); cropView.invalidate()
        }
        addSlider("Saturation", 200, 100, { "${it}%" }) {
            sat = it / 100.0
            cropView.saturation = sat.toFloat(); cropView.invalidate()
        }
        addSlider("Sharpness", 200, 100, { "${it}%" }) { sh = it / 100.0 }
        addSlider("Smooth / Denoise", 30, 0, { "%.1f".format(it / 10.0) }) { sm = it / 10.0 }

        var bw = false
        val bwSwitch = SwitchMaterial(context).apply {
            text = "Black & White Scan Mode"
            setTextColor(p.text)
            setPadding(0, d(8), 0, d(8))
            setOnCheckedChangeListener { _, checked ->
                bw = checked
                cropView.grayscale = checked
                cropView.invalidate()
            }
        }
        cCol.addView(bwSwitch)

        val (kbTil, kbEd) = UiKit.inputBox(context, p, "Target File Size (KB, optional)", numeric = true)
        cCol.addView(kbTil)
        val kbChips = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        for (preset in listOf(50, 100, 200, 500)) {
            kbChips.addView(UiKit.pillBtn(context, "${preset}KB", p.cardAlt, p.cyan, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(4) }
                setOnClickListener { kbEd.setText(preset.toString()) }
            })
        }
        cCol.addView(kbChips)

        val procProgress = ProgressBar(context).apply { visibility = View.GONE }
        val saveVerBtn = UiKit.pillBtn(context, "✨ Process & Save New Version (v2+)", p.emerald).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(12) }
        }
        saveVerBtn.setOnClickListener {
            val uid = studioSelectedDocUid ?: return@setOnClickListener
            val targetKb = kbEd.text?.toString()?.trim()?.toIntOrNull()
            saveVerBtn.isEnabled = false
            procProgress.visibility = View.VISIBLE
            scope.launch {
                try {
                    val newDoc = withContext(Dispatchers.IO) {
                        api.processStudioDocument(
                            docUid = uid,
                            format = chosenFmt,
                            rotateDeg = ((rotDeg % 360) + 360) % 360,
                            targetKb = targetKb,
                            cropPct = cropView.getCropPct(),
                            brightness = br,
                            contrast = ct,
                            saturation = sat,
                            sharpness = sh,
                            smooth = sm,
                            grayscale = bw,
                        )
                    }
                    studioSelectedDocUid = newDoc.optString("doc_uid")
                    toast("Saved ${newDoc.optString("title")}!")
                    refreshAll(showToast = false, force = true)
                } catch (ex: Exception) {
                    toast("Studio error: ${ex.message}")
                } finally {
                    saveVerBtn.isEnabled = true
                    procProgress.visibility = View.GONE
                }
            }
        }
        cCol.addView(procProgress)
        cCol.addView(saveVerBtn)

        ctrlCard.addView(cCol)
        col.addView(ctrlCard)
        scroll.addView(col)
        return scroll
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 4: BILLING LEDGER (Billed / Discount / Paid / Due + Tasks & Payments)
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildBillingTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        val r1 = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        r1.addView(UiKit.kpiTile(context, p, "Total Billed", "₹%.2f".format(ledger.optDouble("total_billed", 0.0)), p.cyan))
        r1.addView(UiKit.kpiTile(context, p, "Discount Given", "₹%.2f".format(ledger.optDouble("total_discount", 0.0)), p.indigo))
        col.addView(r1)

        val r2 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, 0, 0, d(12))
        }
        r2.addView(UiKit.kpiTile(context, p, "Total Paid", "₹%.2f".format(ledger.optDouble("total_paid", 0.0)), p.emerald))
        r2.addView(UiKit.kpiTile(context, p, "Balance Due", "₹%.2f".format(ledger.optDouble("total_due", 0.0)), p.rose))
        col.addView(r2)

        // Tasks Section
        val tCard = UiKit.card(context, p, 16).apply {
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
            text = "My Assigned Tasks"
            textSize = 15.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(8))
        })
        val tasksArr = ledger.optJSONArray("tasks") ?: JSONArray()
        if (tasksArr.length() == 0) {
            tCol.addView(TextView(context).apply { text = "No tasks assigned yet."; setTextColor(p.muted) })
        } else {
            for (i in 0 until tasksArr.length()) {
                val t = tasksArr.getJSONObject(i)
                val done = t.optString("status") == "completed"
                val row = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(0, d(6), 0, d(6))
                }
                val info = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    addView(TextView(context).apply {
                        text = t.optString("title")
                        setTextColor(p.text)
                        typeface = Typeface.DEFAULT_BOLD
                    })
                    addView(TextView(context).apply {
                        val amt = t.optDouble("total_payable", t.optDouble("amount", 0.0))
                        text = "Due: ${t.optString("due_date", "—").ifBlank { "—" }}  •  ₹%.2f".format(amt)
                        textSize = 12f
                        setTextColor(p.muted)
                    })
                }
                row.addView(info)
                row.addView(UiKit.badge(context, if (done) "DONE" else "PENDING", if (done) p.emerald else p.amber, p))
                tCol.addView(row)
            }
        }
        tCard.addView(tCol)
        col.addView(tCard)

        // Payments Section
        val payCard = UiKit.card(context, p, 16)
        val payCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        payCol.addView(TextView(context).apply {
            text = "Payment History"
            textSize = 15.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.text)
            setPadding(0, 0, 0, d(8))
        })
        val paysArr = ledger.optJSONArray("payments") ?: JSONArray()
        if (paysArr.length() == 0) {
            payCol.addView(TextView(context).apply { text = "No payments recorded yet."; setTextColor(p.muted) })
        } else {
            for (i in 0 until paysArr.length()) {
                val py = paysArr.getJSONObject(i)
                payCol.addView(TextView(context).apply {
                    val dt = py.optString("paid_date").ifBlank { py.optString("created_at").take(10) }
                    text = "₹%.2f  •  %s  (%s)".format(py.optDouble("amount", 0.0), py.optString("note", "Payment").ifBlank { "Payment" }, dt)
                    textSize = 13f
                    setTextColor(p.text)
                    setPadding(0, d(5), 0, d(5))
                })
            }
        }
        payCard.addView(payCol)
        col.addView(payCard)

        scroll.addView(col)
        return scroll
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

    private data class Quad<A, B, C, D>(val first: A, val second: B, val third: C, val fourth: D)
}
