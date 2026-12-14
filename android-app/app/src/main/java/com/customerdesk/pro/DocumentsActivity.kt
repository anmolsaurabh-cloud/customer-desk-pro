package com.customerdesk.pro

import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import java.io.File

class DocumentsActivity : AppCompatActivity() {

    private lateinit var db: CustomerDbHelper
    private var customerId: Long = -1L
    private var customerCode: String = ""
    private lateinit var listBox: LinearLayout

    private val pickFiles = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) {
            uris.forEach { importUri(it) }
            refresh()
            Toast.makeText(this, "Added ${uris.size} document(s)", Toast.LENGTH_SHORT).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        db = CustomerDbHelper(this)
        customerId = intent.getLongExtra("customer_id", -1L)
        customerCode = db.getCustomer(customerId)?.customerCode ?: ""

        val d = { v: Int -> UiKit.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiKit.BG)
        }
        root.addView(UiKit.headerBar(this, "📁 Documents & Versions") { finish() })

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(d(12), d(10), d(12), d(6))
            addView(UiKit.pillButton(this@DocumentsActivity, "+ Add Photo / PDF", UiKit.CYAN).apply {
                setOnClickListener { pickFiles.launch(arrayOf("image/*", "application/pdf")) }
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

    private fun importUri(uri: Uri) {
        var fname = "mobile_upload.jpg"
        contentResolver.query(uri, null, null, null, null)?.use { c ->
            val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (idx >= 0 && c.moveToFirst()) fname = c.getString(idx) ?: fname
        }
        val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return
        val title = fname.substringBeforeLast('.').replace('_', ' ')
        db.addDocumentFromBytes(customerId, customerCode, title, "Other", fname, bytes)
    }

    private fun refresh() {
        val d = { v: Int -> UiKit.dp(this, v) }
        listBox.removeAllViews()
        val docs = db.listCustomerDocuments(customerId)
        if (docs.isEmpty()) {
            listBox.addView(TextView(this).apply {
                text = "No documents yet. Tap '+ Add Photo / PDF' or Sync from PC."
                setTextColor(UiKit.MUTED)
                setPadding(d(8), d(8), d(8), d(8))
            })
            return
        }
        for (doc in docs) {
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 12, 1, this@DocumentsActivity)
                setPadding(d(12), d(10), d(12), d(10))
                layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = d(8)
                }
            }
            card.addView(TextView(this).apply {
                text = "${doc.title}  (v${doc.currentVersion} • ${doc.latestFormat} • ${doc.latestSize / 1024} KB)"
                setTextColor(UiKit.TEXT)
                textSize = 14f
                setTypeface(null, android.graphics.Typeface.BOLD)
            })
            card.addView(TextView(this).apply {
                text = "Category: ${doc.category}"
                setTextColor(UiKit.MUTED)
                textSize = 12f
            })

            val vers = db.listDocumentVersions(doc.id)
            for (v in vers) {
                val vBtn = UiKit.pillButton(this, "👁 v${v.versionNum}: ${v.originalName} (${v.sizeBytes / 1024} KB)", UiKit.INDIGO).apply {
                    layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                        topMargin = d(6)
                    }
                    setOnClickListener { openFile(v.filePath) }
                }
                card.addView(vBtn)
            }
            listBox.addView(card)
        }
    }

    private fun openFile(path: String) {
        val f = File(path)
        if (!f.isFile) {
            Toast.makeText(this, "File not synced locally yet. Run Sync!", Toast.LENGTH_SHORT).show()
            return
        }
        val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", f)
        val mime = if (path.endsWith(".pdf", ignoreCase = true)) "application/pdf" else "image/*"
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, mime)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        try {
            startActivity(intent)
        } catch (_: Exception) {
            Toast.makeText(this, "No viewer app found for $mime", Toast.LENGTH_SHORT).show()
        }
    }
}
