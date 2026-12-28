package com.customerdesk.pro

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.core.content.FileProvider
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

/**
 * Direct In-App APK Downloader & Installer (Frosted Dialog + ProgressBar).
 */
object InAppUpdater {

    const val CURRENT_APP_VERSION = "4.1.0"

    fun checkAndPrompt(
        context: Context,
        scope: CoroutineScope,
        api: PortalApiClient,
        palette: UiKit.Palette,
        toast: (String) -> Unit,
    ) {
        toast("Checking for updates...")
        scope.launch {
            try {
                val rel = withContext(Dispatchers.IO) { api.checkLatestApkReleaseDetailed(CURRENT_APP_VERSION) }
                if (rel == null) {
                    toast("You are on the latest version (v$CURRENT_APP_VERSION)")
                    return@launch
                }
                showUpdateConfirmDialog(context, scope, palette, rel, toast)
            } catch (ex: Exception) {
                toast("Update check failed: ${ex.message}")
            }
        }
    }

    private fun showUpdateConfirmDialog(
        context: Context,
        scope: CoroutineScope,
        palette: UiKit.Palette,
        rel: PortalApiClient.ApkReleaseInfo,
        toast: (String) -> Unit,
    ) {
        val d = { v: Int -> UiKit.dp(context, v) }
        val sizeMb = if (rel.sizeBytes > 0) " · %.1f MB".format(rel.sizeBytes / (1024.0 * 1024.0)) else ""

        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(4), d(4), d(4), d(4))
        }
        box.addView(TextView(context).apply {
            text = "New Release ${rel.tag}$sizeMb"
            textSize = 14.5f
            typeface = UiKit.fontBold(context)
            setTextColor(palette.cyan)
            setPadding(0, 0, 0, d(8))
        })
        box.addView(TextView(context).apply {
            text = rel.notes
            textSize = 13f
            typeface = UiKit.fontRegular(context)
            setTextColor(palette.muted)
        })

        UiKit.frostedDialog(
            ctx = context,
            p = palette,
            title = "App Update Available",
            body = box,
            actions = listOf(
                UiKit.FrostedAction("Later", palette.cardAlt) {},
                UiKit.FrostedAction("Download & Install", palette.emerald) {
                    startStreamingDownload(context, scope, palette, rel, toast)
                },
            ),
        )
    }

    private fun startStreamingDownload(
        context: Context,
        scope: CoroutineScope,
        palette: UiKit.Palette,
        rel: PortalApiClient.ApkReleaseInfo,
        toast: (String) -> Unit,
    ) {
        val d = { v: Int -> UiKit.dp(context, v) }
        var cancelled = false

        val box = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(4), d(6), d(4), d(6))
        }
        val statusTxt = TextView(context).apply {
            text = "Connecting..."
            textSize = 13.5f
            typeface = UiKit.fontSemiBold(context)
            setTextColor(palette.text)
            setPadding(0, 0, 0, d(10))
        }
        val prog = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
        }
        box.addView(statusTxt)
        box.addView(prog)

        val dlg = UiKit.frostedDialog(
            ctx = context,
            p = palette,
            title = "Downloading ${rel.tag}",
            body = box,
            actions = listOf(
                UiKit.FrostedAction("Cancel", palette.rose) { cancelled = true },
            ),
            cancelable = false,
        )

        scope.launch {
            try {
                val apkFile = withContext(Dispatchers.IO) {
                    downloadApkFile(context, rel.downloadUrl) { got, total ->
                        if (cancelled) throw InterruptedException("Cancelled")
                        scope.launch(Dispatchers.Main) {
                            if (total > 0) {
                                val pct = ((got * 100L) / total).toInt().coerceIn(0, 100)
                                prog.progress = pct
                                statusTxt.text = "Downloading $pct% · %.1f / %.1f MB".format(
                                    got / (1024.0 * 1024.0),
                                    total / (1024.0 * 1024.0),
                                )
                            } else {
                                prog.isIndeterminate = true
                                statusTxt.text = "Downloading %.1f MB...".format(got / (1024.0 * 1024.0))
                            }
                        }
                    }
                }
                dlg.dismiss()
                triggerPackageInstall(context, apkFile, toast)
            } catch (_: InterruptedException) {
                dlg.dismiss()
                toast("Download cancelled")
            } catch (ex: Exception) {
                dlg.dismiss()
                toast("Update failed: ${ex.message}")
            }
        }
    }

    private fun downloadApkFile(
        context: Context,
        urlStr: String,
        onProgress: (Long, Long) -> Unit,
    ): File {
        val updDir = File(context.cacheDir, "updates").apply { mkdirs() }
        val outFile = File(updDir, "CustomerDeskPro.apk")
        val tmpFile = File(updDir, "CustomerDeskPro.apk.part")

        var curUrl = urlStr
        var conn: HttpURLConnection
        var redirects = 0
        while (true) {
            conn = (URL(curUrl).openConnection() as HttpURLConnection).apply {
                instanceFollowRedirects = true
                connectTimeout = 15_000
                readTimeout = 30_000
                setRequestProperty("User-Agent", "CustomerDeskPro-Android/$CURRENT_APP_VERSION")
            }
            val code = conn.responseCode
            if (code in 301..308 && redirects < 5) {
                val loc = conn.getHeaderField("Location") ?: break
                curUrl = loc
                redirects++
                conn.disconnect()
                continue
            }
            break
        }
        if (conn.responseCode !in 200..299) {
            throw IllegalStateException("Download HTTP ${conn.responseCode}")
        }
        val total = conn.contentLengthLong.coerceAtLeast(0L)
        var got = 0L
        var lastEmit = 0L
        conn.inputStream.use { input ->
            FileOutputStream(tmpFile).use { out ->
                val buf = ByteArray(32 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    got += n
                    val now = System.currentTimeMillis()
                    if (now - lastEmit >= 120L || got == total) {
                        lastEmit = now
                        onProgress(got, total)
                    }
                }
            }
        }
        if (outFile.exists()) outFile.delete()
        if (!tmpFile.renameTo(outFile)) {
            tmpFile.copyTo(outFile, overwrite = true)
            tmpFile.delete()
        }
        return outFile
    }

    private fun triggerPackageInstall(context: Context, apkFile: File, toast: (String) -> Unit) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !context.packageManager.canRequestPackageInstalls()) {
            toast("Enable 'Install unknown apps' once to install updates in-app")
            val permIntent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${context.packageName}"),
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(permIntent)
            return
        }
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apkFile)
        val installIntent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(installIntent)
    }
}
