package com.customerdesk.pro

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.core.content.FileProvider
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Direct In-App APK Downloader & Installer (Crash-proof Redirects, Verified APK, Browser Fallback).
 */
object InAppUpdater {

    const val CURRENT_APP_VERSION = "4.2.3"

    private fun unwrapActivity(ctx: Context): Activity? {
        var cur: Context? = ctx
        while (cur is ContextWrapper) {
            if (cur is Activity) return cur
            cur = cur.baseContext
        }
        return cur as? Activity
    }

    private fun isUiDead(ctx: Context): Boolean {
        val act = unwrapActivity(ctx) ?: return false
        return act.isFinishing || act.isDestroyed
    }

    private fun safeDismiss(dlg: android.app.Dialog?) {
        if (dlg == null) return
        try {
            if (dlg.isShowing) dlg.dismiss()
        } catch (_: Throwable) {
        }
    }

    fun checkAndPrompt(
        context: Context,
        scope: CoroutineScope,
        api: PortalApiClient,
        palette: UiKit.Palette,
        toast: (String) -> Unit,
    ) {
        val hostCtx: Context = unwrapActivity(context) ?: context
        toast("Checking for updates...")
        scope.launch {
            try {
                val rel = withContext(Dispatchers.IO) { api.checkLatestApkReleaseDetailed(CURRENT_APP_VERSION) }
                if (isUiDead(hostCtx)) return@launch
                if (rel == null) {
                    toast("You are on the latest version (v$CURRENT_APP_VERSION)")
                    return@launch
                }
                showUpdateConfirmDialog(hostCtx, scope, palette, rel, toast)
            } catch (_: CancellationException) {
            } catch (th: Throwable) {
                if (!isUiDead(hostCtx)) {
                    toast("Update check failed: ${th.message ?: th::class.java.simpleName}")
                }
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
        val sizeMb = if (rel.sizeBytes > 0) " · %.1f MB".format(Locale.US, rel.sizeBytes / (1024.0 * 1024.0)) else ""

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
        val hostCtx: Context = unwrapActivity(context) ?: context
        if (isUiDead(hostCtx)) return
        val mainHandler = Handler(Looper.getMainLooper())
        val d = { v: Int -> UiKit.dp(hostCtx, v) }
        val cancelled = AtomicBoolean(false)
        var indeterminateApplied = false

        val box = LinearLayout(hostCtx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(d(4), d(6), d(4), d(6))
        }
        val statusTxt = TextView(hostCtx).apply {
            text = "Connecting to server..."
            textSize = 13.5f
            typeface = UiKit.fontSemiBold(hostCtx)
            setTextColor(palette.text)
            setPadding(0, 0, 0, d(10))
        }
        val prog = ProgressBar(hostCtx, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
            isIndeterminate = true
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            )
        }
        box.addView(statusTxt)
        box.addView(prog)

        val dlg = try {
            UiKit.frostedDialog(
                ctx = hostCtx,
                p = palette,
                title = "Downloading ${rel.tag}",
                body = box,
                actions = listOf(
                    UiKit.FrostedAction("Cancel", palette.rose) { cancelled.set(true) },
                ),
                cancelable = false,
            )
        } catch (th: Throwable) {
            toast("Dialog error: ${th.message ?: th::class.java.simpleName}")
            return
        }

        scope.launch {
            try {
                val apkFile = withContext(Dispatchers.IO) {
                    downloadApkFile(
                        context = hostCtx,
                        urlStr = rel.downloadUrl,
                        expectedSize = rel.sizeBytes,
                        onStage = { stageMsg ->
                            if (!cancelled.get()) {
                                mainHandler.post {
                                    if (!cancelled.get() && dlg.isShowing) statusTxt.text = stageMsg
                                }
                            }
                        },
                        onProgress = { got, total ->
                            if (cancelled.get()) throw InterruptedException("Cancelled")
                            mainHandler.post {
                                if (cancelled.get() || !dlg.isShowing) return@post
                                if (total > 0L) {
                                    if (prog.isIndeterminate) prog.isIndeterminate = false
                                    val pct = ((got * 100L) / total).toInt().coerceIn(0, 100)
                                    prog.progress = pct
                                    statusTxt.text = String.format(
                                        Locale.US,
                                        "Downloading %d%% · %.1f / %.1f MB",
                                        pct,
                                        got / (1024.0 * 1024.0),
                                        total / (1024.0 * 1024.0),
                                    )
                                } else {
                                    if (!indeterminateApplied) {
                                        indeterminateApplied = true
                                        prog.isIndeterminate = true
                                    }
                                    statusTxt.text = String.format(
                                        Locale.US,
                                        "Downloading %.1f MB...",
                                        got / (1024.0 * 1024.0),
                                    )
                                }
                            }
                        },
                    )
                }
                safeDismiss(dlg)
                if (!isUiDead(hostCtx)) {
                    triggerPackageInstall(hostCtx, palette, apkFile, rel.downloadUrl, toast)
                }
            } catch (_: InterruptedException) {
                safeDismiss(dlg)
                if (!isUiDead(hostCtx)) toast("Download cancelled")
            } catch (_: CancellationException) {
                safeDismiss(dlg)
            } catch (th: Throwable) {
                safeDismiss(dlg)
                if (!isUiDead(hostCtx)) {
                    showUpdateFallbackDialog(
                        hostCtx,
                        palette,
                        rel.tag,
                        th.message ?: th::class.java.simpleName,
                        rel.downloadUrl,
                        toast,
                    )
                }
            }
        }
    }

    private fun downloadApkFile(
        context: Context,
        urlStr: String,
        expectedSize: Long,
        onStage: (String) -> Unit,
        onProgress: (Long, Long) -> Unit,
    ): File {
        val updDir = File(context.cacheDir, "updates").apply { mkdirs() }
        val outFile = File(updDir, "CustomerDeskPro.apk")
        val tmpFile = File(updDir, "CustomerDeskPro.apk.part")
        if (tmpFile.exists()) tmpFile.delete()

        var curUrl = urlStr
        var conn: HttpURLConnection? = null
        try {
            var redirects = 0
            while (true) {
                val nextConn = (URL(curUrl).openConnection() as HttpURLConnection).apply {
                    instanceFollowRedirects = false
                    connectTimeout = 20_000
                    readTimeout = 45_000
                    setRequestProperty("User-Agent", "CustomerDeskPro-Android/$CURRENT_APP_VERSION")
                    setRequestProperty("Accept-Encoding", "identity")
                }
                conn = nextConn
                val code = nextConn.responseCode
                if (code in listOf(301, 302, 303, 307, 308) && redirects < 8) {
                    val loc = nextConn.getHeaderField("Location")?.trim()
                    nextConn.disconnect()
                    conn = null
                    if (loc.isNullOrBlank()) throw IllegalStateException("Empty redirect location (HTTP $code)")
                    curUrl = URL(URL(curUrl), loc).toString()
                    redirects++
                    onStage("Connecting to mirror ($redirects)...")
                    continue
                }
                if (code !in 200..299) {
                    throw IllegalStateException("Download HTTP $code")
                }
                break
            }

            val activeConn = conn ?: throw IllegalStateException("Connection lost")
            val headerLen = activeConn.contentLengthLong.coerceAtLeast(0L)
            val total = if (headerLen > 0L) headerLen else expectedSize.coerceAtLeast(0L)
            onProgress(0L, total)

            var got = 0L
            var lastEmit = 0L
            activeConn.inputStream.use { input ->
                FileOutputStream(tmpFile).use { out ->
                    val buf = ByteArray(32 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                        got += n
                        val now = System.currentTimeMillis()
                        if (now - lastEmit >= 120L || (total > 0L && got >= total)) {
                            lastEmit = now
                            onProgress(got, total)
                        }
                    }
                    out.flush()
                }
            }
            if (tmpFile.length() < 500_000L) {
                throw IllegalStateException("Downloaded APK is incomplete (${tmpFile.length()} bytes)")
            }
            val pkgInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                context.packageManager.getPackageArchiveInfo(
                    tmpFile.absolutePath,
                    PackageManager.PackageInfoFlags.of(0L),
                )
            } else {
                @Suppress("DEPRECATION")
                context.packageManager.getPackageArchiveInfo(tmpFile.absolutePath, 0)
            }
            if (pkgInfo == null) {
                throw IllegalStateException("Downloaded file is not a valid Android APK package")
            }

            if (outFile.exists()) outFile.delete()
            if (!tmpFile.renameTo(outFile)) {
                tmpFile.copyTo(outFile, overwrite = true)
                tmpFile.delete()
            }
            return outFile
        } finally {
            try { conn?.disconnect() } catch (_: Throwable) {}
        }
    }

    private fun triggerPackageInstall(
        context: Context,
        palette: UiKit.Palette,
        apkFile: File,
        fallbackUrl: String,
        toast: (String) -> Unit,
    ) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !context.packageManager.canRequestPackageInstalls()) {
            toast("Enable 'Install unknown apps' once, then tap Check Updates again")
            val permIntent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${context.packageName}"),
            )
            if (unwrapActivity(context) == null) permIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(permIntent)
            return
        }
        try {
            val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apkFile)
            val installIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                if (unwrapActivity(context) == null) addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(installIntent)
        } catch (th: Throwable) {
            showUpdateFallbackDialog(
                context,
                palette,
                "Update Ready",
                "Could not open package installer (${th.message ?: th::class.java.simpleName}). You can download & install directly via Browser.",
                fallbackUrl,
                toast,
            )
        }
    }

    private fun showUpdateFallbackDialog(
        context: Context,
        palette: UiKit.Palette,
        titleTag: String,
        errText: String,
        downloadUrl: String,
        toast: (String) -> Unit,
    ) {
        if (isUiDead(context)) return
        val tv = TextView(context).apply {
            text = "Update issue ($titleTag):\n$errText\n\nYou can retry or download the APK in your browser."
            textSize = 13f
            typeface = UiKit.fontRegular(context)
            setTextColor(palette.text)
        }
        try {
            UiKit.frostedDialog(
                ctx = context,
                p = palette,
                title = "Update Notice",
                body = tv,
                actions = listOf(
                    UiKit.FrostedAction("Close", palette.cardAlt) {},
                    UiKit.FrostedAction("Open in Browser", palette.indigo) {
                        try {
                            val bIntent = Intent(Intent.ACTION_VIEW, Uri.parse(downloadUrl))
                            if (unwrapActivity(context) == null) bIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            context.startActivity(bIntent)
                        } catch (ex: Throwable) {
                            toast("Cannot open browser: ${ex.message}")
                        }
                    },
                ),
            )
        } catch (_: Throwable) {
            toast("Update error: $errText")
        }
    }
}
