package com.customerdesk.pro

import android.app.DatePickerDialog
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.AdapterView
import android.widget.ArrayAdapter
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
 * Support Admin (ADMIN-1 ONLY) Android Workspace.
 * Includes: Customers (+New, Search, Password-Gated Unlock Vault, Trash 30-Day Recovery),
 * Tasks & Calendar (Customer-linked, Discount, GST, Complete), Payments & Collection History.
 * Master Owner (ADMIN-2) controls are intentionally excluded on Android.
 */
class AdminSupportPresenter(
    private val context: Context,
    private val scope: CoroutineScope,
    private val api: PortalApiClient,
    private val cache: LocalVaultCache,
    private val admin: JSONObject,
    private val onOpenUnlockedCustomer: (PortalApiClient, JSONObject) -> Unit,
    private val onToggleTheme: () -> Unit,
    private val onLogout: () -> Unit,
) {

    private var palette = UiKit.palette(cache.isDarkMode)
    private var currentTab = 0 // 0=Customers, 1=Tasks, 2=Payments
    private var customers: List<JSONObject> = emptyList()
    private var tasks: List<JSONObject> = emptyList()
    private var payments: List<JSONObject> = emptyList()
    private var totalCollection = 0.0
    private var searchQuery = ""

    private lateinit var rootLayout: LinearLayout
    private lateinit var bodyContainer: FrameLayout
    private lateinit var bottomNav: BottomNavigationView

    fun buildRootView(): View {
        palette = UiKit.palette(cache.isDarkMode)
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

        // Clean Compact Top Bar (never squashes title)
        val topBar = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(p.card)
            setPadding(d(14), d(10), d(14), d(10))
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
                text = admin.optString("display_name", "Support Desk")
                textSize = 16f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(p.text)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
            addView(TextView(context).apply {
                text = "${admin.optString("admin_id", "ADMIN-1")} • Support Mode"
                textSize = 12f
                setTextColor(p.cyan)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
        }
        topBar.addView(logoIv)
        topBar.addView(titleCol)
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_theme, p.cardAlt, p.amber).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener { onToggleTheme() }
        })
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_refresh, p.cardAlt, p.cyan).apply {
            (layoutParams as LinearLayout.LayoutParams).rightMargin = d(6)
            setOnClickListener { refreshAll(true) }
        })
        topBar.addView(UiKit.iconSquareBtn(context, R.drawable.ic_action_logout, Color.argb(40, 251, 113, 133), p.rose).apply {
            setOnClickListener { onLogout() }
        })
        rootLayout.addView(topBar)

        // Slim full-width Role / Security Strip
        val roleStrip = LinearLayout(context).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.argb(24, 56, 189, 248))
            setPadding(d(14), d(6), d(14), d(6))
        }
        roleStrip.addView(TextView(context).apply {
            text = "SUPPORT ACCESS  •  Customer Password Required for Vault Unlock"
            textSize = 11f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(p.cyan)
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        })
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
            setOnItemSelectedListener { item ->
                currentTab = item.itemId
                renderTab()
                true
            }
        }
        rootLayout.addView(bottomNav)

        refreshAll(false)
        return rootLayout
    }

    fun refreshAll(showToast: Boolean = false) {
        scope.launch {
            try {
                val (cRes, tArr, pRes) = withContext(Dispatchers.IO) {
                    val c = api.adminListCustomers()
                    val t = api.adminListTasks()
                    val py = api.adminListPayments()
                    Triple(c, t, py)
                }
                val cArr = cRes.optJSONArray("customers") ?: JSONArray()
                customers = (0 until cArr.length()).map { cArr.getJSONObject(it) }
                tasks = (0 until tArr.length()).map { tArr.getJSONObject(it) }
                val pArr = pRes.optJSONArray("payments") ?: JSONArray()
                payments = (0 until pArr.length()).map { pArr.getJSONObject(it) }
                totalCollection = pRes.optDouble("total_amount", 0.0)
                renderTab()
                if (showToast) toast("Admin data synced")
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
            else -> bodyContainer.addView(buildPaymentsTab())
        }
    }

    private fun buildCustomersTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }

        // Dashboard Overview KPI Strip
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
            holder.addView(TextView(context).apply {
                text = "No matching active customers."
                setTextColor(p.muted)
                setPadding(d(8), d(16), d(8), d(16))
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
            val avatar = UiKit.avatarView(context, c.optString("full_name"), c.optString("photo_base64"), p.cyan, 44).apply {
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

            val row = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(0, d(10), 0, 0)
            }
            row.addView(UiKit.pillBtn(context, "Unlock Vault", p.cyan, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 2f).apply { rightMargin = d(8) }
                setOnClickListener { promptUnlockCustomer(c) }
            })
            row.addView(UiKit.pillBtn(context, "Trash", p.rose, Color.WHITE, compact = true).apply {
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                setOnClickListener {
                    MaterialAlertDialogBuilder(context)
                        .setTitle("Move to Trash?")
                        .setMessage("Move '${c.optString("full_name")}' to 30-day Trash?")
                        .setPositiveButton("Move to Trash") { _, _ ->
                            scope.launch {
                                try {
                                    withContext(Dispatchers.IO) { api.adminSoftDeleteCustomer(c.getInt("id")) }
                                    toast("Moved to Trash")
                                    refreshAll()
                                } catch (ex: Exception) {
                                    toast("Error: ${ex.message}")
                                }
                            }
                        }
                        .setNegativeButton("Cancel", null)
                        .show()
                }
            })
            inner.addView(row)
            card.addView(inner)
            holder.addView(card)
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

    private fun openNewCustomerDialog() {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(12), d(18), d(4))
        }
        val (uTil, uEd) = UiKit.inputBox(context, p, "Customer User ID (e.g. CUST-1005)")
        val (nTil, nEd) = UiKit.inputBox(context, p, "Full Name")
        val (phTil, phEd) = UiKit.inputBox(context, p, "Phone")
        val (emTil, emEd) = UiKit.inputBox(context, p, "Email")
        val (adTil, adEd) = UiKit.inputBox(context, p, "Address")
        val (pwTil, pwEd) = UiKit.inputBox(context, p, "Password (min 6 chars)", password = true)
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
                        refreshAll()
                    } catch (ex: Exception) {
                        toast("Create failed: ${ex.message}")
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
                                        refreshAll()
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

    private fun buildTasksTab(): View {
        val p = palette
        val d = { v: Int -> UiKit.dp(context, v) }
        val scroll = ScrollView(context)
        val col = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(24))
        }
        col.addView(UiKit.pillBtn(context, "+ Add Customer Task (Calendar / GST / Discount)", p.indigo).apply {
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
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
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
                inner.addView(UiKit.pillBtn(context, "✓ Done", p.emerald, Color.WHITE, compact = true).apply {
                    setOnClickListener {
                        scope.launch {
                            try {
                                withContext(Dispatchers.IO) { api.adminCompleteTask(t.getInt("id")) }
                                toast("Task completed")
                                refreshAll()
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
                        refreshAll()
                    } catch (ex: Exception) {
                        toast("Task failed: ${ex.message}")
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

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
                        refreshAll()
                    } catch (ex: Exception) {
                        toast("Payment failed: ${ex.message}")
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
