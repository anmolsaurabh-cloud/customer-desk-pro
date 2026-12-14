package com.customerdesk.pro

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class ProfileActivity : AppCompatActivity() {

    private lateinit var db: CustomerDbHelper
    private var customerId: Long = -1L

    private lateinit var imgAvatar: ImageView
    private lateinit var lblCode: TextView
    private lateinit var lblName: TextView
    private lateinit var lblContact: TextView
    private lateinit var lblAddr: TextView
    private lateinit var lblStats: TextView
    private lateinit var btnDocs: com.google.android.material.button.MaterialButton
    private lateinit var btnTasks: com.google.android.material.button.MaterialButton
    private lateinit var btnHist: com.google.android.material.button.MaterialButton
    private lateinit var btnPays: com.google.android.material.button.MaterialButton

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        db = CustomerDbHelper(this)
        customerId = intent.getLongExtra("customer_id", -1L)
        buildUi()
    }

    override fun onResume() {
        super.onResume()
        refresh()
    }

    private fun buildUi() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiKit.BG)
        }
        root.addView(UiKit.headerBar(this, "Customer ID Card") { finish() })

        val scroll = ScrollView(this)
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(16), d(14), d(16), d(16))
        }

        // Compact ID Card
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = UiKit.cardBg(UiKit.CYAN, Color.parseColor("#0F1C3F"), 18, 2, this@ProfileActivity)
            setPadding(d(18), d(18), d(18), d(18))
        }

        imgAvatar = ImageView(this).apply {
            layoutParams = LinearLayout.LayoutParams(d(104), d(104))
        }
        card.addView(imgAvatar)

        lblCode = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 13f
            setTypeface(null, android.graphics.Typeface.BOLD)
            background = UiKit.cardBg(UiKit.CYAN, UiKit.INDIGO, 12, 1, this@ProfileActivity)
            setPadding(d(14), d(4), d(14), d(4))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                topMargin = d(10)
            }
            setOnClickListener { UiKit.copyText(this@ProfileActivity, "ID", text.toString()) }
        }
        card.addView(lblCode)

        lblName = TextView(this).apply {
            setTextColor(UiKit.TEXT)
            textSize = 20f
            setTypeface(null, android.graphics.Typeface.BOLD)
            gravity = Gravity.CENTER
            setPadding(0, d(8), 0, d(4))
        }
        card.addView(lblName)

        lblContact = TextView(this).apply {
            setTextColor(UiKit.TEXT)
            textSize = 13f
            gravity = Gravity.CENTER
            background = UiKit.cardBg(UiKit.BORDER, Color.parseColor("#0B1220"), 10, 1, this@ProfileActivity)
            setPadding(d(12), d(6), d(12), d(6))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                topMargin = d(6)
            }
        }
        card.addView(lblContact)

        lblAddr = TextView(this).apply {
            setTextColor(UiKit.CYAN)
            textSize = 12f
            gravity = Gravity.CENTER
            setPadding(0, d(6), 0, d(4))
        }
        card.addView(lblAddr)

        lblStats = TextView(this).apply {
            setTextColor(UiKit.TEXT)
            textSize = 12f
            gravity = Gravity.CENTER
            setPadding(0, d(4), 0, 0)
        }
        card.addView(lblStats)
        body.addView(card)

        // 4 Dedicated Action Buttons
        val gap = { LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = d(10) } }

        btnDocs = UiKit.pillButton(this, "📁 Documents", Color.parseColor("#0284C7")).apply {
            layoutParams = gap()
            setOnClickListener { startActivity(Intent(this@ProfileActivity, DocumentsActivity::class.java).putExtra("customer_id", customerId)) }
        }
        btnTasks = UiKit.pillButton(this, "✅ Tasks", Color.parseColor("#059669")).apply {
            layoutParams = gap()
            setOnClickListener { startActivity(Intent(this@ProfileActivity, TasksActivity::class.java).putExtra("customer_id", customerId)) }
        }
        btnHist = UiKit.pillButton(this, "📜 History", Color.parseColor("#4F46E5")).apply {
            layoutParams = gap()
            setOnClickListener { startActivity(Intent(this@ProfileActivity, HistoryActivity::class.java).putExtra("customer_id", customerId)) }
        }
        btnPays = UiKit.pillButton(this, "💰 Payment History", Color.parseColor("#D97706")).apply {
            layoutParams = gap()
            setOnClickListener { startActivity(Intent(this@ProfileActivity, PaymentsActivity::class.java).putExtra("customer_id", customerId)) }
        }
        body.addView(btnDocs)
        body.addView(btnTasks)
        body.addView(btnHist)
        body.addView(btnPays)

        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    private fun refresh() {
        val c = db.getCustomer(customerId) ?: return
        imgAvatar.setImageBitmap(UiKit.makeCircleAvatar(this, c.name, 104))
        lblCode.text = "ID: ${c.customerCode}"
        lblName.text = c.name
        lblContact.text = "📱 ${c.phone.ifEmpty { "-" }}  •  ✉ ${c.email.ifEmpty { "-" }}"
        lblAddr.text = "📍 ${c.address.ifEmpty { "No Address saved" }}"

        val fin = db.getFinancialSummary(customerId)
        val docs = db.listCustomerDocuments(customerId)
        val tasks = db.listCustomerTasks(customerId)
        val hist = db.listCustomerHistory(customerId)

        lblStats.text = "Billed ₹${fin["fee"]?.toInt() ?: 0}  •  Paid ₹${fin["paid"]?.toInt() ?: 0}  •  Due ₹${fin["due"]?.toInt() ?: 0}"
        btnDocs.text = "📁 Documents (${docs.size})"
        btnTasks.text = "✅ Tasks (${tasks.count { it.status == "Pending" || it.status == "In Progress" }} Open / ${tasks.size})"
        btnHist.text = "📜 History (${hist.size})"
        btnPays.text = "💰 Payment History (Due ₹${fin["due"]?.toInt() ?: 0})"
    }
}
