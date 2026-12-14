package com.customerdesk.pro

import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.Gravity
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {

    private lateinit var db: CustomerDbHelper
    private lateinit var kpiContainer: LinearLayout
    private lateinit var urgentContainer: LinearLayout
    private lateinit var customersContainer: LinearLayout
    private lateinit var edSearch: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        db = CustomerDbHelper(this)
        buildUi()
    }

    override fun onResume() {
        super.onResume()
        refreshDashboard()
    }

    private fun buildUi() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiKit.BG)
            setPadding(d(14), d(14), d(14), d(10))
        }

        // Top Bar: Brand + Add + Sync
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(TextView(this@MainActivity).apply {
                text = "✦ CUSTOMER DESK"
                setTextColor(UiKit.CYAN)
                textSize = 18f
                setTypeface(null, android.graphics.Typeface.BOLD)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            })
            addView(UiKit.pillButton(this@MainActivity, "+ Customer", UiKit.EMERALD).apply {
                setOnClickListener { showAddCustomerDialog() }
            })
            addView(UiKit.pillButton(this@MainActivity, "🔄 Sync", UiKit.INDIGO).apply {
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                    leftMargin = d(8)
                }
                setOnClickListener { startActivity(Intent(this@MainActivity, SyncActivity::class.java)) }
            })
        }
        root.addView(topBar)

        // Search Bar
        edSearch = EditText(this).apply {
            hint = "🔍 Search ID (CUST-...), Name, or Mobile..."
            setHintTextColor(UiKit.MUTED)
            setTextColor(UiKit.TEXT)
            background = UiKit.cardBg(UiKit.BORDER, Color.parseColor("#111A2E"), 10, 1, this@MainActivity)
            setPadding(d(12), d(10), d(12), d(10))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                topMargin = d(10)
                bottomMargin = d(10)
            }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                    refreshCustomerList(s?.toString() ?: "")
                }
                override fun afterTextChanged(s: Editable?) {}
            })
        }
        root.addView(edSearch)

        val scroll = ScrollView(this)
        val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        kpiContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        body.addView(kpiContainer)

        // 3-Day Urgent Expiring Menu
        body.addView(TextView(this).apply {
            text = "⏰ 3 Days Urgent Menu"
            setTextColor(UiKit.AMBER)
            textSize = 15f
            setTypeface(null, android.graphics.Typeface.BOLD)
            setPadding(d(4), d(12), d(4), d(6))
        })
        urgentContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        body.addView(urgentContainer)

        // Customers Directory (Privacy-friendly: shown when searching or expanded)
        body.addView(TextView(this).apply {
            text = "👥 Customers (Tap to Open ID Card)"
            setTextColor(UiKit.CYAN)
            textSize = 15f
            setTypeface(null, android.graphics.Typeface.BOLD)
            setPadding(d(4), d(14), d(4), d(6))
        })
        customersContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        body.addView(customersContainer)

        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    private fun refreshDashboard() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val s = db.getDashboardStats()
        kpiContainer.removeAllViews()

        val row1 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row1.addView(UiKit.kpiCard(this, "Pending Tasks", "${s.dueTasks}", UiKit.AMBER))
        row1.addView(UiKit.kpiCard(this, "Customers", "${s.customers}", UiKit.CYAN))
        val row2 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row2.addView(UiKit.kpiCard(this, "Paid (₹)", "₹${s.totalPaid.toInt()}", UiKit.EMERALD))
        row2.addView(UiKit.kpiCard(this, "Due (₹)", "₹${s.totalDue.toInt()}", UiKit.ROSE))
        kpiContainer.addView(row1)
        kpiContainer.addView(row2)

        urgentContainer.removeAllViews()
        val exp = db.getExpiringTasks(3)
        if (exp.isEmpty()) {
            urgentContainer.addView(TextView(this).apply {
                text = "✅ All clear! No tasks due within 3 days."
                setTextColor(UiKit.EMERALD)
                background = UiKit.cardBg(UiKit.EMERALD, UiKit.CARD, 10, 1, this@MainActivity)
                setPadding(d(12), d(10), d(12), d(10))
            })
        } else {
            for (t in exp) {
                val badge = when {
                    t.daysLeft < 0 -> "🚨 OVERDUE (${-t.daysLeft}d)"
                    t.daysLeft == 0 -> "🔥 TODAY"
                    else -> "⏳ ${t.daysLeft}d LEFT"
                }
                val card = TextView(this).apply {
                    text = "$badge • ${t.title}\n${t.customerCode} • Due: ${t.dueDate} • ${t.status}"
                    setTextColor(if (t.daysLeft <= 0) UiKit.ROSE else UiKit.AMBER)
                    background = UiKit.cardBg(UiKit.AMBER, UiKit.CARD, 10, 1, this@MainActivity)
                    setPadding(d(12), d(10), d(12), d(10))
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = d(6)
                    }
                    setOnClickListener { openProfile(t.customerId) }
                }
                urgentContainer.addView(card)
            }
        }
        refreshCustomerList(edSearch.text?.toString() ?: "")
    }

    private fun refreshCustomerList(query: String) {
        val d = { v: Int -> UiKit.dp(this, v) }
        customersContainer.removeAllViews()
        val list = db.searchCustomers(query)
        if (list.isEmpty()) {
            customersContainer.addView(TextView(this).apply {
                text = "No customers yet. Tap '+ Customer' or '🔄 Sync'."
                setTextColor(UiKit.MUTED)
                setPadding(d(8), d(8), d(8), d(8))
            })
            return
        }
        for (c in list) {
            val tv = TextView(this).apply {
                text = "🆔 ${c.customerCode}  —  ${c.name}\n📱 ${c.phone.ifEmpty { "-" }}  •  📁 ${c.docCount}  •  ⏳ ${c.openTasks}  •  💰 Due ₹${c.balanceDue.toInt()}"
                setTextColor(UiKit.TEXT)
                background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 10, 1, this@MainActivity)
                setPadding(d(12), d(10), d(12), d(10))
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = d(6)
                }
                setOnClickListener { openProfile(c.id) }
            }
            customersContainer.addView(tv)
        }
    }

    private fun openProfile(customerId: Long) {
        startActivity(Intent(this, ProfileActivity::class.java).putExtra("customer_id", customerId))
    }

    private fun showAddCustomerDialog() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(10), d(18), d(6))
        }
        val edName = EditText(this).apply { hint = "Full Name *" }
        val edPhone = EditText(this).apply { hint = "Mobile Number" }
        val edEmail = EditText(this).apply { hint = "Email ID" }
        val edAddr = EditText(this).apply { hint = "Address" }
        listOf(edName, edPhone, edEmail, edAddr).forEach { box.addView(it) }

        AlertDialog.Builder(this)
            .setTitle("New Customer")
            .setView(box)
            .setPositiveButton("Create") { _, _ ->
                val name = edName.text.toString().trim()
                if (name.isNotEmpty()) {
                    val cid = db.createCustomer(
                        name = name,
                        phone = edPhone.text.toString(),
                        email = edEmail.text.toString(),
                        address = edAddr.text.toString(),
                    )
                    openProfile(cid)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }
}
