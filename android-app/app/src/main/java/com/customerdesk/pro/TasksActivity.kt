package com.customerdesk.pro

import android.app.AlertDialog
import android.os.Bundle
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class TasksActivity : AppCompatActivity() {

    private lateinit var db: CustomerDbHelper
    private var customerId: Long = -1L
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
        root.addView(UiKit.headerBar(this, "✅ Customer Tasks") { finish() })

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(d(12), d(10), d(12), d(6))
            addView(UiKit.pillButton(this@TasksActivity, "+ Add Task", UiKit.EMERALD).apply {
                setOnClickListener { showAddTaskDialog() }
            })
        }
        root.addView(bar)

        val scroll = ScrollView(this)
        listBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(12), d(6), d(12), d(14))
        }
        scroll.addView(listBox)
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
        refresh()
    }

    private fun refresh() {
        val d = { v: Int -> UiKit.dp(this, v) }
        listBox.removeAllViews()
        val tasks = db.listCustomerTasks(customerId)
        if (tasks.isEmpty()) {
            listBox.addView(TextView(this).apply { text = "No tasks yet."; setTextColor(UiKit.MUTED) })
            return
        }
        for (t in tasks) {
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 12, 1, this@TasksActivity)
                setPadding(d(12), d(10), d(12), d(10))
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = d(8)
                }
            }
            card.addView(TextView(this).apply {
                text = "${t.title}  [${t.status}]"
                setTextColor(if (t.status == "Completed" || t.status == "Delivered") UiKit.EMERALD else UiKit.AMBER)
                textSize = 15f
                setTypeface(null, android.graphics.Typeface.BOLD)
            })
            card.addView(TextView(this).apply {
                val ref = if (t.refNumber.isNotEmpty()) " • Ref: ${t.refNumber}" else ""
                text = "Fee ₹${t.feeAmount.toInt()} • Disc ₹${t.discountAmount.toInt()} • Due: ${t.dueDate}$ref"
                setTextColor(UiKit.TEXT)
                textSize = 12f
            })
            card.addView(UiKit.pillButton(this, "Change Status", UiKit.INDIGO).apply {
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = d(6) }
                setOnClickListener { pickStatus(t.id) }
            })
            listBox.addView(card)
        }
    }

    private fun pickStatus(taskId: Long) {
        val statuses = arrayOf("Pending", "In Progress", "Completed", "Delivered", "Cancelled")
        AlertDialog.Builder(this)
            .setTitle("Update Task Status")
            .setItems(statuses) { _, which ->
                db.updateTaskStatus(taskId, customerId, statuses[which])
                refresh()
            }
            .show()
    }

    private fun showAddTaskDialog() {
        val d = { v: Int -> UiKit.dp(this, v) }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(18), d(10), d(18), d(6))
        }
        val edTitle = EditText(this).apply { hint = "Task Title *" }
        val edFee = EditText(this).apply { hint = "Fee (₹)"; setText("100") }
        val edDue = EditText(this).apply { hint = "Due Date (YYYY-MM-DD)"; setText(CustomerDbHelper.todayIso()) }
        val edPortal = EditText(this).apply { hint = "Portal (e.g. NSDL / RTPS)" }
        val edRef = EditText(this).apply { hint = "Ref / ACK No." }
        listOf(edTitle, edFee, edDue, edPortal, edRef).forEach { box.addView(it) }

        AlertDialog.Builder(this)
            .setTitle("Add Task")
            .setView(box)
            .setPositiveButton("Save") { _, _ ->
                val t = edTitle.text.toString().trim()
                if (t.isNotEmpty()) {
                    db.createTask(
                        customerId = customerId,
                        title = t,
                        feeAmount = edFee.text.toString().toDoubleOrNull() ?: 0.0,
                        dueDate = edDue.text.toString(),
                        portalName = edPortal.text.toString(),
                        refNumber = edRef.text.toString(),
                    )
                    refresh()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }
}
