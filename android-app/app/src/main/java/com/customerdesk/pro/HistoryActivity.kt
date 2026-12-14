package com.customerdesk.pro

import android.os.Bundle
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity

class HistoryActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val db = CustomerDbHelper(this)
        val customerId = intent.getLongExtra("customer_id", -1L)

        val d = { v: Int -> UiKit.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiKit.BG)
        }
        root.addView(UiKit.headerBar(this, "📜 Activity History") { finish() })

        val scroll = ScrollView(this)
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(12), d(10), d(12), d(14))
        }
        val logs = db.listCustomerHistory(customerId)
        if (logs.isEmpty()) {
            box.addView(TextView(this).apply { text = "No history recorded."; setTextColor(UiKit.MUTED) })
        } else {
            for (h in logs) {
                box.addView(TextView(this).apply {
                    text = "[${h.eventType.uppercase()}] ${h.summary}\n${h.createdAt} ${if (h.details.isNotEmpty()) "• ${h.details}" else ""}"
                    setTextColor(UiKit.TEXT)
                    background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 10, 1, this@HistoryActivity)
                    setPadding(d(12), d(10), d(12), d(10))
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = d(6) }
                })
            }
        }
        scroll.addView(box)
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }
}
