package com.customerdesk.pro

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

class SyncActivity : AppCompatActivity() {

    private lateinit var db: CustomerDbHelper
    private lateinit var syncEngine: SyncEngine
    private lateinit var edLanUrl: EditText
    private lateinit var edSyncFolder: EditText
    private lateinit var lblStatus: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        db = CustomerDbHelper(this)
        syncEngine = SyncEngine(db)

        val d = { v: Int -> UiKit.dp(this, v) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiKit.BG)
        }
        root.addView(UiKit.headerBar(this, "🔄 Cross-Device Sync") { finish() })

        val scroll = ScrollView(this)
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(14), d(12), d(14), d(14))
        }

        // 1. Direct Wi-Fi LAN Sync with PC
        body.addView(TextView(this).apply {
            text = "📡 Option A: Direct Wi-Fi Sync with PC (Linux / Windows)"
            setTextColor(UiKit.CYAN)
            textSize = 15f
            setTypeface(null, android.graphics.Typeface.BOLD)
        })
        body.addView(TextView(this).apply {
            text = "PC App me '🔄 Sync -> Start Wi-Fi Sync Server' chalayein aur URL yahan paste karein:"
            setTextColor(UiKit.MUTED)
            textSize = 12f
            setPadding(0, d(4), 0, d(6))
        })

        edLanUrl = EditText(this).apply {
            hint = "http://192.168.1.X:PORT/?t=..."
            setText(db.getSetting("last_lan_sync_url", ""))
            setTextColor(UiKit.TEXT)
            setHintTextColor(UiKit.MUTED)
            background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 10, 1, this@SyncActivity)
            setPadding(d(12), d(10), d(12), d(10))
        }
        body.addView(edLanUrl)

        body.addView(UiKit.pillButton(this, "📡 Sync Now over Wi-Fi", UiKit.EMERALD).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = d(8); bottomMargin = d(16) }
            setOnClickListener { runLanSync() }
        })

        // 2. Syncthing Folder Sync
        body.addView(TextView(this).apply {
            text = "🔄 Option B: Syncthing Shared Folder (24×7 Auto Sync)"
            setTextColor(UiKit.INDIGO)
            textSize = 15f
            setTypeface(null, android.graphics.Typeface.BOLD)
        })
        body.addView(TextView(this).apply {
            text = "Syncthing app me Linux/Windows wala 'CustomerDeskSync' folder phone par share karein aur path niche dalein:"
            setTextColor(UiKit.MUTED)
            textSize = 12f
            setPadding(0, d(4), 0, d(6))
        })

        val defaultSyncDir = File(Environment.getExternalStorageDirectory(), "CustomerDeskSync").absolutePath
        edSyncFolder = EditText(this).apply {
            setText(db.getSetting("sync_folder_path", defaultSyncDir))
            setTextColor(UiKit.TEXT)
            background = UiKit.cardBg(UiKit.BORDER, UiKit.CARD, 10, 1, this@SyncActivity)
            setPadding(d(12), d(10), d(12), d(10))
        }
        body.addView(edSyncFolder)

        body.addView(UiKit.pillButton(this, "🔄 Sync with Shared Folder", UiKit.INDIGO).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = d(8) }
            setOnClickListener { runFolderSync() }
        })

        lblStatus = TextView(this).apply {
            text = "Last Sync: ${db.getSetting("last_sync_at", "Never")}"
            setTextColor(UiKit.CYAN)
            setPadding(0, d(14), 0, 0)
        }
        body.addView(lblStatus)

        scroll.addView(body)
        root.addView(scroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    private fun runLanSync() {
        val url = edLanUrl.text.toString().trim()
        if (url.isEmpty()) return
        db.setSetting("last_lan_sync_url", url)
        lblStatus.text = "Syncing with PC..."
        CoroutineScope(Dispatchers.Main).launch {
            try {
                val stats = withContext(Dispatchers.IO) { syncEngine.syncWithRemoteServer(url) }
                lblStatus.text = "✅ Wi-Fi Sync Done!\nCustomers: ${stats.customers}, Docs: ${stats.documents}, Tasks: ${stats.tasks}, Pays: ${stats.payments}, Files: ${stats.files}"
            } catch (e: Exception) {
                lblStatus.text = "❌ Sync Error: ${e.message}"
            }
        }
    }

    private fun runFolderSync() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && !Environment.isExternalStorageManager()) {
            startActivity(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName")))
            lblStatus.text = "Please grant All Files Access so Sync can read/write CustomerDeskSync folder."
            return
        }
        val path = edSyncFolder.text.toString().trim()
        db.setSetting("sync_folder_path", path)
        lblStatus.text = "Syncing folder..."
        CoroutineScope(Dispatchers.Main).launch {
            try {
                val stats = withContext(Dispatchers.IO) { syncEngine.syncWithFolder(File(path)) }
                lblStatus.text = "✅ Folder Sync Done!\nCustomers: ${stats.customers}, Docs: ${stats.documents}, Tasks: ${stats.tasks}, Pays: ${stats.payments}, Files: ${stats.files}"
            } catch (e: Exception) {
                lblStatus.text = "❌ Folder Sync Error: ${e.message}"
            }
        }
    }
}
