package com.customerdesk.pro

import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class PaymentsActivity : AppCompatActivity() {

    private lateinit var db: CustomerDbHelper
    private var customerId: Long = -1L
    private lateinit var lblSummary: TextView
    private lateinit var listBox: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        db = CustomerDbHelper(this)
        customerId = intent.getLongExtra("customer_id", -1L)

        val d = { v: Int -> UiKit.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiKit.BG)
        }
        root.addView(UiKit.headerBar(this, "💰 Payment History") { finish() })

        lblSummary = TextView(this).apply {
            setTextColor(UiKit.TEXT)
            textSize = 13f
            background = UiKit.cardBg(UiKit.AMBER, UiKit.CARD, 10, 1, this@PaymentsActivity)
            setPadding(d(12), d(10), d(12), d(10))
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                setMargins(d(12), d(10), d(12), d(6))
            }
        }
        root.addView(lblSummary)

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(d(12), d(4), d(12), d(8))
            addView(UiKit.pillButton(this@PaymentsActivity, "+ Add Payment", UiKit.EMERALD).apply {
                setOnClickListener { showAddPaymentDialog() }
            })
            addView(UiKit.pillButton(this@PaymentsActivity, "📲 Share Receipt", UiKit.CYAN).apply {
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { leftMargin = d(8) }
                setOnClickListener { shareReceipt() }
            })
        }
        root.addView(bar)

        val scroll = ScrollView(this)
        listBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(12), d(4), d(12), d(14))
        }
        scroll.addView(listBox)
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
        refresh()
    }

    private fun refresh() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val fin = db.getFinancialSummary(customerId)
        lblSummary.text =
            "Gross: ₹${fin["fee"]?.toInt() ?: 0}  •  Disc: ₹${fin["discount"]?.toInt() ?: 0}\n" +
                "Paid: ₹${fin["paid"]?.toInt() ?: 0}  •  Balance Due: ₹${fin["due"]?.toInt() ?: 0}"

        listBox.removeAllViews()
        val pays = db.listCustomerPayments(customerId)
        if (pays.isEmpty()) {
            listBox.addView(TextView(this).apply { text = "No payments recorded yet."; setTextColor(UiKit.MUTED) })
            return
        }
        for (p in pays) {
            listBox.addView(TextView(this).apply {
                text = "💵 Paid ₹${p.amount.toInt()} (Disc ₹${p.discount.toInt()}) • ${p.mode}\n${p.paidAt}  |  Tab Baaki: ₹${p.runningDue.toInt()}"
                setTextColor(UiKit.TEXT)
                background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 10, 1, this@PaymentsActivity)
                setPadding(d(12), d(10), d(12), d(10))
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = d(6) }
            })
        }
    }

    private fun showAddPaymentDialog() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(10), d(18), d(6))
        }
        val edAmt = EditText(this).apply { hint = "Amount Paid (₹) *"; setText("100") }
        val edDisc = EditText(this).apply { hint = "Discount (₹)"; setText("0") }
        val edMode = EditText(this).apply { hint = "Mode (Cash / UPI)"; setText("UPI") }
        val edDate = EditText(this).apply { hint = "Date (YYYY-MM-DD)"; setText(CustomerDbHelper.todayIso()) }
        val edNote = EditText(this).apply { hint = "Note" }
        listOf(edAmt, edDisc, edMode, edDate, edNote).forEach { box.addView(it) }

        AlertDialog.Builder(this)
            .setTitle("Record Payment")
            .setView(box)
            .setPositiveButton("Save") { _, _ ->
                val amt = edAmt.text.toString().toDoubleOrNull() ?: 0.0
                val disc = edDisc.text.toString().toDoubleOrNull() ?: 0.0
                if (amt > 0 || disc > 0) {
                    db.addPayment(customerId, amt, disc, edMode.text.toString(), edNote.text.toString(), edDate.text.toString())
                    refresh()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun shareReceipt() {
        val c = db.getCustomer(customerId) ?: return
        val fin = db.getFinancialSummary(customerId)
        val txt = buildString {
            appendLine("*Customer Desk Pro — Payment Receipt*")
            appendLine("Customer: ${c.name} (${c.customerCode})")
            appendLine("Total Billed: ₹${fin["fee"]?.toInt() ?: 0}")
            appendLine("Discount: ₹${fin["discount"]?.toInt() ?: 0}")
            appendLine("Total Paid: ₹${fin["paid"]?.toInt() ?: 0}")
            appendLine("*Balance Due: ₹${fin["due"]?.toInt() ?: 0}*")
        }
        startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, txt)
        }, "Share Receipt"))
    }
}
