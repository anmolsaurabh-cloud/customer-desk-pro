package com.customerdeskpro.portal

import android.content.Context
import java.io.File

/**
 * Local-First Offline Document Cache for Android.
 * Opening a cached document is instant (0 KB mobile data, works offline).
 */
class LocalVaultCache(context: Context) {

    private val cacheDir: File = File(context.filesDir, "vault_cache").apply {
        if (!exists()) mkdirs()
    }

    private fun fileFor(docUid: String): File {
        val safe = docUid.replace(Regex("[^A-Za-z0-9_-]"), "_")
        return File(cacheDir, "$safe.bin")
    }

    fun getOrNull(docUid: String): ByteArray? {
        val f = fileFor(docUid)
        return if (f.isFile && f.length() > 0) f.readBytes() else null
    }

    fun put(docUid: String, bytes: ByteArray) {
        fileFor(docUid).writeBytes(bytes)
    }

    fun getOrFetch(docUid: String, api: PortalApiClient): ByteArray {
        getOrNull(docUid)?.let { return it }
        val fresh = api.downloadDocumentBytes(docUid)
        put(docUid, fresh)
        return fresh
    }

    fun clear() {
        cacheDir.listFiles()?.forEach { it.delete() }
    }
}
