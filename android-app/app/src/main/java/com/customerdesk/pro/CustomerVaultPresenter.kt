package com.customerdesk.pro

import android.app.DatePickerDialog
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.Base64
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.ViewGroup
import android.webkit.MimeTypeMap
import android.widget.AdapterView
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
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomnavigation.BottomNavigationView
import com.google.android.material.switchmaterial.SwitchMaterial
import eightbitlab.com.blurview.BlurTarget
import eightbitlab.com.blurview.BlurView
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale

/**
 * Customer Vault Workspace (v4.1)
 * - Sync-First High-FPS Vault (documents appear cleanly once cached & decoded locally)
 * - Hierarchical Categories -> Sub-Categories -> Files + Direct All-Files View (Grid / Tile / List)
 * - Custom Frosted Menus, Frosted Dialogs & Theme Color-Mix Touch Feedback everywhere
 * - 3D Swipe-to-Flip ID Card + Full Portrait Mode + Clean Member Profile
 * - Studio with Fast Picker, 4-Corner Perspective Straightening & Flexible Save
 * - Encrypted Notes & To-Do Checklist inside Billing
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
    private val requestMultiFilePick: ((onPicked: (List<Pair<String, ByteArray>>) -> Unit) -> Unit)? = null,
    private val requestMultiGalleryPick: ((onPicked: (List<Pair<String, ByteArray>>) -> Unit) -> Unit)? = null,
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
    private var workspaceItems: List<JSONObject> = emptyList()

    // Vault navigation & view state
    private var browseAllFiles = false // false = Folders hierarchy, true = All Files direct
    private var searchQuery = ""
    private var selectedCat = "ALL"
    private var selectedSubCat = "ALL"
    private var sortMode = 0 // 0=Newest, 1=Name, 2=Size
    private var viewMode: VaultDocAdapter.ViewMode = VaultDocAdapter.ViewMode.GRID
    private var serverFolderLocks: Set<Pair<String, String>> = emptySet()
    private var ownerUnlockedAll = false
    private val unlockedScopeTokens = mutableMapOf<Pair<String, String>, String>()

    private var vaultAdapter: VaultDocAdapter? = null
    private var vaultRecycler: RecyclerView? = null
    private var vaultFolderScroll: ScrollView? = null
    private var vaultFolderGrid: LinearLayout? = null
    private var vaultEmptyCard: View? = null
    private var vaultLockedCard: View? = null
    private var modeFoldersBtn: TextView? = null
    private var modeAllBtn: TextView? = null
    private var viewSwitchBtns: MutableMap<VaultDocAdapter.ViewMode, ImageView> = mutableMapOf()

    // Studio state
    private var studioSelectedDocUid: String? = null
    private var studioBitmap: Bitmap? = null
    private var studioCropView: UiKit.CropPreviewView? = null

    // Billing Notes / To-Do toggle
    private var billingWsTab = 0 // 0 = To-Do, 1 = Notes

    @Volatile
    private var backupJobActive = false

    private var chromeTopPx = 0
    private var chromeBottomPx = 0

    private lateinit var rootLayout: FrameLayout
    private lateinit var blurTarget: BlurTarget
    private lateinit var topBlurBar: BlurView
    private lateinit var bottomBlurBar: BlurView
    private lateinit var multiSelectBar: LinearLayout
    private lateinit var multiCountLabel: TextView
    private lateinit var circleTotalTv: TextView
    private lateinit var circleSyncedTv: TextView
    private lateinit var topProgressRing: UiKit.CircularProgressRingView
    private var transferRingGen = 0
    private lateinit var headerNameTv: TextView
    private lateinit var headerIdTv: TextView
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

        // Sleek Minimal Frosted Top Header (Logo + Name/ID + 2 Tiny Sync Circles + Theme + 3-Dots)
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
                rightMargin = d(6)
            }
            headerNameTv = TextView(context).apply {
                text = customer.optString("full_name", "My Vault")
                textSize = 15.5f
                typeface = UiKit.fontBold(context)
                setTextColor(p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            headerIdTv = TextView(context).apply {
                text = customer.optString("user_id", "")
                textSize = 11f
                setTextColor(p.cyan)
                typeface = UiKit.fontMono(context)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            addView(headerNameTv)
            addView(headerIdTv)
        }
        topBar.addView(logoIv)
        topBar.addView(titleCol)

        // Two clean circular sync counters: [Total] and [Locally Ready]
        circleTotalTv = TextView(context).apply {
            text = "0"
            textSize = 11f
            typeface = UiKit.fontMono(context)
            gravity = Gravity.CENTER
            setTextColor(p.text)
            background = UiKit.roundedBg(UiKit.mixColors(p.cardAlt, p.indigo, 0.22f, 200), p.border, 99, 1, context)
            layoutParams = LinearLayout.LayoutParams(d(30), d(30)).apply { rightMargin = d(5) }
            setOnClickListener { toast("${docs.size} total vault files") }
        }
        circleSyncedTv = TextView(context).apply {
            text = "0"
            textSize = 11f
            typeface = UiKit.fontMono(context)
            gravity = Gravity.CENTER
            setTextColor(p.emerald)
            background = UiKit.roundedBg(UiKit.mixColors(p.cardAlt, p.emerald, 0.22f, 200), p.emerald, 99, 1, context)
            layoutParams = LinearLayout.LayoutParams(d(30), d(30)).apply { rightMargin = d(8) }
            setOnClickListener {
                val ready = syncedDocs().size
                toast("$ready of ${docs.size} files ready locally")
            }
        }
        topBar.addView(circleTotalTv)
        topBar.addView(circleSyncedTv)

        topProgressRing = UiKit.CircularProgressRingView(context, 32).apply {
            palette = p
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(d(32), d(32)).apply { rightMargin = d(6) }
        }
        topBar.addView(topProgressRing)

        if (onToggleTheme != null) {
            topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_theme, p.cardAlt, p.amber, 36).apply {
                (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
                setOnClickListener { onToggleTheme.invoke() }
            })
        }
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_more_vert, p.cardAlt, p.text, 36).apply {
            setOnClickListener { openTopOverflowMenu(this) }
        })
        topChrome.addView(topBar)
        topChrome.addView(UiKit.hairlineDivider(context, p))
        topBlurBar.addView(topChrome)
        rootLayout.addView(topBlurBar)

        // Bottom Frosted Bar (switches seamlessly between BottomNav and Multi-Select Action Bar)
        bottomBlurBar = UiKit.frostedBlurBar(context, p, blurTarget, 20f).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM,
            )
        }
        val bottomCol = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        bottomCol.addView(UiKit.hairlineDivider(context, p))

        multiSelectBar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            visibility = View.GONE
            setPadding(d(10), d(8), d(10), d(8))
        }
        multiCountLabel = TextView(context).apply {
            text = "0 selected"
            textSize = 13f
            typeface = UiKit.fontBold(context)
            setTextColor(p.cyan)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                rightMargin = d(6)
            }
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        multiSelectBar.addView(multiCountLabel)
        multiSelectBar.addView(UiKit.pillBtn(context, "All", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { rightMargin = d(4) }
            setOnClickListener { vaultAdapter?.selectAll() }
        })
        multiSelectBar.addView(UiKit.pillBtn(context, "Move", p.indigo, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { rightMargin = d(4) }
            setOnClickListener { openBatchMoveDialog() }
        })
        multiSelectBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_download, p.emerald, Color.WHITE, 36).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(4)
            setOnClickListener { batchDownloadSelected() }
        })
        multiSelectBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_delete, p.rose, Color.WHITE, 36).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(4)
            setOnClickListener { confirmBatchDeleteSelected() }
        })
        multiSelectBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_close, p.cardAlt, p.muted, 36).apply {
            setOnClickListener { vaultAdapter?.clearSelection() }
        })
        bottomCol.addView(multiSelectBar)

        bottomNav = UiKit.styledBottomNav(context, p).apply {
            menu.add(0, 0, 0, "Vault").setIcon(R.drawable.ic_nav_vault)
            menu.add(0, 1, 1, "ID Card").setIcon(R.drawable.ic_nav_card)
            menu.add(0, 2, 2, "Studio").setIcon(R.drawable.ic_nav_studio)
            menu.add(0, 3, 3, "Billing").setIcon(R.drawable.ic_nav_billing)
            setOnItemSelectedListener { item ->
                vaultAdapter?.clearSelection()
                currentTab = item.itemId
                renderCurrentTab()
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
        refreshAll(showToast = false, force = false)
        return rootLayout
    }

    private fun userIdKey(): String = customer.optString("user_id", "USER").uppercase()

    private fun scopePair(scopeType: String, scopeKey: String): Pair<String, String> =
        scopeType.trim().lowercase() to scopeKey.trim().lowercase()

    private fun subScopeKey(cat: String, sub: String): String = "${cat.trim()}|${sub.trim()}"

    private fun isScopeLocked(scopeType: String, scopeKey: String): Boolean =
        serverFolderLocks.contains(scopePair(scopeType, scopeKey))

    private fun isFolderAccessible(cat: String, sub: String = ""): Boolean {
        if (ownerUnlockedAll) return true
        val c = cat.trim()
        val s = sub.trim()
        if (c.isNotEmpty() && !c.equals("ALL", ignoreCase = true) && isScopeLocked("category", c)) {
            if (!unlockedScopeTokens.containsKey(scopePair("category", c))) return false
        }
        if (c.isNotEmpty() && !c.equals("ALL", ignoreCase = true) && s.isNotEmpty() && !s.equals("ALL", ignoreCase = true)) {
            val sk = subScopeKey(c, s)
            if (isScopeLocked("subcategory", sk) && !unlockedScopeTokens.containsKey(scopePair("subcategory", sk))) {
                return false
            }
        }
        return true
    }

    private fun syncApiFolderTokens() {
        api.folderTokens = unlockedScopeTokens.values.filter { it.isNotBlank() }
    }

    private fun parseFolderLocks(raw: Any?) {
        if (raw == null || raw == JSONObject.NULL) return
        val next = linkedSetOf<Pair<String, String>>()
        when (raw) {
            is JSONObject -> {
                val catsArr = raw.optJSONArray("categories")
                if (catsArr != null) {
                    for (i in 0 until catsArr.length()) {
                        val c = catsArr.optString(i).trim().lowercase()
                        if (c.isNotEmpty()) next.add("category" to c)
                    }
                }
                val subObj = raw.optJSONObject("sub_categories")
                if (subObj != null) {
                    val keys = subObj.keys()
                    while (keys.hasNext()) {
                        val cat = keys.next()
                        val sArr = subObj.optJSONArray(cat) ?: continue
                        for (j in 0 until sArr.length()) {
                            val sub = sArr.optString(j).trim()
                            if (cat.isNotBlank() && sub.isNotEmpty()) {
                                next.add("subcategory" to "${cat.trim().lowercase()}|${sub.lowercase()}")
                            }
                        }
                    }
                }
            }
            is JSONArray -> {
                for (i in 0 until raw.length()) {
                    val o = raw.optJSONObject(i) ?: continue
                    val st = o.optString("scope_type").trim().lowercase()
                    val sk = o.optString("scope_key").trim().lowercase()
                    if (st.isNotEmpty() && sk.isNotEmpty()) next.add(st to sk)
                }
            }
        }
        serverFolderLocks = next
    }

    private fun relockClosedScopes(keepCat: String = "ALL", keepSub: String = "ALL", clearAll: Boolean = false) {
        val kc = keepCat.trim().lowercase()
        val ks = keepSub.trim().lowercase()
        val removedToks = mutableListOf<String>()
        val iter = unlockedScopeTokens.entries.iterator()
        while (iter.hasNext()) {
            val entry = iter.next()
            val (st, sk) = entry.key
            val keep = if (clearAll) {
                false
            } else {
                (st == "category" && kc != "all" && sk == kc) ||
                    (st == "subcategory" && kc != "all" && ks != "all" && sk == "$kc|$ks")
            }
            if (!keep) {
                removedToks.add(entry.value)
                iter.remove()
            }
        }
        syncApiFolderTokens()
        if (removedToks.isNotEmpty()) {
            docs.filter { d ->
                !isFolderAccessible(d.optString("category", "General"), d.optString("sub_category", ""))
            }.forEach { d ->
                vaultAdapter?.invalidateThumb(d.optString("doc_uid"))
            }
            docs = docs.filter { d ->
                isFolderAccessible(d.optString("category", "General"), d.optString("sub_category", ""))
            }
            scope.launch(Dispatchers.IO) {
                api.relockFolders(removedToks)
            }
        }
    }

    private fun isDocReadyLocally(doc: JSONObject): Boolean {
        val uid = doc.optString("doc_uid")
        if (uid.isBlank()) return false
        val isPdf = doc.optString("ext").equals(".pdf", ignoreCase = true)
        return cache.hasDocCached(uid) && (!isPdf || cache.hasPreviewCached(uid, 1))
    }

    private fun syncedDocs(): List<JSONObject> = docs.filter { isDocReadyLocally(it) }

    private fun updateBackupCircles() {
        if (!::circleTotalTv.isInitialized || !::circleSyncedTv.isInitialized) return
        val total = docs.size
        val ready = syncedDocs().size
        circleTotalTv.text = total.toString()
        circleSyncedTv.text = ready.toString()
        val done = ready >= total
        val accent = if (done) palette.emerald else palette.amber
        circleSyncedTv.setTextColor(accent)
        circleSyncedTv.background = UiKit.roundedBg(
            UiKit.mixColors(palette.cardAlt, accent, 0.22f, 200),
            accent,
            99,
            1,
            context,
        )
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
                if (::headerNameTv.isInitialized) headerNameTv.text = customer.optString("full_name", "My Vault")
                if (::headerIdTv.isInitialized) headerIdTv.text = customer.optString("user_id", "")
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
            val cats = (0 until arr.length()).mapNotNull { arr.optString(it).takeIf { s -> s.isNotBlank() } }
            if (cats.isNotEmpty()) categories = cats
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
        val wsArr = cache.loadWorkspaceItems(userIdKey())
        workspaceItems = (0 until wsArr.length()).map { wsArr.getJSONObject(it) }

        updateBackupCircles()
        renderCurrentTab()
    }

    private fun backupUncachedDocsInBackground() {
        if (backupJobActive || docs.isEmpty()) {
            updateBackupCircles()
            return
        }
        val targets = docs.filter { !isDocReadyLocally(it) }
        if (targets.isEmpty()) {
            updateBackupCircles()
            return
        }
        backupJobActive = true
        val sem = Semaphore(2)
        scope.launch {
            try {
                targets.map { doc ->
                    async(Dispatchers.IO) {
                        sem.withPermit {
                            val uid = doc.optString("doc_uid")
                            val isPdf = doc.optString("ext").equals(".pdf", ignoreCase = true)
                            var becameReady = false
                            try {
                                if (!cache.hasDocCached(uid)) {
                                    val bytes = api.downloadDocumentBytes(uid)
                                    if (bytes.isNotEmpty()) cache.putDoc(uid, bytes)
                                }
                                if (isPdf && !cache.hasPreviewCached(uid, 1)) {
                                    val prev = api.downloadPreviewImageBytes(uid, 1)
                                    if (prev.isNotEmpty()) cache.putPreview(uid, 1, prev)
                                }
                                becameReady = isDocReadyLocally(doc)
                            } catch (_: Exception) {}
                            if (becameReady) {
                                withContext(Dispatchers.Main) {
                                    updateBackupCircles()
                                    if (currentTab == 0) refreshVaultList()
                                }
                            }
                        }
                    }
                }.awaitAll()
            } finally {
                backupJobActive = false
                updateBackupCircles()
            }
        }
    }

    fun refreshAll(showToast: Boolean = false, force: Boolean = showToast) {
        val syncKey = "cust_${userIdKey()}"
        if (!force && cache.loadJsonArray("docs_${userIdKey()}") != null && !cache.shouldAutoSync(syncKey)) {
            updateBackupCircles()
            backupUncachedDocsInBackground()
            return
        }
        scope.launch {
            try {
                val boot = withContext(Dispatchers.IO) { api.customerBootstrap() }
                val actArr = boot.optJSONArray("recent_activity") ?: JSONArray()
                boot.optJSONObject("customer")?.let {
                    customer = it
                    cache.updateSessionUser(it)
                    cache.saveCustomerProfile(userIdKey(), it, actArr)
                    if (::headerNameTv.isInitialized) headerNameTv.text = it.optString("full_name", "My Vault")
                    if (::headerIdTv.isInitialized) headerIdTv.text = it.optString("user_id", "")
                }
                recentActivity = (0 until actArr.length()).map { actArr.getJSONObject(it) }

                val docsArr = boot.optJSONArray("documents") ?: JSONArray()
                docs = (0 until docsArr.length()).map { docsArr.getJSONObject(it) }
                cache.saveJsonArray("docs_${userIdKey()}", docsArr)

                ownerUnlockedAll = boot.optBoolean("owner_unlocked_all", false)
                parseFolderLocks(boot.opt("folder_locks"))

                val catArr = boot.optJSONArray("categories")
                val cats = if (catArr != null) {
                    (0 until catArr.length()).mapNotNull { catArr.optString(it).takeIf { s -> s.isNotBlank() } }
                } else emptyList()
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

                val wsArr = boot.optJSONArray("workspace_items") ?: JSONArray()
                workspaceItems = (0 until wsArr.length()).map { wsArr.getJSONObject(it) }
                cache.saveWorkspaceItems(userIdKey(), wsArr)

                val lg = boot.optJSONObject("ledger") ?: JSONObject()
                ledger = lg
                cache.saveJsonObject("ledger_${userIdKey()}", lg)

                val digest = cache.payloadDigest("${customer}|${docsArr}|${lg}|${categories.joinToString(",")}|$wsArr")
                val changed = cache.markSyncedIfChanged(syncKey, digest)
                updateBackupCircles()
                if (changed || force) renderCurrentTab()
                backupUncachedDocsInBackground()
                if (showToast) toast("Synced cleanly")
            } catch (ex: Exception) {
                updateBackupCircles()
                if (showToast) toast("Offline mode: ${ex.message}")
            }
        }
    }

    private fun renderCurrentTab() {
        if (!::bodyContainer.isInitialized) return
        bodyContainer.removeAllViews()
        val tabView = when (currentTab) {
            0 -> buildVaultTab()
            1 -> buildCardTab()
            2 -> buildStudioTab()
            else -> buildBillingTab()
        }
        applyTabChromePadding(tabView)
        bodyContainer.addView(tabView)
    }

    private fun applyTabChromePadding(tabView: View?) {
        tabView ?: return
        val d = { v: Int -> UiKit.dp(context, v) }
        val topPad = chromeTopPx + d(8)
        val botPad = chromeBottomPx + d(18)
        if (tabView is ScrollView) {
            tabView.clipToPadding = false
            val inner = tabView.getChildAt(0)
            inner?.setPadding(d(14), topPad, d(14), botPad)
        } else if (tabView.tag == "vault_root") {
            tabView.setPadding(d(12), chromeTopPx + d(6), d(12), 0)
            vaultRecycler?.apply {
                clipToPadding = false
                setPadding(0, d(4), 0, botPad)
            }
        }
    }

    private fun updateSelectionChrome(selected: Set<String>) {
        if (!::multiSelectBar.isInitialized || !::bottomNav.isInitialized) return
        if (selected.isEmpty()) {
            multiSelectBar.visibility = View.GONE
            bottomNav.visibility = View.VISIBLE
        } else {
            multiCountLabel.text = "${selected.size} selected"
            multiSelectBar.visibility = View.VISIBLE
            bottomNav.visibility = View.GONE
        }
    }

    private fun openTopOverflowMenu(anchor: View) {
        val p = palette
        val items = mutableListOf(
            UiKit.FrostedMenuItem(1, "Refresh Vault", R.drawable.ic_action_refresh, p.cyan),
            UiKit.FrostedMenuItem(2, "Switch Theme", R.drawable.ic_action_theme, p.amber),
            UiKit.FrostedMenuItem(3, "Check App Updates", R.drawable.ic_download, p.emerald),
            UiKit.FrostedMenuItem(4, "About App", R.drawable.ic_shield_lock, p.indigo),
            UiKit.FrostedMenuItem(5, closeLabel, R.drawable.ic_action_logout, p.rose),
        )
        UiKit.showFrostedMenu(anchor, p, items) { id ->
            when (id) {
                1 -> refreshAll(showToast = true, force = true)
                2 -> if (onToggleTheme != null) {
                    onToggleTheme.invoke()
                } else {
                    UiKit.showThemePickerDialog(context, p, cache.themeName) { key ->
                        cache.themeName = key
                        palette = UiKit.paletteByName(key)
                        rootLayout.background = UiKit.auroraBackground(palette)
                        renderCurrentTab()
                    }
                }
                3 -> InAppUpdater.checkAndPrompt(context, scope, api, p, ::toast)
                4 -> UiKit.showAboutDialog(context, p, InAppUpdater.CURRENT_APP_VERSION)
                5 -> {
                    relockClosedScopes(clearAll = true)
                    onLogoutOrClose()
                }
            }
        }
    }

    private fun allKnownFolders(): List<String> {
        val set = linkedSetOf<String>()
        set.addAll(categories)
        docs.mapNotNull { it.optString("category").takeIf { c -> c.isNotBlank() } }.forEach { set.add(it) }
        return set.toList()
    }

    private fun subCatsFor(category: String): List<String> {
        val key = subCategories.keys.firstOrNull { it.equals(category, ignoreCase = true) } ?: return emptyList()
        return subCategories[key].orEmpty()
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 1: VAULT (Categories -> Sub-Categories -> Files OR All-Files View)
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildVaultTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val vaultCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            tag = "vault_root"
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT,
            )
            setPadding(d(12), chromeTopPx + d(6), d(12), 0)
        }

        // Row 1: Search Box + Single Frosted '+' Action Popover Button
        val topRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        val (searchTil, searchEdit) = UiKit.inputBox(context, p, "Search files...", searchQuery)
        (searchTil.layoutParams as LinearLayout.LayoutParams).apply {
            width = 0
            weight = 1f
            bottomMargin = 0
            rightMargin = d(8)
        }
        searchEdit.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                searchQuery = s?.toString() ?: ""
                if (searchQuery.isNotBlank() && !browseAllFiles && selectedCat == "ALL") {
                    browseAllFiles = true
                    syncVaultModeUi()
                }
                refreshVaultList()
            }
            override fun afterTextChanged(s: Editable?) {}
        })
        topRow.addView(searchTil)

        val plusBtn = UiKit.iconSquareBtn(context, R.drawable.ic_add, p.cyan, Color.WHITE, 46).apply {
            setOnClickListener { openAddActionsSheet() }
        }
        topRow.addView(plusBtn)
        vaultCol.addView(topRow)

        // Row 2: [Folders | All Files] Switch + [Grid | Tile | List] View Switcher + Sort
        val ctrlCard = UiKit.card(context, p, 14).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        val ctrlRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(d(8), d(6), d(8), d(6))
        }

        val foldersBtn = UiKit.pillBtn(
            context,
            "Folders",
            if (!browseAllFiles) p.indigo else p.cardAlt,
            if (!browseAllFiles) Color.WHITE else p.muted,
            compact = true,
        ).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                rightMargin = d(4)
            }
            setOnClickListener {
                browseAllFiles = false
                renderCurrentTab()
            }
        }
        modeFoldersBtn = foldersBtn
        val allBtn = UiKit.pillBtn(
            context,
            "All Files",
            if (browseAllFiles) p.cyan else p.cardAlt,
            if (browseAllFiles) Color.WHITE else p.muted,
            compact = true,
        ).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                rightMargin = d(8)
            }
            setOnClickListener {
                browseAllFiles = true
                if (!ownerUnlockedAll && unlockedScopeTokens.isNotEmpty()) {
                    relockClosedScopes(clearAll = true)
                    refreshAll(showToast = false, force = true)
                }
                renderCurrentTab()
            }
        }
        modeAllBtn = allBtn
        ctrlRow.addView(foldersBtn)
        ctrlRow.addView(allBtn)

        viewSwitchBtns.clear()
        val viewGroupBox = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            background = UiKit.roundedBg(p.cardAlt, p.border, 10, 1, context)
            setPadding(d(3), d(3), d(3), d(3))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { rightMargin = d(6) }
        }
        listOf(
            VaultDocAdapter.ViewMode.GRID to R.drawable.ic_view_grid,
            VaultDocAdapter.ViewMode.TILE to R.drawable.ic_view_tile,
            VaultDocAdapter.ViewMode.LIST to R.drawable.ic_view_list,
        ).forEachIndexed { idx, (mode, iconRes) ->
            val btn = UiKit.iconSquareBtn(context, iconRes, Color.TRANSPARENT, p.muted, 30).apply {
                if (idx < 2) (layoutParams as LinearLayout.LayoutParams).rightMargin = d(2)
                setOnClickListener {
                    if (viewMode != mode) {
                        viewMode = mode
                        updateViewSwitcherHighlights()
                        applyRecyclerLayoutManager()
                        refreshVaultList()
                    }
                }
            }
            viewSwitchBtns[mode] = btn
            viewGroupBox.addView(btn)
        }
        updateViewSwitcherHighlights()
        ctrlRow.addView(viewGroupBox)

        val sortSpin = Spinner(context).apply {
            val sortOpts = listOf("Newest", "A → Z", "Size")
            adapter = UiKit.spinnerAdapter(context, p, sortOpts)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setSelection(sortMode.coerceIn(0, 2), false)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) {
                    if (sortMode != pos) {
                        sortMode = pos
                        refreshVaultList()
                    }
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        ctrlRow.addView(sortSpin)
        ctrlCard.addView(ctrlRow)
        vaultCol.addView(ctrlCard)

        // Breadcrumb Navigation when drilling down in Folders Mode
        if (!browseAllFiles && selectedCat != "ALL") {
            val bcRow = HorizontalScrollView(context).apply {
                isHorizontalScrollBarEnabled = false
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            val bcInner = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            bcInner.addView(UiKit.pillBtn(context, "Folders", p.cardAlt, p.cyan, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                    rightMargin = d(4)
                }
                setOnClickListener {
                    relockClosedScopes(clearAll = true)
                    selectedCat = "ALL"
                    selectedSubCat = "ALL"
                    renderCurrentTab()
                    refreshAll(showToast = false, force = true)
                }
            })
            bcInner.addView(TextView(context).apply {
                text = "›"
                setTextColor(p.muted)
                setPadding(d(2), 0, d(4), 0)
            })
            bcInner.addView(UiKit.pillBtn(
                context,
                selectedCat,
                if (selectedSubCat == "ALL") p.indigo else p.cardAlt,
                Color.WHITE,
                compact = true,
            ).apply {
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                    rightMargin = d(4)
                }
                setOnClickListener {
                    relockClosedScopes(keepCat = selectedCat, keepSub = "ALL")
                    selectedSubCat = "ALL"
                    renderCurrentTab()
                    refreshAll(showToast = false, force = true)
                }
            })
            if (selectedSubCat != "ALL") {
                bcInner.addView(TextView(context).apply {
                    text = "›"
                    setTextColor(p.muted)
                    setPadding(d(2), 0, d(4), 0)
                })
                bcInner.addView(UiKit.pillBtn(context, selectedSubCat, p.cyan, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                        rightMargin = d(4)
                    }
                })
            }
            if (!ownerUnlockedAll && unlockedScopeTokens.isNotEmpty()) {
                bcInner.addView(UiKit.pillBtn(context, "Lock Now", p.rose, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                        rightMargin = d(4)
                    }
                    setOnClickListener {
                        relockClosedScopes(clearAll = true)
                        selectedCat = "ALL"
                        selectedSubCat = "ALL"
                        renderCurrentTab()
                        refreshAll(showToast = false, force = true)
                        toast("Protected folder locked")
                    }
                })
            }
            bcRow.addView(bcInner)
            vaultCol.addView(bcRow)
        }

        // Sub-Category Frosted Tiles when inside an unlocked Category (not yet drilled into a Sub-Cat)
        val isCatLocked = !browseAllFiles && selectedCat != "ALL" && !isFolderAccessible(selectedCat, selectedSubCat)
        if (!browseAllFiles && selectedCat != "ALL" && selectedSubCat == "ALL" && isFolderAccessible(selectedCat, "")) {
            val activeSubs = subCatsFor(selectedCat)
            if (activeSubs.isNotEmpty()) {
                val subGrid = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = d(6) }
                }
                val synced = syncedDocs()
                var sRow: LinearLayout? = null
                activeSubs.forEachIndexed { idx, sc ->
                    if (idx % 2 == 0) {
                        sRow = LinearLayout(context).apply {
                            orientation = LinearLayout.HORIZONTAL
                            layoutParams = LinearLayout.LayoutParams(
                                LinearLayout.LayoutParams.MATCH_PARENT,
                                LinearLayout.LayoutParams.WRAP_CONTENT,
                            ).apply { bottomMargin = d(6) }
                        }
                        subGrid.addView(sRow)
                    }
                    val subKey = subScopeKey(selectedCat, sc)
                    val subLocked = !isFolderAccessible(selectedCat, sc)
                    val scCount = if (subLocked) 0 else synced.count {
                        it.optString("category", "General").equals(selectedCat, true) &&
                            it.optString("sub_category", "").equals(sc, true)
                    }
                    val tile = LinearLayout(context).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                        setPadding(d(12), d(10), d(12), d(10))
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                            if (idx % 2 == 0) rightMargin = d(6)
                        }
                    }
                    UiKit.attachFrostedTouch(
                        tile,
                        p,
                        UiKit.mixColors(p.card, if (subLocked) p.amber else p.indigo, 0.16f, if (p.dark) 185 else 225),
                        p.border,
                        14,
                        1,
                    )
                    tile.addView(ImageView(context).apply {
                        setImageResource(if (subLocked) R.drawable.ic_shield_lock else R.drawable.ic_nav_vault)
                        setColorFilter(if (subLocked) p.amber else p.cyan)
                        layoutParams = LinearLayout.LayoutParams(d(16), d(16)).apply { rightMargin = d(8) }
                    })
                    tile.addView(TextView(context).apply {
                        text = sc
                        textSize = 13f
                        typeface = UiKit.fontSemiBold(context)
                        setTextColor(p.text)
                        maxLines = 1
                        ellipsize = TextUtils.TruncateAt.END
                        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                    })
                    tile.addView(TextView(context).apply {
                        text = if (subLocked) "LOCK" else "$scCount"
                        textSize = 10.5f
                        typeface = UiKit.fontMono(context)
                        setTextColor(if (subLocked) p.amber else p.cyan)
                    })
                    tile.setOnClickListener {
                        if (subLocked) {
                            promptUnlockScope("subcategory", subKey, "$selectedCat / $sc", targetCat = selectedCat, targetSub = sc)
                        } else {
                            relockClosedScopes(keepCat = selectedCat, keepSub = sc)
                            selectedSubCat = sc
                            renderCurrentTab()
                        }
                    }
                    sRow?.addView(tile)
                }
                if (activeSubs.size % 2 == 1) {
                    sRow?.addView(View(context).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
                }
                vaultCol.addView(subGrid)
            }
        }

        // Locked Folder Gate Card
        val lockCard = UiKit.card(context, p, 16).apply {
            visibility = if (isCatLocked) View.VISIBLE else View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
        }
        val lockCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(d(16), d(20), d(16), d(20))
            addView(TextView(context).apply {
                text = "Protected Folder"
                textSize = 15f
                typeface = UiKit.fontBold(context)
                setTextColor(p.text)
            })
            addView(UiKit.pillBtn(context, "Unlock", p.amber, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = d(10) }
                setOnClickListener {
                    if (isScopeLocked("category", selectedCat) && !isFolderAccessible(selectedCat, "")) {
                        promptUnlockScope("category", selectedCat, selectedCat, targetCat = selectedCat, targetSub = "ALL")
                    } else if (selectedSubCat != "ALL") {
                        promptUnlockScope("subcategory", subScopeKey(selectedCat, selectedSubCat), "$selectedCat / $selectedSubCat", targetCat = selectedCat, targetSub = selectedSubCat)
                    }
                }
            })
        }
        lockCard.addView(lockCol)
        vaultLockedCard = lockCard
        vaultCol.addView(lockCard)

        // Category Tile Grid (Root level in Folders mode)
        val folderScroll = ScrollView(context).apply {
            visibility = if (!browseAllFiles && selectedCat == "ALL") View.VISIBLE else View.GONE
            clipToPadding = false
            setPadding(0, 0, 0, chromeBottomPx + d(18))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        vaultFolderScroll = folderScroll
        val folderContainer = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        vaultFolderGrid = folderContainer
        folderScroll.addView(folderContainer)
        vaultCol.addView(folderScroll)

        // Empty State Card
        val emptyCard = UiKit.card(context, p, 16).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
            addView(TextView(context).apply {
                val msg = if (docs.isNotEmpty() && syncedDocs().isEmpty()) {
                    "Syncing files locally for fast viewing..."
                } else {
                    "No files here yet.\nTap + above to upload."
                }
                text = msg
                typeface = UiKit.fontRegular(context)
                setTextColor(p.muted)
                gravity = Gravity.CENTER
                setPadding(d(20), d(24), d(20), d(24))
            })
        }
        vaultEmptyCard = emptyCard
        vaultCol.addView(emptyCard)

        // High-FPS Document Gallery RecyclerView (shown inside selected Category/Sub-Cat OR All Files mode)
        val adapter = VaultDocAdapter(
            context = context,
            cache = cache,
            paletteProvider = { palette },
            onTap = { doc -> openDocViewer(doc) },
            onMenu = { anchor, doc -> openDocOverflowMenu(anchor, doc) },
            onSelectionChanged = { selected -> updateSelectionChrome(selected) },
        )
        vaultAdapter = adapter

        val showFilesList = browseAllFiles || selectedCat != "ALL"
        val rv = RecyclerView(context).apply {
            this.adapter = adapter
            visibility = if (showFilesList && !isCatLocked) View.VISIBLE else View.GONE
            clipToPadding = false
            setPadding(0, d(2), 0, chromeBottomPx + d(18))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        vaultRecycler = rv
        applyRecyclerLayoutManager()
        vaultCol.addView(rv)

        if (!browseAllFiles && selectedCat == "ALL") {
            renderCategoryTiles()
        } else {
            refreshVaultList()
        }
        return vaultCol
    }

    private fun renderCategoryTiles() {
        val container = vaultFolderGrid ?: return
        container.removeAllViews()
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val folders = allKnownFolders()
        val readyDocs = syncedDocs()

        var row: LinearLayout? = null
        folders.forEachIndexed { idx, cat ->
            if (idx % 2 == 0) {
                row = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = d(8) }
                }
                container.addView(row)
            }
            val hasLock = isScopeLocked("category", cat)
            val isLocked = hasLock && !isFolderAccessible(cat, "")
            val count = if (isLocked) 0 else readyDocs.count {
                it.optString("category", "General").equals(cat, ignoreCase = true)
            }
            val subs = subCatsFor(cat)

            val tile = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(d(14), d(14), d(14), d(14))
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx % 2 == 0) rightMargin = d(8)
                }
            }
            val glassFill = UiKit.mixColors(p.card, p.cyan, if (isLocked) 0.08f else 0.14f, if (p.dark) 185 else 225)
            UiKit.attachFrostedTouch(tile, p, glassFill, p.border, 16, 1)

            val topLine = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            topLine.addView(ImageView(context).apply {
                setImageResource(if (hasLock) R.drawable.ic_shield_lock else R.drawable.ic_nav_vault)
                setColorFilter(if (isLocked) p.amber else p.cyan)
                layoutParams = LinearLayout.LayoutParams(d(22), d(22))
            })
            topLine.addView(View(context).apply {
                layoutParams = LinearLayout.LayoutParams(0, 1, 1f)
            })
            topLine.addView(TextView(context).apply {
                text = if (isLocked) "LOCK" else "$count"
                textSize = 11f
                typeface = UiKit.fontMono(context)
                setTextColor(if (isLocked) p.amber else p.cyan)
                background = UiKit.roundedBg(UiKit.mixColors(p.cardAlt, p.cyan, 0.18f, 190), p.border, 99, 1, context)
                setPadding(d(8), d(2), d(8), d(2))
            })
            tile.addView(topLine)

            tile.addView(TextView(context).apply {
                text = cat
                textSize = 14.5f
                typeface = UiKit.fontBold(context)
                setTextColor(p.text)
                setPadding(0, d(10), 0, d(2))
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            tile.addView(TextView(context).apply {
                text = when {
                    isLocked -> "Protected"
                    subs.isNotEmpty() -> "${subs.size} sub-categories"
                    else -> "$count files"
                }
                textSize = 11f
                typeface = UiKit.fontRegular(context)
                setTextColor(p.muted)
                maxLines = 1
            })

            tile.setOnClickListener {
                if (isLocked) {
                    promptUnlockScope("category", cat, cat, targetCat = cat, targetSub = "ALL")
                } else {
                    relockClosedScopes(keepCat = cat, keepSub = "ALL")
                    selectedCat = cat
                    selectedSubCat = "ALL"
                    renderCurrentTab()
                }
            }
            tile.setOnLongClickListener {
                it.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                openDeleteCategoryDialog()
                true
            }
            row?.addView(tile)
        }
        if (folders.size % 2 == 1) {
            row?.addView(View(context).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        }
    }

    private fun openAddActionsSheet() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        lateinit var dlg: android.app.Dialog

        val items = listOf(
            Triple("Upload Files (Multi)", R.drawable.ic_upload, p.cyan) to {
                val multi = requestMultiFilePick
                if (multi != null) multi { list -> openMultiUploadConfirmDialog(list) }
                else requestFilePick { name, bytes -> openUploadConfirmDialog(name, bytes) }
            },
            Triple("Scan with Camera", R.drawable.ic_camera, p.indigo) to {
                requestCameraCapture { name, bytes -> openUploadConfirmDialog(name, bytes) }
            },
            Triple("Choose from Gallery (Multi)", R.drawable.ic_nav_studio, p.emerald) to {
                val multiG = requestMultiGalleryPick
                if (multiG != null) multiG { list -> openMultiUploadConfirmDialog(list) }
                else requestGalleryPick { name, bytes -> openUploadConfirmDialog(name, bytes) }
            },
            Triple("Folder Password Lock / Change", R.drawable.ic_shield_lock, p.amber) to {
                openFolderLockManagerDialog(
                    presetCat = selectedCat.takeIf { it != "ALL" },
                    presetSub = selectedSubCat.takeIf { it != "ALL" },
                )
            },
            Triple("Add Category", R.drawable.ic_add, p.amber) to { openNewFolderDialog() },
            Triple("Delete Categories", R.drawable.ic_delete, p.rose) to { openDeleteCategoryDialog() },
            Triple("Add Sub-Category", R.drawable.ic_add, p.cyan) to {
                openAddSubCategoryDialog(selectedCat.takeIf { it != "ALL" })
            },
            Triple("Delete Sub-Categories", R.drawable.ic_delete, p.rose) to {
                openDeleteSubCategoryDialog(selectedCat.takeIf { it != "ALL" })
            },
        )

        items.forEach { (meta, action) ->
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
            "Quick Actions",
            col,
            listOf(UiKit.FrostedAction("Close", p.cardAlt) {}),
        )
    }

    private fun updateViewSwitcherHighlights() {
        val p = palette
        viewSwitchBtns.forEach { (mode, btn) ->
            val active = mode == viewMode
            btn.setColorFilter(if (active) Color.WHITE else p.muted)
            btn.background = UiKit.roundedBg(
                if (active) p.cyan else Color.TRANSPARENT,
                Color.TRANSPARENT,
                8,
                0,
                context,
            )
        }
    }

    private fun applyRecyclerLayoutManager() {
        val rv = vaultRecycler ?: return
        rv.layoutManager = when (viewMode) {
            VaultDocAdapter.ViewMode.GRID -> GridLayoutManager(context, 2)
            VaultDocAdapter.ViewMode.TILE, VaultDocAdapter.ViewMode.LIST -> LinearLayoutManager(context)
        }
    }

    private fun syncVaultModeUi() {
        val p = palette
        modeFoldersBtn?.let {
            UiKit.stylePillBtn(it, if (!browseAllFiles) p.indigo else p.cardAlt, if (!browseAllFiles) Color.WHITE else p.muted, compact = true)
        }
        modeAllBtn?.let {
            UiKit.stylePillBtn(it, if (browseAllFiles) p.cyan else p.cardAlt, if (browseAllFiles) Color.WHITE else p.muted, compact = true)
        }
        val showFolders = !browseAllFiles && selectedCat == "ALL"
        vaultFolderScroll?.visibility = if (showFolders) View.VISIBLE else View.GONE
    }

    private fun refreshVaultList() {
        syncVaultModeUi()
        if (!browseAllFiles && selectedCat == "ALL") {
            vaultEmptyCard?.visibility = View.GONE
            vaultRecycler?.visibility = View.GONE
            vaultLockedCard?.visibility = View.GONE
            renderCategoryTiles()
            return
        }
        val adapter = vaultAdapter ?: return
        val isCatLocked = !browseAllFiles && selectedCat != "ALL" && !isFolderAccessible(selectedCat, selectedSubCat)
        if (isCatLocked) {
            vaultLockedCard?.visibility = View.VISIBLE
            vaultEmptyCard?.visibility = View.GONE
            vaultRecycler?.visibility = View.GONE
            adapter.submitList(emptyList(), viewMode)
            return
        }
        vaultLockedCard?.visibility = View.GONE

        // SYNC-FIRST: Show only locally cached documents so opening/thumbnails are 100% lag-free
        val readyDocs = syncedDocs()
        val q = searchQuery.trim().lowercase()
        var filtered = readyDocs.filter { doc ->
            val cat = doc.optString("category", "General").ifBlank { "General" }
            val sub = doc.optString("sub_category", "")
            if (!isFolderAccessible(cat, sub)) return@filter false
            val catMatch = browseAllFiles || selectedCat == "ALL" || cat.equals(selectedCat, ignoreCase = true)
            val subMatch = browseAllFiles || selectedSubCat == "ALL" || sub.equals(selectedSubCat, ignoreCase = true)
            val qMatch = q.isEmpty() ||
                doc.optString("title").lowercase().contains(q) ||
                doc.optString("doc_uid").lowercase().contains(q) ||
                sub.lowercase().contains(q) ||
                cat.lowercase().contains(q)
            catMatch && subMatch && qMatch
        }
        filtered = when (sortMode) {
            1 -> filtered.sortedBy { it.optString("title").lowercase() }
            2 -> filtered.sortedByDescending { it.optInt("size_bytes", 0) }
            else -> filtered
        }

        vaultEmptyCard?.visibility = if (filtered.isEmpty()) View.VISIBLE else View.GONE
        vaultRecycler?.visibility = if (filtered.isEmpty()) View.GONE else View.VISIBLE
        adapter.submitList(filtered, viewMode)
    }

    private fun openDocOverflowMenu(anchor: View, doc: JSONObject) {
        val p = palette
        UiKit.showFrostedMenu(
            anchor,
            p,
            listOf(
                UiKit.FrostedMenuItem(1, "View Document", R.drawable.ic_view_tile, p.cyan),
                UiKit.FrostedMenuItem(2, "Open in Studio", R.drawable.ic_nav_studio, p.indigo),
                UiKit.FrostedMenuItem(3, "Edit Details", R.drawable.ic_edit, p.amber),
                UiKit.FrostedMenuItem(4, "Download Copy", R.drawable.ic_download, p.emerald),
                UiKit.FrostedMenuItem(5, "Share", R.drawable.ic_share, p.cyan),
                UiKit.FrostedMenuItem(6, "Select", R.drawable.ic_check, p.text),
                UiKit.FrostedMenuItem(7, "Delete", R.drawable.ic_delete, p.rose),
            ),
        ) { id ->
            when (id) {
                1 -> openDocViewer(doc)
                2 -> jumpToStudio(doc)
                3 -> openEditDocDialog(doc)
                4 -> saveDocToDevice(doc)
                5 -> shareDocExternal(doc)
                6 -> vaultAdapter?.toggleSelect(doc.optString("doc_uid"))
                7 -> confirmDeleteDoc(doc)
            }
        }
    }

    private fun openAddSubCategoryDialog(presetCat: String? = null) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val folders = allKnownFolders()
        if (folders.isEmpty()) {
            toast("Create a category first")
            return
        }
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            val idx = folders.indexOfFirst { it.equals(presetCat, ignoreCase = true) }
            if (idx >= 0) setSelection(idx)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val (subTil, subEd) = UiKit.inputBox(context, p, "Sub-Category Names (comma separated)")
        box.addView(catSpin)
        box.addView(subTil)

        UiKit.frostedDialog(
            context,
            p,
            "Add Sub-Category",
            box,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Add", p.cyan) {
                    val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                    val names = subEd.text?.toString()?.split(",")?.map { it.trim() }?.filter { it.isNotEmpty() }.orEmpty()
                    if (names.isEmpty()) return@FrostedAction
                    scope.launch {
                        try {
                            val (updatedSubs, locksArr) = withContext(Dispatchers.IO) { api.customerAddSubCategories(cat, names) }
                            parseFolderLocks(locksArr)
                            if (updatedSubs.isNotEmpty()) {
                                subCategories = updatedSubs
                                val obj = JSONObject()
                                updatedSubs.forEach { (k, v) -> obj.put(k, JSONArray(v)) }
                                cache.saveJsonObject("sub_categories_all", obj)
                            }
                            selectedCat = cat
                            renderCurrentTab()
                            toast("Sub-category added")
                        } catch (ex: Exception) {
                            toast("Failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openDeleteSubCategoryDialog(presetCat: String? = null) {
        val cat = presetCat?.takeIf { it != "ALL" } ?: allKnownFolders().firstOrNull { subCatsFor(it).isNotEmpty() }
        if (cat == null) {
            toast("No sub-categories available")
            return
        }
        val subs = subCatsFor(cat)
        UiKit.showMultiSelectTilesDialog(
            ctx = context,
            p = palette,
            title = "Delete Sub-Categories ($cat)",
            items = subs,
            emptyText = "No sub-categories inside $cat.",
            confirmLabel = "Delete",
            confirmColor = palette.rose,
        ) { chosenList ->
            val lockedTargets = if (ownerUnlockedAll) emptyList() else chosenList.filter { isScopeLocked("subcategory", subScopeKey(cat, it)) }
            fun runSubDelete(fpw: String) {
                scope.launch {
                    try {
                        var updated = subCategories
                        withContext(Dispatchers.IO) {
                            for (target in chosenList) {
                                val pair = api.customerDeleteSubCategory(cat, target, folderPassword = fpw)
                                updated = pair.first
                                parseFolderLocks(pair.second)
                                unlockedScopeTokens.remove(scopePair("subcategory", subScopeKey(cat, target)))
                            }
                        }
                        syncApiFolderTokens()
                        subCategories = updated
                        val obj = JSONObject()
                        updated.forEach { (k, v) -> obj.put(k, JSONArray(v)) }
                        cache.saveJsonObject("sub_categories_all", obj)
                        if (chosenList.any { it.equals(selectedSubCat, ignoreCase = true) }) selectedSubCat = "ALL"
                        toast("Deleted ${chosenList.size} sub-categories")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Delete failed: ${ex.message}")
                    }
                }
            }
            if (lockedTargets.isNotEmpty()) {
                val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
                val (pwTil, pwEd) = UiKit.inputBox(context, palette, "Folder password for ${lockedTargets.first()}", password = true)
                box.addView(pwTil)
                UiKit.frostedDialog(
                    context,
                    palette,
                    "Protected Folder Delete",
                    box,
                    listOf(
                        UiKit.FrostedAction("Cancel", palette.cardAlt) {},
                        UiKit.FrostedAction("Verify & Delete", palette.rose) {
                            val fpw = pwEd.text?.toString().orEmpty()
                            if (fpw.isEmpty()) toast("Folder password required")
                            else runSubDelete(fpw)
                        },
                    ),
                )
            } else {
                runSubDelete("")
            }
        }
    }

    private fun openNewFolderDialog() {
        val p = palette
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (nameTil, nameEd) = UiKit.inputBox(context, p, "Category Name")
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Folder Lock Password (min 4 chars, optional)", password = true)
        box.addView(nameTil)
        box.addView(pwTil)

        UiKit.frostedDialog(
            context,
            p,
            "Add Category",
            box,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Create", p.cyan) {
                    val fn = nameEd.text?.toString()?.trim().orEmpty()
                    if (fn.isEmpty()) return@FrostedAction
                    val pw = pwEd.text?.toString().orEmpty()
                    if (pw.isNotEmpty() && pw.length < 4) {
                        toast("Folder password must be at least 4 characters")
                        return@FrostedAction
                    }
                    scope.launch {
                        try {
                            val (cats, subs, locksArr) = withContext(Dispatchers.IO) { api.addCustomerCategory(fn, folderPassword = pw) }
                            parseFolderLocks(locksArr)
                            if (cats.isNotEmpty()) categories = cats
                            if (subs.isNotEmpty()) subCategories = subs
                            cache.saveJsonArray("categories_all", JSONArray(categories))
                            selectedCat = fn
                            renderCurrentTab()
                            toast("Category created")
                        } catch (ex: Exception) {
                            toast("Failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openDeleteCategoryDialog() {
        val deletable = categories.filter { !it.equals("General", ignoreCase = true) }
        UiKit.showMultiSelectTilesDialog(
            ctx = context,
            p = palette,
            title = "Delete Categories",
            items = deletable,
            emptyText = "Only custom categories can be deleted.",
            confirmLabel = "Delete",
            confirmColor = palette.rose,
        ) { chosenList ->
            val lockedTargets = if (ownerUnlockedAll) emptyList() else chosenList.filter { isScopeLocked("category", it) }
            fun executeCatDeletes(fpw: String) {
                scope.launch {
                    try {
                        var latestCats = categories
                        var latestSubs = subCategories
                        withContext(Dispatchers.IO) {
                            for (target in chosenList) {
                                val (c, s, locksArr) = api.deleteCustomerCategory(target, folderPassword = fpw)
                                latestCats = c
                                latestSubs = s
                                parseFolderLocks(locksArr)
                                unlockedScopeTokens.remove(scopePair("category", target))
                            }
                        }
                        syncApiFolderTokens()
                        if (latestCats.isNotEmpty()) categories = latestCats
                        subCategories = latestSubs
                        if (chosenList.any { it.equals(selectedCat, ignoreCase = true) }) {
                            selectedCat = "ALL"
                            selectedSubCat = "ALL"
                        }
                        cache.saveJsonArray("categories_all", JSONArray(categories))
                        toast("Deleted ${chosenList.size} categories")
                        refreshAll(showToast = false, force = true)
                    } catch (ex: Exception) {
                        toast("Delete failed: ${ex.message}")
                    }
                }
            }
            if (lockedTargets.isNotEmpty()) {
                val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
                val (pwTil, pwEd) = UiKit.inputBox(context, palette, "Folder password for ${lockedTargets.first()}", password = true)
                box.addView(pwTil)
                UiKit.frostedDialog(
                    context,
                    palette,
                    "Protected Folder Delete",
                    box,
                    listOf(
                        UiKit.FrostedAction("Cancel", palette.cardAlt) {},
                        UiKit.FrostedAction("Verify & Delete", palette.rose) {
                            val fpw = pwEd.text?.toString().orEmpty()
                            if (fpw.isEmpty()) toast("Folder password required")
                            else executeCatDeletes(fpw)
                        },
                    ),
                )
            } else {
                UiKit.showFrostedConfirm(
                    ctx = context,
                    p = palette,
                    title = "Confirm Delete",
                    message = "Delete ${chosenList.size} selected categories? Any files inside them will move safely to General.",
                    confirmLabel = "Delete All",
                    confirmColor = palette.rose,
                ) {
                    executeCatDeletes("")
                }
            }
        }
    }

    private fun promptUnlockScope(
        scopeType: String,
        scopeKey: String,
        label: String,
        targetCat: String,
        targetSub: String = "ALL",
        onUnlocked: (() -> Unit)? = null,
    ) {
        val p = palette
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Password for $label", password = true)
        box.addView(pwTil)
        UiKit.frostedDialog(
            context,
            p,
            "Unlock Protected Folder",
            box,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Unlock", p.amber) {
                    val pw = pwEd.text?.toString().orEmpty()
                    if (pw.isEmpty()) {
                        toast("Enter folder password")
                        return@FrostedAction
                    }
                    scope.launch {
                        try {
                            val tok = withContext(Dispatchers.IO) { api.unlockFolder(scopeType, scopeKey, pw) }
                            if (tok.isBlank()) throw IllegalStateException("Unlock failed")
                            relockClosedScopes(keepCat = targetCat, keepSub = targetSub)
                            unlockedScopeTokens[scopePair(scopeType, scopeKey)] = tok
                            syncApiFolderTokens()
                            selectedCat = targetCat
                            selectedSubCat = targetSub
                            renderCurrentTab()
                            refreshAll(showToast = false, force = true)
                            onUnlocked?.invoke()
                            toast("Unlocked $label")
                        } catch (ex: Exception) {
                            toast("Unlock failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openFolderLockManagerDialog(presetCat: String? = null, presetSub: String? = null) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val folders = allKnownFolders()
        if (folders.isEmpty()) {
            toast("No categories yet")
            return
        }
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val scopeOpts = listOf("Category Folder", "Sub-Category Folder")
        val scopeSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, scopeOpts)
            if (!presetSub.isNullOrBlank()) setSelection(1)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = d(8) }
        }
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            val idx = folders.indexOfFirst { it.equals(presetCat, true) }
            if (idx >= 0) setSelection(idx)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = d(8) }
        }
        val subSpin = Spinner(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = d(8) }
        }
        val statusTv = TextView(context).apply {
            textSize = 12.5f
            setTextColor(p.cyan)
            setPadding(0, d(2), 0, d(8))
        }
        val actSpin = Spinner(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = d(8) }
        }
        val (curTil, curEd) = UiKit.inputBox(context, p, "Current Folder Password", password = true)
        val (newTil, newEd) = UiKit.inputBox(context, p, "New Folder Password (min 4 chars)", password = true)
        val (cfmTil, cfmEd) = UiKit.inputBox(context, p, "Confirm New Password", password = true)

        var activeSubs = emptyList<String>()
        var activeActions = listOf("set")
        fun syncActionFields() {
            val act = activeActions.getOrElse(actSpin.selectedItemPosition) { "set" }
            val needsCur = (act == "change" || act == "remove") && !ownerUnlockedAll
            val needsNew = act == "set" || act == "change"
            curTil.visibility = if (needsCur) View.VISIBLE else View.GONE
            newTil.visibility = if (needsNew) View.VISIBLE else View.GONE
            cfmTil.visibility = if (needsNew) View.VISIBLE else View.GONE
        }
        fun syncLockUi() {
            val isSub = scopeSpin.selectedItemPosition == 1
            val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            activeSubs = subCatsFor(cat)
            subSpin.visibility = if (isSub) View.VISIBLE else View.GONE
            subSpin.adapter = UiKit.spinnerAdapter(context, p, activeSubs.ifEmpty { listOf("(No sub-categories)") })
            if (isSub && !presetSub.isNullOrBlank()) {
                val si = activeSubs.indexOfFirst { it.equals(presetSub, true) }
                if (si >= 0) subSpin.setSelection(si)
            }
            val sub = activeSubs.getOrElse(subSpin.selectedItemPosition) { "" }
            val locked = if (isSub) (sub.isNotBlank() && isScopeLocked("subcategory", subScopeKey(cat, sub))) else isScopeLocked("category", cat)
            statusTv.text = if (isSub && sub.isBlank()) "No sub-categories under $cat" else if (locked) "Status: Protected with Password" else "Status: Unprotected"
            activeActions = if (locked) listOf("change", "remove") else listOf("set")
            val labels = if (locked) listOf("Change Folder Password", "Remove Folder Password") else listOf("Set Folder Password")
            actSpin.adapter = UiKit.spinnerAdapter(context, p, labels)
            syncActionFields()
        }
        scopeSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncLockUi()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        catSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncLockUi()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        subSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncLockUi()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        actSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncActionFields()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncLockUi()

        listOf(scopeSpin, catSpin, subSpin, statusTv, actSpin, curTil, newTil, cfmTil).forEach { box.addView(it) }
        UiKit.frostedDialog(
            context,
            p,
            "Folder Password Lock",
            box,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save", p.cyan) {
                    val isSub = scopeSpin.selectedItemPosition == 1
                    val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                    val sub = activeSubs.getOrElse(subSpin.selectedItemPosition) { "" }
                    if (isSub && sub.isBlank()) {
                        toast("Select a sub-category")
                        return@FrostedAction
                    }
                    val stype = if (isSub) "subcategory" else "category"
                    val skey = if (isSub) subScopeKey(cat, sub) else cat
                    val act = activeActions.getOrElse(actSpin.selectedItemPosition) { "set" }
                    val newPw = newEd.text?.toString().orEmpty()
                    if (act == "set" || act == "change") {
                        if (newPw.length < 4) { toast("Password must be at least 4 characters"); return@FrostedAction }
                        if (newPw != cfmEd.text?.toString().orEmpty()) { toast("Passwords do not match"); return@FrostedAction }
                    }
                    scope.launch {
                        try {
                            val res = withContext(Dispatchers.IO) {
                                api.manageFolderLock(stype, skey, act, curEd.text?.toString().orEmpty(), newPw)
                            }
                            parseFolderLocks(res.opt("folder_locks"))
                            unlockedScopeTokens.remove(scopePair(stype, skey))
                            syncApiFolderTokens()
                            renderCurrentTab()
                            refreshAll(showToast = false, force = true)
                            toast(res.optString("message", "Folder lock updated"))
                        } catch (ex: Exception) {
                            toast("Failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openBatchMoveDialog() {
        val selected = vaultAdapter?.selectedDocs().orEmpty()
        if (selected.isEmpty()) return
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val folders = allKnownFolders()
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val subSpin = Spinner(context)
        var subOpts = listOf("None")
        fun syncSubs() {
            val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            subOpts = listOf("None") + subCatsFor(cat)
            subSpin.adapter = UiKit.spinnerAdapter(context, p, subOpts)
        }
        catSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncSubs()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncSubs()
        box.addView(catSpin)
        box.addView(subSpin)

        UiKit.frostedDialog(
            context,
            p,
            "Move ${selected.size} Files",
            box,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Move", p.indigo) {
                    val destCat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                    val destSub = if (subSpin.selectedItemPosition > 0) subOpts.getOrElse(subSpin.selectedItemPosition) { "" } else ""
                    scope.launch {
                        try {
                            withContext(Dispatchers.IO) {
                                for (doc in selected) {
                                    api.updateDocumentMeta(
                                        docUid = doc.getString("doc_uid"),
                                        title = doc.optString("title"),
                                        category = destCat,
                                        subCategory = destSub,
                                        issueDate = doc.optString("issue_date"),
                                        expiryDate = doc.optString("expiry_date"),
                                    )
                                }
                            }
                            vaultAdapter?.clearSelection()
                            toast("Moved ${selected.size} files")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Move error: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun sanitizeUniqueFilename(rawName: String, fallbackUid: String, ext: String, used: MutableSet<String>): String {
        val cleaned = rawName.trim().replace(Regex("""[<>:"/\\|?*\x00-\x1F]+"""), "_").trim('.', ' ')
        val base = cleaned.ifBlank { fallbackUid }
        val dotIdx = base.lastIndexOf('.')
        val stem = (if (dotIdx > 0) base.substring(0, dotIdx) else base).ifBlank { fallbackUid }.take(120)
        val suffix = if (dotIdx > 0) base.substring(dotIdx) else ext
        var cand = "$stem$suffix"
        var n = 2
        while (!used.add(cand.lowercase())) {
            cand = "$stem ($n)$suffix"
            n++
        }
        return cand
    }

    private fun setTopTransferProgress(pct: Int) {
        if (!::rootLayout.isInitialized || !::topProgressRing.isInitialized) return
        rootLayout.post {
            topProgressRing.palette = palette
            topProgressRing.visibility = View.VISIBLE
            topProgressRing.progressPct = pct.coerceIn(0, 100)
        }
    }

    private fun beginTransferProgress(): Int {
        transferRingGen += 1
        val gen = transferRingGen
        setTopTransferProgress(0)
        return gen
    }

    private fun finishTransferProgress(gen: Int, ok: Boolean = true) {
        if (!::rootLayout.isInitialized || !::topProgressRing.isInitialized) return
        rootLayout.post {
            if (gen != transferRingGen) return@post
            if (ok) {
                topProgressRing.progressPct = 100
                rootLayout.postDelayed({
                    if (gen == transferRingGen) topProgressRing.visibility = View.GONE
                }, 2200L)
            } else {
                topProgressRing.visibility = View.GONE
            }
        }
    }

    private fun batchDownloadSelected() {
        val selected = vaultAdapter?.selectedDocs().orEmpty()
        if (selected.isEmpty()) return
        val rGen = beginTransferProgress()
        scope.launch {
            var count = 0
            try {
                withContext(Dispatchers.IO) {
                    val used = linkedSetOf<String>()
                    val totalSel = maxOf(1, selected.size)
                    for ((idxD, doc) in selected.withIndex()) {
                        val uid = doc.getString("doc_uid")
                        val bytes = cache.getDocOrFetch(uid, api) { itemPct ->
                            val overall = (((idxD + (itemPct / 100.0)) * 100.0) / totalSel).toInt()
                            setTopTransferProgress(overall)
                        }
                        val fname = sanitizeUniqueFilename(
                            doc.optString("original_name", "$uid.bin"),
                            uid,
                            doc.optString("ext", ""),
                            used,
                        )
                        saveBytesToDownloads(fname, bytes)
                        count++
                        setTopTransferProgress((count * 100) / totalSel)
                    }
                }
                finishTransferProgress(rGen, ok = true)
                vaultAdapter?.clearSelection()
                toast("Saved $count files to Downloads")
            } catch (ex: Exception) {
                finishTransferProgress(rGen, ok = false)
                toast("Download error: ${ex.message}")
            }
        }
    }

    private fun confirmBatchDeleteSelected() {
        val selected = vaultAdapter?.selectedDocs().orEmpty()
        if (selected.isEmpty()) return
        UiKit.showFrostedConfirm(
            ctx = context,
            p = palette,
            title = "Delete Files",
            message = "Permanently delete ${selected.size} selected files?",
            confirmLabel = "Delete All",
            confirmColor = palette.rose,
        ) {
            scope.launch {
                try {
                    withContext(Dispatchers.IO) {
                        for (doc in selected) api.deleteDocument(doc.getString("doc_uid"))
                    }
                    vaultAdapter?.clearSelection()
                    toast("Deleted ${selected.size} files")
                    refreshAll(showToast = false, force = true)
                } catch (ex: Exception) {
                    toast("Delete failed: ${ex.message}")
                }
            }
        }
    }

    private fun openUploadConfirmDialog(filename: String, bytes: ByteArray) {
        openMultiUploadConfirmDialog(listOf(filename to bytes))
    }

    private fun openMultiUploadConfirmDialog(files: List<Pair<String, ByteArray>>) {
        if (files.isEmpty()) return
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val isSingle = files.size == 1
        val firstName = files.first().first
        val defaultTitle = firstName.substringBeforeLast(".").ifBlank { "Document" }
        val summaryTv = TextView(context).apply {
            text = if (isSingle) "File: $firstName" else "${files.size} files selected: ${files.take(3).joinToString(", ") { it.first }}${if (files.size > 3) " (+${files.size - 3} more)" else ""}"
            textSize = 12f
            setTextColor(p.cyan)
            setPadding(0, 0, 0, d(8))
        }
        col.addView(summaryTv)
        val (tTil, tEd) = UiKit.inputBox(
            context,
            p,
            if (isSingle) "Document Name" else "Optional Title Prefix (blank = filenames)",
            if (isSingle) defaultTitle else "",
        )
        col.addView(tTil)

        val folders = allKnownFolders()
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            val preIdx = folders.indexOfFirst { it.equals(selectedCat, ignoreCase = true) }
            if (preIdx >= 0) setSelection(preIdx)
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
        var activeSubOpts = listOf("Optional Sub-Category")
        fun syncUploadSubSpin() {
            val chosen = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            val subs = subCatsFor(chosen)
            activeSubOpts = listOf(if (subs.isEmpty()) "No Sub-Categories" else "Optional Sub-Category") + subs
            subSpin.adapter = UiKit.spinnerAdapter(context, p, activeSubOpts)
        }
        catSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncUploadSubSpin()
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncUploadSubSpin()
        col.addView(subSpin)

        val (iTil, iEd) = UiKit.inputBox(context, p, "Issue Date (optional)")
        val (eTil, eEd) = UiKit.inputBox(context, p, "Expiry Date (optional)")
        iEd.setOnClickListener { showDatePicker(iEd) }
        eEd.setOnClickListener { showDatePicker(eEd) }
        col.addView(iTil)
        col.addView(eTil)

        fun performUpload(cat: String, subCat: String, prefix: String, issueD: String, expD: String) {
            val rGen = beginTransferProgress()
            val upRing = UiKit.CircularProgressRingView(context, 48).apply { palette = p; progressPct = 0 }
            val upStatusTv = TextView(context).apply {
                text = "Preparing upload..."
                textSize = 13f
                typeface = UiKit.fontSemiBold(context)
                setTextColor(p.text)
                setPadding(d(12), 0, 0, 0)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val progRow = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(d(4), d(6), d(4), d(6))
                addView(upRing)
                addView(upStatusTv)
            }
            val progDlg = UiKit.frostedDialog(
                context,
                p,
                "Uploading ${files.size} File(s)",
                progRow,
                emptyList(),
                cancelable = false,
            )
            scope.launch {
                var okCount = 0
                try {
                    withContext(Dispatchers.IO) {
                        val totalF = maxOf(1, files.size)
                        for ((idxF, pair) in files.withIndex()) {
                            val (fname, rawBytes) = pair
                            val stem = fname.substringBeforeLast(".").ifBlank { "Document" }
                            val docTitle = if (isSingle) prefix.ifBlank { stem } else if (prefix.isNotBlank()) "$prefix — $stem" else stem
                            val dObj = api.uploadDocument(
                                filename = fname,
                                title = docTitle,
                                category = cat,
                                bytes = rawBytes,
                                subCategory = subCat,
                                issueDate = issueD,
                                expiryDate = expD,
                                onProgress = { itemPct ->
                                    val overall = (((idxF + (itemPct / 100.0)) * 100.0) / totalF).toInt().coerceIn(0, 100)
                                    setTopTransferProgress(overall)
                                    rootLayout.post {
                                        upRing.progressPct = overall
                                        upStatusTv.text = "$fname (${idxF + 1}/$totalF) · $overall%"
                                    }
                                },
                            )
                            cache.putDoc(dObj.getString("doc_uid"), rawBytes)
                            okCount++
                        }
                    }
                    try { progDlg.dismiss() } catch (_: Exception) {}
                    finishTransferProgress(rGen, ok = true)
                    selectedCat = cat
                    toast("Uploaded $okCount file(s)")
                    refreshAll(showToast = false, force = true)
                } catch (ex: Exception) {
                    try { progDlg.dismiss() } catch (_: Exception) {}
                    finishTransferProgress(rGen, ok = false)
                    toast("Upload failed ($okCount/${files.size}): ${ex.message}")
                    if (okCount > 0) refreshAll(showToast = false, force = true)
                }
            }
        }

        UiKit.frostedDialog(
            context,
            p,
            if (isSingle) "Upload File" else "Upload ${files.size} Files",
            col,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Upload", p.cyan) {
                    val prefix = tEd.text?.toString()?.trim().orEmpty()
                    val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                    val subCat = if (subSpin.selectedItemPosition > 0) activeSubOpts.getOrElse(subSpin.selectedItemPosition) { "" } else ""
                    val issueD = iEd.text?.toString()?.trim().orEmpty()
                    val expD = eEd.text?.toString()?.trim().orEmpty()
                    if (!isFolderAccessible(cat, "")) {
                        promptUnlockScope("category", cat, cat, targetCat = cat, targetSub = "ALL") {
                            performUpload(cat, subCat, prefix, issueD, expD)
                        }
                        return@FrostedAction
                    }
                    if (subCat.isNotBlank() && isScopeLocked("subcategory", subScopeKey(cat, subCat)) && !isFolderAccessible(cat, subCat)) {
                        promptUnlockScope("subcategory", subScopeKey(cat, subCat), "$cat / $subCat", targetCat = cat, targetSub = subCat) {
                            performUpload(cat, subCat, prefix, issueD, expD)
                        }
                        return@FrostedAction
                    }
                    performUpload(cat, subCat, prefix, issueD, expD)
                },
            ),
        )
    }

    private fun openEditDocDialog(doc: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (tTil, tEd) = UiKit.inputBox(context, p, "Document Name", doc.optString("title"))
        col.addView(tTil)

        val folders = allKnownFolders()
        val curCat = doc.optString("category", "General")
        val catIdx = folders.indexOfFirst { it.equals(curCat, ignoreCase = true) }.coerceAtLeast(0)
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            setSelection(catIdx)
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
        var subOpts = listOf("None")
        fun syncEditSubs(initial: Boolean = false) {
            val chosen = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            val list = subCatsFor(chosen).toMutableList()
            if (initial && curSub.isNotBlank() && list.none { it.equals(curSub, ignoreCase = true) }) {
                list.add(curSub)
            }
            subOpts = listOf("None") + list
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

        UiKit.frostedDialog(
            context,
            p,
            "Edit File Details",
            col,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save", p.cyan) {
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
                            toast("Saved")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Update failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openDocViewer(doc: JSONObject) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val uid = doc.getString("doc_uid")
        val ext = doc.optString("ext", "").lowercase()
        val isPdf = ext == ".pdf"
        val isTxt = ext == ".txt"
        var page = 1

        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val statusLbl = TextView(context).apply {
            text = "Loading..."
            setTextColor(p.cyan)
            textSize = 12f
            typeface = UiKit.fontSemiBold(context)
            gravity = Gravity.CENTER
            setPadding(0, d(4), 0, d(6))
        }
        box.addView(statusLbl)

        val zoomView = UiKit.PinchZoomImageView(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(400))
        }
        val txtView = TextView(context).apply {
            setTextColor(p.text)
            textSize = 13f
            typeface = UiKit.fontRegular(context)
            visibility = View.GONE
            setPadding(d(8), d(8), d(8), d(8))
        }
        box.addView(zoomView)
        box.addView(txtView)

        val pageBar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            visibility = if (isPdf) View.VISIBLE else View.GONE
            setPadding(0, d(8), 0, 0)
        }
        val prevBtn = UiKit.pillBtn(context, "Prev", p.cardAlt, p.text, compact = true)
        val pageLbl = TextView(context).apply {
            text = "  Page 1  "
            setTextColor(p.text)
            typeface = UiKit.fontSemiBold(context)
        }
        val nextBtn = UiKit.pillBtn(context, "Next", p.cardAlt, p.text, compact = true)
        pageBar.addView(prevBtn)
        pageBar.addView(pageLbl)
        pageBar.addView(nextBtn)
        box.addView(pageBar)

        fun loadPage(pg: Int) {
            statusLbl.text = if (isPdf) "Page $pg" else "Loading..."
            scope.launch {
                try {
                    if (isTxt) {
                        val raw = withContext(Dispatchers.IO) { cache.getDocOrFetch(uid, api) }
                        zoomView.visibility = View.GONE
                        txtView.visibility = View.VISIBLE
                        txtView.text = raw.toString(Charsets.UTF_8)
                        statusLbl.text = doc.optString("title")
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
                        } ?: throw IllegalStateException("Could not decode preview")
                        zoomView.setBitmap(bmp)
                        statusLbl.text = "Pinch to zoom · Double-tap to fit"
                        pageLbl.text = "  Page $pg  "
                    }
                } catch (ex: Exception) {
                    statusLbl.text = "Error: ${ex.message}"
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

        UiKit.frostedDialog(
            context,
            p,
            doc.optString("title", uid),
            box,
            listOf(
                UiKit.FrostedAction("Share", p.cardAlt) { shareDocExternal(doc) },
                UiKit.FrostedAction("Studio", p.indigo) { jumpToStudio(doc) },
                UiKit.FrostedAction("Close", p.cyan) {},
            ),
        )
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
        val rGen = beginTransferProgress()
        scope.launch {
            try {
                val bytes = withContext(Dispatchers.IO) {
                    cache.getDocOrFetch(uid, api) { pct -> setTopTransferProgress(pct) }
                }
                finishTransferProgress(rGen, ok = true)
                val msg = saveBytesToDownloads(orig, bytes)
                toast(msg)
            } catch (ex: Exception) {
                finishTransferProgress(rGen, ok = false)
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

    private fun confirmDeleteDoc(doc: JSONObject) {
        UiKit.showFrostedConfirm(
            ctx = context,
            p = palette,
            title = "Delete File",
            message = "Permanently delete '${doc.optString("title")}'?",
            confirmLabel = "Delete",
            confirmColor = palette.rose,
        ) {
            scope.launch {
                try {
                    withContext(Dispatchers.IO) { api.deleteDocument(doc.getString("doc_uid")) }
                    toast("Deleted")
                    refreshAll(showToast = false, force = true)
                } catch (ex: Exception) {
                    toast("Delete failed: ${ex.message}")
                }
            }
        }
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 2: 3D FROSTED ID CARD (Swipe-to-Flip + Portrait Mode) & CLEAN PROFILE
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildCardTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
        }

        val cardView = UiKit.Cr80IdCardView(context, compactMode = true).apply {
            palette = p
            customer = this@CustomerVaultPresenter.customer
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(14) }
        }
        cardView.onChangePhotoClick = { openIdPhotoChooser(cardView) }
        cardView.onCardTap = { openPortraitIdShowcase(cardView) }
        col.addView(cardView)

        // Member Profile Frosted Section (Shows ONLY filled details, zero lock/admin hints)
        val profCard = UiKit.card(context, p, 18).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
        }
        val pCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(16), d(16), d(16))
        }
        pCol.addView(TextView(context).apply {
            text = "Profile"
            textSize = 16f
            typeface = UiKit.fontBold(context)
            setTextColor(p.text)
            setPadding(0, 0, 0, d(10))
        })

        var fatherStr = customer.optString("father_name").trim()
        var motherStr = customer.optString("mother_name").trim()
        val cfArr = customer.optJSONArray("custom_fields") ?: JSONArray()
        if (fatherStr.isBlank() || motherStr.isBlank()) {
            for (i in 0 until cfArr.length()) {
                val cf = cfArr.optJSONObject(i) ?: continue
                val ck = cf.optString("key").trim().lowercase()
                val cv = cf.optString("value").trim()
                if (cv.isBlank()) continue
                if (fatherStr.isBlank() && (ck.contains("father") || ck.contains("s/o") || ck.contains("d/o"))) fatherStr = cv
                else if (motherStr.isBlank() && ck.contains("mother")) motherStr = cv
            }
        }

        val corePairs = linkedMapOf(
            "user_id" to ("User ID" to customer.optString("user_id").trim()),
            "full_name" to ("Full Name" to customer.optString("full_name").trim()),
            "father_name" to ("Father's Name" to fatherStr),
            "mother_name" to ("Mother's Name" to motherStr),
            "phone" to ("Mobile" to customer.optString("phone").trim()),
            "dob" to ("Date of Birth" to customer.optString("dob").trim()),
            "email" to ("Email" to customer.optString("email").trim()),
            "address" to ("Address" to customer.optString("address").trim()),
            "blood_group" to ("Blood Group" to customer.optString("blood_group").trim()),
        )
        val defaultOrd = listOf("user_id", "full_name", "father_name", "mother_name", "phone", "dob", "email", "address", "blood_group")
        val savedOrdArr = customer.optJSONArray("profile_order")
        val finalOrd = mutableListOf<String>()
        if (savedOrdArr != null) {
            for (i in 0 until savedOrdArr.length()) {
                val k = savedOrdArr.optString(i).trim()
                if (k in corePairs && k !in finalOrd) finalOrd.add(k)
            }
        }
        defaultOrd.forEach { if (it !in finalOrd) finalOrd.add(it) }

        val fields = mutableListOf<Pair<String, String>>()
        finalOrd.forEach { key ->
            val (lbl, valStr) = corePairs[key] ?: return@forEach
            if (valStr.isNotBlank() && valStr != "null") {
                fields.add(lbl to valStr)
            }
        }
        for (i in 0 until cfArr.length()) {
            val cf = cfArr.optJSONObject(i) ?: continue
            val k = cf.optString("key").trim()
            val v = cf.optString("value").trim()
            if (k.isNotBlank() && v.isNotBlank()) fields.add(k to v)
        }

        fields.forEach { (lbl, valStr) ->
            val tile = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                background = UiKit.frostedSurfaceDrawable(context, p, p.cyan, 12, 0.08f)
                setPadding(d(12), d(9), d(12), d(9))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(7) }
            }
            tile.addView(TextView(context).apply {
                text = lbl.uppercase()
                textSize = 10f
                letterSpacing = 0.08f
                typeface = UiKit.fontBold(context)
                setTextColor(p.cyan)
            })
            tile.addView(TextView(context).apply {
                text = valStr
                textSize = 14f
                typeface = UiKit.fontSemiBold(context)
                setTextColor(p.text)
                setPadding(0, d(2), 0, 0)
            })
            pCol.addView(tile)
        }

        val btnRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(6) }
        }
        btnRow.addView(UiKit.pillBtn(context, "Edit Profile", p.indigo, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            setOnClickListener { openEditProfileDialog() }
        })
        btnRow.addView(UiKit.pillBtn(context, "Password", p.cardAlt, p.cyan, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { openChangePasswordDialog() }
        })
        pCol.addView(btnRow)
        profCard.addView(pCol)
        col.addView(profCard)

        // Expand-on-Tap Recent Activity Button & Local Backup Export
        val utilCard = UiKit.card(context, p, 18)
        val uCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(14), d(14), d(14))
        }
        uCol.addView(UiKit.pillBtn(context, "Recent Activity", p.cardAlt, p.text).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener { openRecentActivityDialog() }
        })
        uCol.addView(UiKit.pillBtn(context, "Export Local Backup (.zip)", p.emerald, Color.WHITE).apply {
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
        utilCard.addView(uCol)
        col.addView(utilCard)

        scroll.addView(col)
        return scroll
    }

    private fun openPortraitIdShowcase(sourceCard: UiKit.Cr80IdCardView? = null) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val wrap = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(d(4), d(6), d(4), d(6))
        }
        val bigCard = UiKit.Cr80IdCardView(context, compactMode = false, portraitMode = true).apply {
            palette = p
            customer = this@CustomerVaultPresenter.customer
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        bigCard.onChangePhotoClick = {
            openIdPhotoChooser(bigCard) {
                sourceCard?.customer = this@CustomerVaultPresenter.customer
            }
        }
        wrap.addView(bigCard)
        wrap.addView(TextView(context).apply {
            text = "Swipe card left or right to flip"
            textSize = 12f
            typeface = UiKit.fontRegular(context)
            setTextColor(p.muted)
        })
        UiKit.frostedDialog(
            context,
            p,
            "Digital ID Card",
            wrap,
            listOf(UiKit.FrostedAction("Done", p.indigo) {}),
        )
    }

    private fun openIdPhotoChooser(cardView: UiKit.Cr80IdCardView, onUpdated: (() -> Unit)? = null) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        lateinit var dlg: android.app.Dialog

        val optUpload = UiKit.pillBtn(context, "Upload New Photo", p.cyan).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener {
                dlg.dismiss()
                requestGalleryPick { _, bytes -> uploadIdCardPhoto(bytes, cardView, onUpdated) }
            }
        }
        val optCamera = UiKit.pillBtn(context, "Take Photo with Camera", p.indigo).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(8) }
            setOnClickListener {
                dlg.dismiss()
                requestCameraCapture { _, bytes -> uploadIdCardPhoto(bytes, cardView, onUpdated) }
            }
        }
        val optVault = UiKit.pillBtn(context, "Choose from Vault Photos", p.emerald).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
            setOnClickListener {
                dlg.dismiss()
                openPickPhotoFromVaultDialog(cardView, onUpdated)
            }
        }
        col.addView(optUpload)
        col.addView(optCamera)
        col.addView(optVault)

        dlg = UiKit.frostedDialog(
            context,
            p,
            "Change Profile Photo",
            col,
            listOf(UiKit.FrostedAction("Cancel", p.cardAlt) {}),
        )
    }

    private fun openPickPhotoFromVaultDialog(cardView: UiKit.Cr80IdCardView, onUpdated: (() -> Unit)? = null) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val imgDocs = syncedDocs().filter {
            val e = it.optString("ext").lowercase()
            e in setOf(".png", ".jpg", ".jpeg", ".webp")
        }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        if (imgDocs.isEmpty()) {
            col.addView(TextView(context).apply {
                text = "No image files available in your Vault yet."
                setTextColor(p.muted)
                textSize = 13.5f
                setPadding(d(4), d(8), d(4), d(8))
            })
            UiKit.frostedDialog(context, p, "Vault Photos", col, listOf(UiKit.FrostedAction("Close", p.cardAlt) {}))
            return
        }
        lateinit var dlg: android.app.Dialog
        for (doc in imgDocs) {
            val row = UiKit.pillBtn(context, doc.optString("title", doc.optString("doc_uid")), p.cardAlt, p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
                setOnClickListener {
                    dlg.dismiss()
                    val uid = doc.optString("doc_uid")
                    val bytes = cache.getDocOrNull(uid)
                    if (bytes != null) {
                        uploadIdCardPhoto(bytes, cardView, onUpdated)
                    } else {
                        scope.launch {
                            try {
                                val fetched = withContext(Dispatchers.IO) { cache.getDocOrFetch(uid, api) }
                                uploadIdCardPhoto(fetched, cardView, onUpdated)
                            } catch (ex: Exception) {
                                toast("Failed: ${ex.message}")
                            }
                        }
                    }
                }
            }
            col.addView(row)
        }
        dlg = UiKit.frostedDialog(context, p, "Select Photo", col, listOf(UiKit.FrostedAction("Cancel", p.cardAlt) {}))
    }

    private fun openRecentActivityDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        if (recentActivity.isEmpty()) {
            col.addView(TextView(context).apply {
                text = "No recent activity logged."
                setTextColor(p.muted)
                setPadding(d(4), d(8), d(4), d(8))
            })
        } else {
            for (log in recentActivity.take(15)) {
                val card = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    background = UiKit.frostedSurfaceDrawable(context, p, p.cyan, 12, 0.08f)
                    setPadding(d(10), d(8), d(10), d(8))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = d(6) }
                }
                card.addView(TextView(context).apply {
                    text = log.optString("action")
                    textSize = 12.5f
                    typeface = UiKit.fontBold(context)
                    setTextColor(p.cyan)
                })
                card.addView(TextView(context).apply {
                    text = "${log.optString("detail")} · ${log.optString("created_at").take(16)}"
                    textSize = 11.5f
                    typeface = UiKit.fontRegular(context)
                    setTextColor(p.muted)
                })
                col.addView(card)
            }
        }
        UiKit.frostedDialog(context, p, "Recent Activity", col, listOf(UiKit.FrostedAction("Close", p.indigo) {}))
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
        val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts) ?: return null
        return try {
            val exif = android.media.ExifInterface(java.io.ByteArrayInputStream(bytes))
            val ori = exif.getAttributeInt(
                android.media.ExifInterface.TAG_ORIENTATION,
                android.media.ExifInterface.ORIENTATION_NORMAL,
            )
            val m = android.graphics.Matrix()
            when (ori) {
                android.media.ExifInterface.ORIENTATION_ROTATE_90 -> m.postRotate(90f)
                android.media.ExifInterface.ORIENTATION_ROTATE_180 -> m.postRotate(180f)
                android.media.ExifInterface.ORIENTATION_ROTATE_270 -> m.postRotate(270f)
                android.media.ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> m.preScale(-1f, 1f)
                android.media.ExifInterface.ORIENTATION_FLIP_VERTICAL -> m.preScale(1f, -1f)
                android.media.ExifInterface.ORIENTATION_TRANSPOSE -> { m.preScale(-1f, 1f); m.postRotate(270f) }
                android.media.ExifInterface.ORIENTATION_TRANSVERSE -> { m.preScale(-1f, 1f); m.postRotate(90f) }
                else -> return bmp
            }
            Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, m, true)
        } catch (_: Exception) {
            bmp
        }
    }

    private fun uploadIdCardPhoto(bytes: ByteArray, cardView: UiKit.Cr80IdCardView, onUpdated: (() -> Unit)? = null) {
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
                onUpdated?.invoke()
                toast("Profile photo updated")
                if (currentTab == 1) renderCurrentTab()
            } catch (ex: Exception) {
                toast("Photo upload failed: ${ex.message}")
            }
        }
    }

    private fun openEditProfileDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (uTil, uEd) = UiKit.inputBox(context, p, "User ID", customer.optString("user_id"))
        uEd.isEnabled = false
        col.addView(uTil)

        var initFather = customer.optString("father_name").trim()
        var initMother = customer.optString("mother_name").trim()
        val existingCf = customer.optJSONArray("custom_fields") ?: JSONArray()
        if (initFather.isBlank() || initMother.isBlank()) {
            for (i in 0 until existingCf.length()) {
                val obj = existingCf.optJSONObject(i) ?: continue
                val ck = obj.optString("key").trim().lowercase()
                val cv = obj.optString("value").trim()
                if (cv.isBlank()) continue
                if (initFather.isBlank() && (ck.contains("father") || ck.contains("s/o") || ck.contains("d/o"))) initFather = cv
                else if (initMother.isBlank() && ck.contains("mother")) initMother = cv
            }
        }

        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name *", customer.optString("full_name"))
        val (fnTil, fnEd) = UiKit.inputBox(context, p, "Father's Name", initFather)
        val (mnTil, mnEd) = UiKit.inputBox(context, p, "Mother's Name", initMother)
        val (phTil, phEd) = UiKit.inputBox(context, p, "Mobile Number", customer.optString("phone"))
        val (dbTil, dbEd) = UiKit.inputBox(context, p, "Date of Birth (YYYY-MM-DD)", customer.optString("dob"))
        dbEd.setOnClickListener { showDatePicker(dbEd) }
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address", customer.optString("address"))
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email", customer.optString("email"))
        val (bgTil, bgEd) = UiKit.inputBox(context, p, "Blood Group", customer.optString("blood_group"))

        val coreSpecs = linkedMapOf(
            "full_name" to nTil,
            "father_name" to fnTil,
            "mother_name" to mnTil,
            "phone" to phTil,
            "dob" to dbTil,
            "address" to adTil,
            "email" to emTil,
            "blood_group" to bgTil,
        )
        val defCoreOrd = listOf("full_name", "father_name", "mother_name", "phone", "dob", "address", "email", "blood_group")
        val savedOrdArr = customer.optJSONArray("profile_order")
        val orderedCoreKeys = mutableListOf<String>()
        if (savedOrdArr != null) {
            for (i in 0 until savedOrdArr.length()) {
                val k = savedOrdArr.optString(i).trim()
                if (k in coreSpecs && k !in orderedCoreKeys) orderedCoreKeys.add(k)
            }
        }
        defCoreOrd.forEach { if (it !in orderedCoreKeys) orderedCoreKeys.add(it) }

        col.addView(TextView(context).apply {
            text = "Profile Fields (Use ↑ / ↓ to arrange)"
            textSize = 12.5f
            typeface = UiKit.fontBold(context)
            setTextColor(p.cyan)
            setPadding(0, d(6), 0, d(6))
        })

        val coreListLayout = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val coreRowPairs = mutableListOf<Pair<String, View>>()

        fun rebuildCoreLayout() {
            coreListLayout.removeAllViews()
            coreRowPairs.forEach { (_, vw) -> coreListLayout.addView(vw) }
        }

        fun moveCoreRow(keyName: String, delta: Int) {
            val idx = coreRowPairs.indexOfFirst { it.first == keyName }
            val nxt = idx + delta
            if (idx < 0 || nxt < 0 || nxt >= coreRowPairs.size) return
            val tmp = coreRowPairs[idx]
            coreRowPairs[idx] = coreRowPairs[nxt]
            coreRowPairs[nxt] = tmp
            rebuildCoreLayout()
        }

        orderedCoreKeys.forEach { keyName ->
            val inputWrap = coreSpecs[keyName] ?: return@forEach
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(4) }
            }
            inputWrap.layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                rightMargin = d(4)
            }
            val upBtn = UiKit.pillBtn(context, "↑", p.cardAlt, p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { rightMargin = d(3) }
                setOnClickListener { moveCoreRow(keyName, -1) }
            }
            val dnBtn = UiKit.pillBtn(context, "↓", p.cardAlt, p.text, compact = true).apply {
                setOnClickListener { moveCoreRow(keyName, 1) }
            }
            row.addView(inputWrap)
            row.addView(upBtn)
            row.addView(dnBtn)
            coreRowPairs.add(keyName to row)
        }
        rebuildCoreLayout()
        col.addView(coreListLayout)

        col.addView(TextView(context).apply {
            text = "Custom Fields (Arrange ↑ / ↓)"
            textSize = 13f
            typeface = UiKit.fontBold(context)
            setTextColor(p.cyan)
            setPadding(0, d(8), 0, d(6))
        })

        val cfListLayout = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val cfEntries = mutableListOf<Triple<View, android.widget.EditText, android.widget.EditText>>()

        fun rebuildCfLayout() {
            cfListLayout.removeAllViews()
            cfEntries.forEach { (vw, _, _) -> cfListLayout.addView(vw) }
        }

        fun moveCfEntry(entry: Triple<View, android.widget.EditText, android.widget.EditText>, delta: Int) {
            val idx = cfEntries.indexOf(entry)
            val nxt = idx + delta
            if (idx < 0 || nxt < 0 || nxt >= cfEntries.size) return
            val tmp = cfEntries[idx]
            cfEntries[idx] = cfEntries[nxt]
            cfEntries[nxt] = tmp
            rebuildCfLayout()
        }

        fun addCustomFieldRow(kVal: String = "", vVal: String = "") {
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                background = UiKit.frostedSurfaceDrawable(context, p, p.cyan, 12, 0.08f)
                setPadding(d(10), d(8), d(10), d(8))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { bottomMargin = d(8) }
            }
            val (kTil, kEd) = UiKit.inputBox(context, p, "Label", kVal)
            val (vTil, vEd) = UiKit.inputBox(context, p, "Value", vVal)
            val actRow = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.END
            }
            val upBtn = UiKit.pillBtn(context, "↑", p.cardAlt, p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { rightMargin = d(6) }
            }
            val dnBtn = UiKit.pillBtn(context, "↓", p.cardAlt, p.text, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { rightMargin = d(6) }
            }
            val delBtn = UiKit.pillBtn(context, "Remove", p.rose, Color.WHITE, compact = true)
            actRow.addView(upBtn); actRow.addView(dnBtn); actRow.addView(delBtn)
            row.addView(kTil); row.addView(vTil); row.addView(actRow)
            val triple = Triple(row as View, kEd as android.widget.EditText, vEd as android.widget.EditText)
            upBtn.setOnClickListener { moveCfEntry(triple, -1) }
            dnBtn.setOnClickListener { moveCfEntry(triple, 1) }
            delBtn.setOnClickListener {
                cfEntries.remove(triple)
                cfListLayout.removeView(row)
            }
            cfEntries.add(triple)
            cfListLayout.addView(row)
        }

        for (i in 0 until existingCf.length()) {
            val obj = existingCf.optJSONObject(i) ?: continue
            if (obj.optString("key").isNotBlank()) {
                addCustomFieldRow(obj.optString("key"), obj.optString("value"))
            }
        }
        col.addView(cfListLayout)
        col.addView(UiKit.pillBtn(context, "+ Add Field", p.emerald, Color.WHITE, compact = true).apply {
            setOnClickListener { addCustomFieldRow() }
        })

        UiKit.frostedDialog(
            context,
            p,
            "Edit Profile & Field Order",
            col,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save", p.indigo) {
                    val cfArr = JSONArray()
                    for ((_, kEd, vEd) in cfEntries) {
                        val k = kEd.text?.toString()?.trim().orEmpty()
                        if (k.isNotEmpty()) {
                            cfArr.put(JSONObject().put("key", k).put("value", vEd.text?.toString()?.trim().orEmpty()))
                        }
                    }
                    val ordArr = JSONArray()
                    ordArr.put("user_id")
                    coreRowPairs.forEach { (k, _) -> ordArr.put(k) }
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
                                    fatherName = fnEd.text?.toString().orEmpty(),
                                    motherName = mnEd.text?.toString().orEmpty(),
                                    profileOrder = ordArr,
                                    customFields = cfArr,
                                )
                            }
                            customer = updated
                            cache.updateSessionUser(updated)
                            cache.saveCustomerProfile(userIdKey(), updated)
                            toast("Profile & display order saved")
                            renderCurrentTab()
                        } catch (ex: Exception) {
                            toast("Profile error: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun openChangePasswordDialog() {
        val p = palette
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (cTil, cEd) = UiKit.inputBox(context, p, "Current Password", password = true)
        val (nTil, nEd) = UiKit.inputBox(context, p, "New Password (min 8 chars)", password = true)
        col.addView(cTil)
        col.addView(nTil)
        UiKit.frostedDialog(
            context,
            p,
            "Change Password",
            col,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Update", p.cyan) {
                    scope.launch {
                        try {
                            val newTok = withContext(Dispatchers.IO) {
                                api.changePassword(cEd.text?.toString().orEmpty(), nEd.text?.toString().orEmpty())
                            }
                            if (!newTok.isNullOrBlank()) {
                                cache.updateSessionToken(newTok)
                            }
                            toast("Password updated")
                        } catch (ex: Exception) {
                            toast("Error: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 3: DOCUMENT STUDIO (Fast Picker, 4-Corner Perspective Align, Save)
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
                toast("Load error: ${ex.message}")
            }
        }
    }

    private fun buildStudioTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
        }

        val editableDocs = syncedDocs().filter { !it.optString("ext").equals(".txt", ignoreCase = true) }
        if (editableDocs.isEmpty()) {
            col.addView(UiKit.card(context, p, 16).apply {
                addView(TextView(context).apply {
                    text = "Add or sync an image/PDF file first to edit in Studio."
                    typeface = UiKit.fontRegular(context)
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
        val activeDoc = editableDocs.first { it.optString("doc_uid") == studioSelectedDocUid }

        // Fast Frosted File Selector Bar (Category -> Sub-Category -> File + Direct Search)
        val pickBar = UiKit.card(context, p, 16).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val pickRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(d(12), d(10), d(12), d(10))
        }
        val pickTxt = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
            addView(TextView(context).apply {
                text = activeDoc.optString("title")
                textSize = 14f
                typeface = UiKit.fontBold(context)
                setTextColor(p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            addView(TextView(context).apply {
                text = listOfNotNull(activeDoc.optString("category"), activeDoc.optString("sub_category").takeIf { it.isNotBlank() }).joinToString(" › ")
                textSize = 11f
                typeface = UiKit.fontMono(context)
                setTextColor(p.cyan)
            })
        }
        pickRow.addView(pickTxt)
        pickRow.addView(UiKit.pillBtn(context, "Select File", p.cyan, Color.WHITE, compact = true).apply {
            setOnClickListener { openStudioDocPicker(editableDocs) }
        })
        pickBar.addView(pickRow)
        col.addView(pickBar)

        // Interactive Canvas: Crop Box + 4-Corner Perspective Align
        val cropView = UiKit.CropPreviewView(context).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, d(268))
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

        // Mode Switcher & Straighten Controls
        var pendingQuadPct: List<Pair<Float, Float>>? = null
        val toolRow = HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(10) }
        }
        val tInner = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        val btnBox = UiKit.pillBtn(context, "Box Crop", p.indigo, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = d(6) }
        }
        val btnQuad = UiKit.pillBtn(context, "Corner Align", p.cardAlt, p.cyan, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = d(6) }
        }
        val btnStraight = UiKit.pillBtn(context, "Straighten", p.emerald, Color.WHITE, compact = true).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = d(6) }
        }
        val btnIdRatio = UiKit.pillBtn(context, "ID Ratio", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = d(6) }
        }
        val btnReset = UiKit.pillBtn(context, "Reset", p.cardAlt, p.rose, compact = true)

        fun syncStudioCropModeUi() {
            val isQuad = cropView.editMode == UiKit.CropPreviewView.EditMode.PERSPECTIVE_QUAD
            UiKit.stylePillBtn(btnBox, if (!isQuad) p.indigo else p.cardAlt, if (!isQuad) Color.WHITE else p.text, compact = true)
            UiKit.stylePillBtn(btnQuad, if (isQuad) p.cyan else p.cardAlt, if (isQuad) Color.WHITE else p.cyan, compact = true)
            btnStraight.visibility = if (isQuad) View.VISIBLE else View.GONE
        }

        var resetRotSlider: (() -> Unit)? = null
        btnBox.setOnClickListener {
            cropView.editMode = UiKit.CropPreviewView.EditMode.CROP_RECT
            syncStudioCropModeUi()
        }
        btnQuad.setOnClickListener {
            cropView.editMode = UiKit.CropPreviewView.EditMode.PERSPECTIVE_QUAD
            syncStudioCropModeUi()
            toast("Drag all 4 corners and tap Straighten")
        }
        btnStraight.setOnClickListener {
            val captured = cropView.getQuadPct()
            if (cropView.applyPerspectivePreview()) {
                pendingQuadPct = captured
                resetRotSlider?.invoke()
                syncStudioCropModeUi()
                toast("Aligned preview")
            }
        }
        btnIdRatio.setOnClickListener {
            cropView.applyIdAspectCrop()
            syncStudioCropModeUi()
        }
        btnReset.setOnClickListener {
            pendingQuadPct = null
            resetRotSlider?.invoke()
            cropView.resetCrop()
            cropView.editMode = UiKit.CropPreviewView.EditMode.CROP_RECT
            syncStudioCropModeUi()
            loadStudioPreviewBitmap(activeDoc.optString("doc_uid"))
        }
        listOf(btnBox, btnQuad, btnStraight, btnIdRatio, btnReset).forEach { tInner.addView(it) }
        toolRow.addView(tInner)
        col.addView(toolRow)

        // Controls Card
        val ctrlCard = UiKit.card(context, p, 16)
        val cCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(14), d(14), d(14))
        }

        var chosenFmt = "jpg"
        cCol.addView(TextView(context).apply {
            text = "Output Format"
            setTextColor(p.muted)
            textSize = 12f
            typeface = UiKit.fontSemiBold(context)
            setPadding(0, 0, 0, d(6))
        })
        val fmtRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(4) }
        }
        val fmtBtns = linkedMapOf<String, TextView>()
        fun syncFmtUi() {
            fmtBtns.forEach { (fmt, b) ->
                val active = fmt == chosenFmt
                UiKit.stylePillBtn(b, if (active) p.cyan else p.cardAlt, if (active) Color.WHITE else p.text, compact = true)
            }
        }
        listOf("jpg", "png", "pdf").forEachIndexed { idx, fmt ->
            val b = UiKit.pillBtn(context, fmt.uppercase(), if (fmt == chosenFmt) p.cyan else p.cardAlt, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx < 2) rightMargin = d(6)
                }
                setOnClickListener {
                    chosenFmt = fmt
                    syncFmtUi()
                }
            }
            fmtBtns[fmt] = b
            fmtRow.addView(b)
        }
        syncFmtUi()
        cCol.addView(fmtRow)

        var rotDeg = 0
        val rotLabel = TextView(context).apply {
            text = "Rotate: 0°"
            setTextColor(p.text)
            typeface = UiKit.fontBold(context)
            setPadding(0, d(8), 0, d(4))
        }
        val rotSeek = SeekBar(context).apply {
            max = 360
            progress = 180
        }
        resetRotSlider = {
            rotDeg = 0
            rotSeek.progress = 180
            rotLabel.text = "Rotate: 0°"
        }
        fun applyRot(deg: Int) {
            rotDeg = deg.coerceIn(-180, 180)
            rotLabel.text = "Rotate: $rotDeg°"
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

        var br = 1.0; var ct = 1.0; var sat = 1.0; var sh = 1.0; var sm = 0.0
        fun addSlider(name: String, maxVal: Int, initVal: Int, fmtVal: (Int) -> String, onChange: (Int) -> Unit) {
            val tv = TextView(context).apply {
                text = "$name: ${fmtVal(initVal)}"
                setTextColor(p.text)
                textSize = 12.5f
                typeface = UiKit.fontSemiBold(context)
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
        addSlider("Saturation", 200, 100, { "$it%" }) {
            sat = it / 100.0
            cropView.saturation = sat.toFloat(); cropView.invalidate()
        }
        addSlider("Sharpness", 200, 100, { "$it%" }) { sh = it / 100.0 }
        addSlider("Smooth", 30, 0, { "%.1f".format(it / 10.0) }) { sm = it / 10.0 }

        var bw = false
        val bwSwitch = SwitchMaterial(context).apply {
            text = "Black & White Scan"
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

        val saveBtn = UiKit.pillBtn(context, "Save Document", p.emerald).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { topMargin = d(12) }
            setOnClickListener {
                val orderedOps = cropView.buildOrderedOps()
                val activeQuad = pendingQuadPct ?: cropView.getQuadPct()
                openStudioSaveDialog(
                    doc = activeDoc,
                    fmt = chosenFmt,
                    rotDeg = ((rotDeg % 360) + 360) % 360,
                    targetKb = kbEd.text?.toString()?.trim()?.toIntOrNull(),
                    cropPct = cropView.getCropPct(),
                    quadPct = activeQuad,
                    br = br,
                    ct = ct,
                    sat = sat,
                    sh = sh,
                    sm = sm,
                    bw = bw,
                    ops = orderedOps,
                )
            }
        }
        cCol.addView(saveBtn)

        ctrlCard.addView(cCol)
        col.addView(ctrlCard)
        scroll.addView(col)
        return scroll
    }

    private fun openStudioDocPicker(editableDocs: List<JSONObject>) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        var filterCat = "ALL"
        var filterSub = "ALL"
        var q = ""

        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (sTil, sEd) = UiKit.inputBox(context, p, "Search by document name...")
        box.addView(sTil)

        val catRowScroll = HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = d(6)
            }
        }
        val catRow = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        catRowScroll.addView(catRow)
        box.addView(catRowScroll)

        val subRowScroll = HorizontalScrollView(context).apply {
            isHorizontalScrollBarEnabled = false
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = d(8)
            }
        }
        val subRow = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        subRowScroll.addView(subRow)
        box.addView(subRowScroll)

        val listCol = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        box.addView(listCol)

        lateinit var dlg: android.app.Dialog

        fun rebuildList() {
            catRow.removeAllViews()
            subRow.removeAllViews()
            listCol.removeAllViews()

            val cats = listOf("ALL") + editableDocs.mapNotNull { it.optString("category").takeIf { c -> c.isNotBlank() } }.distinct()
            cats.forEach { cat ->
                catRow.addView(UiKit.pillBtn(context, cat, if (filterCat == cat) p.indigo else p.cardAlt, Color.WHITE, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = d(6) }
                    setOnClickListener {
                        filterCat = cat
                        filterSub = "ALL"
                        rebuildList()
                    }
                })
            }

            if (filterCat != "ALL") {
                val subs = editableDocs
                    .filter { it.optString("category").equals(filterCat, true) }
                    .mapNotNull { it.optString("sub_category").takeIf { s -> s.isNotBlank() } }
                    .distinct()
                if (subs.isNotEmpty()) {
                    subRowScroll.visibility = View.VISIBLE
                    (listOf("ALL") + subs).forEach { sc ->
                        subRow.addView(UiKit.pillBtn(context, sc, if (filterSub == sc) p.cyan else p.cardAlt, Color.WHITE, compact = true).apply {
                            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { rightMargin = d(6) }
                            setOnClickListener {
                                filterSub = sc
                                rebuildList()
                            }
                        })
                    }
                } else {
                    subRowScroll.visibility = View.GONE
                }
            } else {
                subRowScroll.visibility = View.GONE
            }

            val ql = q.trim().lowercase()
            val matches = editableDocs.filter { doc ->
                val cOk = ql.isNotEmpty() || filterCat == "ALL" || doc.optString("category").equals(filterCat, true)
                val sOk = ql.isNotEmpty() || filterSub == "ALL" || doc.optString("sub_category").equals(filterSub, true)
                val qOk = ql.isEmpty() || doc.optString("title").lowercase().contains(ql) || doc.optString("category").lowercase().contains(ql)
                cOk && sOk && qOk
            }
            matches.forEach { doc ->
                val label = doc.optString("title", doc.optString("doc_uid"))
                listCol.addView(UiKit.pillBtn(context, label, p.cardAlt, p.text, compact = true).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = d(6)
                    }
                    setOnClickListener {
                        studioSelectedDocUid = doc.optString("doc_uid")
                        dlg.dismiss()
                        renderCurrentTab()
                    }
                })
            }
        }

        sEd.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                q = s?.toString() ?: ""
                rebuildList()
            }
            override fun afterTextChanged(s: Editable?) {}
        })
        rebuildList()

        dlg = UiKit.frostedDialog(
            context,
            p,
            "Choose Document",
            box,
            listOf(UiKit.FrostedAction("Cancel", p.cardAlt) {}),
        )
    }

    private fun openStudioSaveDialog(
        doc: JSONObject,
        fmt: String,
        rotDeg: Int,
        targetKb: Int?,
        cropPct: FloatArray?,
        quadPct: List<Pair<Float, Float>>?,
        br: Double,
        ct: Double,
        sat: Double,
        sh: Double,
        sm: Double,
        bw: Boolean,
        ops: JSONArray? = null,
    ) {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val uid = doc.getString("doc_uid")
        val col = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }

        var saveMode = "replace" // replace | new_version | new_file
        val modeRow1 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = d(8)
            }
        }
        val newOptsBox = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        lateinit var btnReplace: TextView
        lateinit var btnSaveNew: TextView
        lateinit var btnAsVer: TextView
        lateinit var btnAsFile: TextView

        fun syncModeUi() {
            val isNew = saveMode != "replace"
            newOptsBox.visibility = if (isNew) View.VISIBLE else View.GONE
            UiKit.stylePillBtn(btnReplace, if (!isNew) p.cyan else p.cardAlt, if (!isNew) Color.WHITE else p.text, compact = true)
            UiKit.stylePillBtn(btnSaveNew, if (isNew) p.indigo else p.cardAlt, if (isNew) Color.WHITE else p.text, compact = true)
            UiKit.stylePillBtn(btnAsVer, if (saveMode == "new_version") p.emerald else p.cardAlt, if (saveMode == "new_version") Color.WHITE else p.text, compact = true)
            UiKit.stylePillBtn(btnAsFile, if (saveMode == "new_file") p.emerald else p.cardAlt, if (saveMode == "new_file") Color.WHITE else p.text, compact = true)
        }

        btnReplace = UiKit.pillBtn(context, "Replace Original", p.cyan, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { saveMode = "replace"; syncModeUi() }
        }
        btnSaveNew = UiKit.pillBtn(context, "Save with Name", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { if (saveMode == "replace") saveMode = "new_version"; syncModeUi() }
        }
        modeRow1.addView(btnReplace)
        modeRow1.addView(btnSaveNew)
        col.addView(modeRow1)

        val subModeRow = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = d(10)
            }
        }
        btnAsVer = UiKit.pillBtn(context, "As New Version", p.emerald, Color.WHITE, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { saveMode = "new_version"; syncModeUi() }
        }
        btnAsFile = UiKit.pillBtn(context, "As New File", p.cardAlt, p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { saveMode = "new_file"; syncModeUi() }
        }
        subModeRow.addView(btnAsVer)
        subModeRow.addView(btnAsFile)

        val (titleTil, titleEd) = UiKit.inputBox(context, p, "Document Name", doc.optString("title"))
        val folders = allKnownFolders()
        val curCatIdx = folders.indexOfFirst { it.equals(doc.optString("category"), true) }.coerceAtLeast(0)
        val catSpin = Spinner(context).apply {
            adapter = UiKit.spinnerAdapter(context, p, folders)
            setSelection(curCatIdx)
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = d(8)
            }
        }
        val subSpin = Spinner(context)
        var subOpts = listOf("None")
        fun syncSubs(init: Boolean = false) {
            val cat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
            subOpts = listOf("None") + subCatsFor(cat)
            subSpin.adapter = UiKit.spinnerAdapter(context, p, subOpts)
            if (init) {
                val curS = doc.optString("sub_category")
                val si = subOpts.indexOfFirst { it.equals(curS, true) }
                if (si > 0) subSpin.setSelection(si)
            }
        }
        catSpin.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, pos: Int, id: Long) = syncSubs(false)
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        syncSubs(true)

        newOptsBox.addView(subModeRow)
        newOptsBox.addView(titleTil)
        col.addView(newOptsBox)
        col.addView(catSpin)
        col.addView(subSpin)
        syncModeUi()

        UiKit.frostedDialog(
            context,
            p,
            "Save Edited Document",
            col,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save", p.emerald) {
                    val destCat = folders.getOrElse(catSpin.selectedItemPosition) { "General" }
                    val destSub = if (subSpin.selectedItemPosition > 0) subOpts.getOrElse(subSpin.selectedItemPosition) { "" } else ""
                    val newTitle = titleEd.text?.toString()?.trim().orEmpty()
                    toast("Processing & saving...")
                    scope.launch {
                        try {
                            val resultDoc = withContext(Dispatchers.IO) {
                                val resDoc = api.processStudioDocument(
                                    docUid = uid,
                                    format = fmt,
                                    rotateDeg = rotDeg,
                                    targetKb = targetKb,
                                    cropPct = cropPct,
                                    quadPct = quadPct,
                                    saveMode = saveMode,
                                    newTitle = newTitle,
                                    category = destCat,
                                    subCategory = destSub,
                                    brightness = br,
                                    contrast = ct,
                                    saturation = sat,
                                    sharpness = sh,
                                    smooth = sm,
                                    grayscale = bw,
                                    ops = ops,
                                )
                                val rUid = resDoc.getString("doc_uid")
                                val bytes = api.downloadDocumentBytes(rUid)
                                if (bytes.isNotEmpty()) cache.putDoc(rUid, bytes)
                                if (resDoc.optString("ext").equals(".pdf", true)) {
                                    val prev = api.downloadPreviewImageBytes(rUid, 1)
                                    if (prev.isNotEmpty()) cache.putPreview(rUid, 1, prev)
                                }
                                resDoc
                            }
                            studioSelectedDocUid = resultDoc.optString("doc_uid")
                            vaultAdapter?.invalidateThumb(uid)
                            vaultAdapter?.invalidateThumb(resultDoc.optString("doc_uid"))
                            val outKb = "%.1f".format(resultDoc.optLong("size_bytes", 0L) / 1024.0)
                            toast("Saved ${resultDoc.optString("title")} ($outKb KB)")
                            refreshAll(showToast = false, force = true)
                        } catch (ex: Exception) {
                            toast("Save failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 4: BILLING, ENCRYPTED NOTES & PERSONAL TO-DO CHECKLIST
    // ══════════════════════════════════════════════════════════════════════════

    private fun buildBillingTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), chromeTopPx + d(10), d(14), chromeBottomPx + d(18))
        }

        val r1 = LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL }
        r1.addView(UiKit.kpiTile(context, p, "Total Billed", "₹%.2f".format(ledger.optDouble("total_billed", 0.0)), p.cyan))
        r1.addView(UiKit.kpiTile(context, p, "Discount", "₹%.2f".format(ledger.optDouble("total_discount", 0.0)), p.indigo))
        col.addView(r1)

        val r2 = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, 0, 0, d(12))
        }
        r2.addView(UiKit.kpiTile(context, p, "Total Paid", "₹%.2f".format(ledger.optDouble("total_paid", 0.0)), p.emerald))
        r2.addView(UiKit.kpiTile(context, p, "Balance Due", "₹%.2f".format(ledger.optDouble("total_due", 0.0)), p.rose))
        col.addView(r2)

        // Personal Encrypted Notes & To-Do Checklist Card
        val wsCard = UiKit.card(context, p, 18).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = d(12) }
        }
        val wsCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        val wsHdr = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = d(10)
            }
        }
        wsHdr.addView(UiKit.pillBtn(context, "To-Do List", if (billingWsTab == 0) p.cyan else p.cardAlt, if (billingWsTab == 0) Color.WHITE else p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { billingWsTab = 0; renderCurrentTab() }
        })
        wsHdr.addView(UiKit.pillBtn(context, "Secure Notes", if (billingWsTab == 1) p.indigo else p.cardAlt, if (billingWsTab == 1) Color.WHITE else p.text, compact = true).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(6) }
            setOnClickListener { billingWsTab = 1; renderCurrentTab() }
        })
        wsHdr.addView(UiKit.iconSquareBtn(context, R.drawable.ic_add, p.emerald, Color.WHITE, 36).apply {
            setOnClickListener { openWorkspaceItemDialog(kind = if (billingWsTab == 0) "todo" else "note") }
        })
        wsCol.addView(wsHdr)

        val targetKind = if (billingWsTab == 0) "todo" else "note"
        val filteredWs = workspaceItems.filter { it.optString("kind", "note") == targetKind }
        if (filteredWs.isEmpty()) {
            wsCol.addView(TextView(context).apply {
                text = if (billingWsTab == 0) "No personal tasks yet. Tap + to add." else "No encrypted notes yet. Tap + to write."
                textSize = 13f
                typeface = UiKit.fontRegular(context)
                setTextColor(p.muted)
                setPadding(d(4), d(8), d(4), d(8))
            })
        } else {
            for (item in filteredWs) {
                val iUid = item.optString("item_uid")
                val done = item.optBoolean("is_done", false)
                val row = LinearLayout(context).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiKit.frostedSurfaceDrawable(context, p, if (done) p.emerald else p.cyan, 12, 0.10f)
                    setPadding(d(10), d(9), d(10), d(9))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                    ).apply { bottomMargin = d(7) }
                }
                if (targetKind == "todo") {
                    row.addView(UiKit.iconSquareBtn(
                        context,
                        if (done) R.drawable.ic_check else R.drawable.ic_add,
                        if (done) p.emerald else p.cardAlt,
                        if (done) Color.BLACK else p.muted,
                        30,
                    ).apply {
                        (layoutParams as LinearLayout.LayoutParams).rightMargin = d(10)
                        setOnClickListener {
                            toggleWorkspaceDone(item)
                        }
                    })
                }
                val info = LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = d(8) }
                    addView(TextView(context).apply {
                        text = item.optString("title")
                        textSize = 13.5f
                        typeface = UiKit.fontBold(context)
                        setTextColor(if (done) p.muted else p.text)
                    })
                    val sub = listOfNotNull(
                        item.optString("body").takeIf { it.isNotBlank() },
                        item.optString("due_date").takeIf { it.isNotBlank() }?.let { "Due: $it" },
                    ).joinToString(" · ")
                    if (sub.isNotBlank()) {
                        addView(TextView(context).apply {
                            text = sub
                            textSize = 12f
                            typeface = UiKit.fontRegular(context)
                            setTextColor(p.muted)
                            maxLines = 2
                            ellipsize = TextUtils.TruncateAt.END
                        })
                    }
                }
                info.setOnClickListener { openWorkspaceItemDialog(kind = targetKind, existing = item) }
                row.addView(info)
                row.addView(UiKit.iconSquareBtn(context, R.drawable.ic_delete, p.cardAlt, p.rose, 30).apply {
                    setOnClickListener { deleteWorkspaceItem(iUid) }
                })
                wsCol.addView(row)
            }
        }
        wsCard.addView(wsCol)
        col.addView(wsCard)

        // Assigned Tasks Section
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
            text = "Assigned Tasks"
            textSize = 15.5f
            typeface = UiKit.fontBold(context)
            setTextColor(p.text)
            setPadding(0, 0, 0, d(8))
        })
        val tasksArr = ledger.optJSONArray("tasks") ?: JSONArray()
        if (tasksArr.length() == 0) {
            tCol.addView(TextView(context).apply { text = "No assigned tasks."; setTextColor(p.muted) })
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
                        typeface = UiKit.fontBold(context)
                    })
                    addView(TextView(context).apply {
                        val amt = t.optDouble("total_payable", t.optDouble("amount", 0.0))
                        text = "Due: ${t.optString("due_date", "—").ifBlank { "—" }} · ₹%.2f".format(amt)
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

        // Payments History Card
        val payCard = UiKit.card(context, p, 16)
        val payCol = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(14))
        }
        payCol.addView(TextView(context).apply {
            text = "Payment History"
            textSize = 15.5f
            typeface = UiKit.fontBold(context)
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
                    text = "₹%.2f · %s (%s)".format(py.optDouble("amount", 0.0), py.optString("note", "Payment").ifBlank { "Payment" }, dt)
                    textSize = 13f
                    typeface = UiKit.fontRegular(context)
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

    private fun openWorkspaceItemDialog(kind: String, existing: JSONObject? = null) {
        val p = palette
        val box = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val (tTil, tEd) = UiKit.inputBox(context, p, if (kind == "todo") "Task Title" else "Note Title", existing?.optString("title").orEmpty())
        val (bTil, bEd) = UiKit.inputBox(context, p, if (kind == "todo") "Details (optional)" else "Write encrypted note...", existing?.optString("body").orEmpty())
        bEd.minLines = if (kind == "note") 3 else 1
        box.addView(tTil)
        box.addView(bTil)
        var dueEd: android.widget.EditText? = null
        if (kind == "todo") {
            val (dTil, dEd) = UiKit.inputBox(context, p, "Due Date (optional)", existing?.optString("due_date").orEmpty())
            dEd.setOnClickListener { showDatePicker(dEd) }
            dueEd = dEd
            box.addView(dTil)
        }

        UiKit.frostedDialog(
            context,
            p,
            if (existing == null) (if (kind == "todo") "Add To-Do Task" else "Add Encrypted Note") else "Edit Item",
            box,
            listOf(
                UiKit.FrostedAction("Cancel", p.cardAlt) {},
                UiKit.FrostedAction("Save", p.cyan) {
                    val title = tEd.text?.toString()?.trim().orEmpty()
                    if (title.isEmpty()) return@FrostedAction
                    scope.launch {
                        try {
                            val arr = withContext(Dispatchers.IO) {
                                api.upsertWorkspaceItem(
                                    itemUid = existing?.optString("item_uid").orEmpty(),
                                    kind = kind,
                                    title = title,
                                    body = bEd.text?.toString().orEmpty(),
                                    isDone = existing?.optBoolean("is_done", false) ?: false,
                                    dueDate = dueEd?.text?.toString().orEmpty(),
                                )
                            }
                            cache.saveWorkspaceItems(userIdKey(), arr)
                            workspaceItems = (0 until arr.length()).map { arr.getJSONObject(it) }
                            renderCurrentTab()
                        } catch (ex: Exception) {
                            toast("Save failed: ${ex.message}")
                        }
                    }
                },
            ),
        )
    }

    private fun toggleWorkspaceDone(item: JSONObject) {
        scope.launch {
            try {
                val arr = withContext(Dispatchers.IO) {
                    api.upsertWorkspaceItem(
                        itemUid = item.optString("item_uid"),
                        kind = "todo",
                        title = item.optString("title"),
                        body = item.optString("body"),
                        isDone = !item.optBoolean("is_done", false),
                        dueDate = item.optString("due_date"),
                    )
                }
                cache.saveWorkspaceItems(userIdKey(), arr)
                workspaceItems = (0 until arr.length()).map { arr.getJSONObject(it) }
                renderCurrentTab()
            } catch (ex: Exception) {
                toast("Update failed: ${ex.message}")
            }
        }
    }

    private fun deleteWorkspaceItem(itemUid: String) {
        scope.launch {
            try {
                val arr = withContext(Dispatchers.IO) { api.deleteWorkspaceItem(itemUid) }
                cache.saveWorkspaceItems(userIdKey(), arr)
                workspaceItems = (0 until arr.length()).map { arr.getJSONObject(it) }
                renderCurrentTab()
            } catch (ex: Exception) {
                toast("Delete failed: ${ex.message}")
            }
        }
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
