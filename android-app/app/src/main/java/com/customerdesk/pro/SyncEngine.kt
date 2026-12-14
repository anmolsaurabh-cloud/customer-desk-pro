package com.customerdesk.pro

import android.content.ContentValues
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

data class SyncStats(
    val customers: Int = 0,
    val documents: Int = 0,
    val versions: Int = 0,
    val tasks: Int = 0,
    val payments: Int = 0,
    val files: Int = 0,
)

class SyncEngine(private val dbHelper: CustomerDbHelper) {

    fun getOrCreateDeviceId(): String {
        var dev = dbHelper.getSetting("sync_device_id", "")
        if (dev.isEmpty()) {
            dev = "android_${CustomerDbHelper.newUid().take(10)}"
            dbHelper.setSetting("sync_device_id", dev)
        }
        return dev
    }

    private fun relVaultPath(customerCode: String, docUid: String, versionNum: Int, origName: String): String {
        val safeOrig = CustomerDbHelper.sanitizeFilename(origName.ifEmpty { "v$versionNum.bin" })
        return "${CustomerDbHelper.sanitizeFilename(customerCode)}/${CustomerDbHelper.sanitizeFilename(docUid)}/v${versionNum}_$safeOrig"
    }

    fun exportSnapshot(): JSONObject {
        val db = dbHelper.readableDatabase
        val deviceId = getOrCreateDeviceId()
        val custById = mutableMapOf<Long, JSONObject>()
        val customersArr = JSONArray()

        db.rawQuery("SELECT * FROM customers ORDER BY id ASC", null).use { c ->
            while (c.moveToNext()) {
                val id = c.getLong(c.getColumnIndexOrThrow("id"))
                val obj = JSONObject().apply {
                    put("customer_code", c.getString(c.getColumnIndexOrThrow("customer_code")))
                    put("name", c.getString(c.getColumnIndexOrThrow("name")))
                    put("phone", c.getString(c.getColumnIndexOrThrow("phone")))
                    put("email", c.getString(c.getColumnIndexOrThrow("email")))
                    put("address", c.getString(c.getColumnIndexOrThrow("address")))
                    put("notes", c.getString(c.getColumnIndexOrThrow("notes")))
                    put("checklist_profile", c.getString(c.getColumnIndexOrThrow("checklist_profile")))
                    put("created_at", c.getString(c.getColumnIndexOrThrow("created_at")))
                    put("updated_at", c.getString(c.getColumnIndexOrThrow("updated_at")))
                }
                custById[id] = obj
                customersArr.put(obj)
            }
        }

        val docMeta = mutableMapOf<Long, Pair<String, String>>() // docId -> (customerCode, docSyncUid)
        val docsArr = JSONArray()
        val versByDoc = mutableMapOf<Long, JSONArray>()

        db.rawQuery("SELECT * FROM documents ORDER BY id ASC", null).use { d ->
            while (d.moveToNext()) {
                val did = d.getLong(d.getColumnIndexOrThrow("id"))
                val cid = d.getLong(d.getColumnIndexOrThrow("customer_id"))
                val ccode = custById[cid]?.optString("customer_code") ?: continue
                val duid = d.getString(d.getColumnIndexOrThrow("sync_uid"))
                docMeta[did] = ccode to duid
                versByDoc[did] = JSONArray()
            }
        }

        db.rawQuery("SELECT * FROM document_versions ORDER BY document_id ASC, version_num ASC", null).use { v ->
            while (v.moveToNext()) {
                val did = v.getLong(v.getColumnIndexOrThrow("document_id"))
                val meta = docMeta[did] ?: continue
                val vnum = v.getInt(v.getColumnIndexOrThrow("version_num"))
                val orig = v.getString(v.getColumnIndexOrThrow("original_name"))
                val vObj = JSONObject().apply {
                    put("version_num", vnum)
                    put("vault_rel", relVaultPath(meta.first, meta.second, vnum, orig))
                    put("local_path", v.getString(v.getColumnIndexOrThrow("file_path")))
                    put("original_name", orig)
                    put("file_format", v.getString(v.getColumnIndexOrThrow("file_format")))
                    put("size_bytes", v.getLong(v.getColumnIndexOrThrow("size_bytes")))
                    put("width", v.getInt(v.getColumnIndexOrThrow("width")))
                    put("height", v.getInt(v.getColumnIndexOrThrow("height")))
                    put("action_note", v.getString(v.getColumnIndexOrThrow("action_note")))
                    put("created_at", v.getString(v.getColumnIndexOrThrow("created_at")))
                }
                versByDoc[did]?.put(vObj)
            }
        }

        db.rawQuery("SELECT * FROM documents ORDER BY id ASC", null).use { d ->
            while (d.moveToNext()) {
                val did = d.getLong(d.getColumnIndexOrThrow("id"))
                val meta = docMeta[did] ?: continue
                docsArr.put(JSONObject().apply {
                    put("sync_uid", meta.second)
                    put("customer_code", meta.first)
                    put("title", d.getString(d.getColumnIndexOrThrow("title")))
                    put("category", d.getString(d.getColumnIndexOrThrow("category")))
                    put("current_version", d.getInt(d.getColumnIndexOrThrow("current_version")))
                    put("notes", d.getString(d.getColumnIndexOrThrow("notes")))
                    put("deleted_at", d.getString(d.getColumnIndexOrThrow("deleted_at")))
                    put("expiry_date", d.getString(d.getColumnIndexOrThrow("expiry_date")))
                    put("created_at", d.getString(d.getColumnIndexOrThrow("created_at")))
                    put("updated_at", d.getString(d.getColumnIndexOrThrow("updated_at")))
                    put("versions", versByDoc[did] ?: JSONArray())
                })
            }
        }

        val taskUidById = mutableMapOf<Long, String>()
        val tasksArr = JSONArray()
        db.rawQuery("SELECT * FROM tasks ORDER BY id ASC", null).use { t ->
            while (t.moveToNext()) {
                val tid = t.getLong(t.getColumnIndexOrThrow("id"))
                val cid = t.getLong(t.getColumnIndexOrThrow("customer_id"))
                val ccode = custById[cid]?.optString("customer_code") ?: continue
                val tuid = t.getString(t.getColumnIndexOrThrow("sync_uid"))
                taskUidById[tid] = tuid
                tasksArr.put(JSONObject().apply {
                    put("sync_uid", tuid)
                    put("customer_code", ccode)
                    put("title", t.getString(t.getColumnIndexOrThrow("title")))
                    put("category", t.getString(t.getColumnIndexOrThrow("category")))
                    put("status", t.getString(t.getColumnIndexOrThrow("status")))
                    put("fee_amount", t.getDouble(t.getColumnIndexOrThrow("fee_amount")))
                    put("discount_amount", t.getDouble(t.getColumnIndexOrThrow("discount_amount")))
                    put("due_date", t.getString(t.getColumnIndexOrThrow("due_date")))
                    put("notes", t.getString(t.getColumnIndexOrThrow("notes")))
                    put("portal_name", t.getString(t.getColumnIndexOrThrow("portal_name")))
                    put("ref_number", t.getString(t.getColumnIndexOrThrow("ref_number")))
                    put("created_at", t.getString(t.getColumnIndexOrThrow("created_at")))
                    put("updated_at", t.getString(t.getColumnIndexOrThrow("updated_at")))
                })
            }
        }

        val paysArr = JSONArray()
        db.rawQuery("SELECT * FROM payments ORDER BY id ASC", null).use { p ->
            while (p.moveToNext()) {
                val cid = p.getLong(p.getColumnIndexOrThrow("customer_id"))
                val ccode = custById[cid]?.optString("customer_code") ?: continue
                val tidIdx = p.getColumnIndexOrThrow("task_id")
                val tuid = if (p.isNull(tidIdx)) "" else (taskUidById[p.getLong(tidIdx)] ?: "")
                paysArr.put(JSONObject().apply {
                    put("sync_uid", p.getString(p.getColumnIndexOrThrow("sync_uid")))
                    put("customer_code", ccode)
                    put("task_sync_uid", tuid)
                    put("amount", p.getDouble(p.getColumnIndexOrThrow("amount")))
                    put("discount", p.getDouble(p.getColumnIndexOrThrow("discount")))
                    put("mode", p.getString(p.getColumnIndexOrThrow("mode")))
                    put("note", p.getString(p.getColumnIndexOrThrow("note")))
                    put("paid_at", p.getString(p.getColumnIndexOrThrow("paid_at")))
                })
            }
        }

        val histArr = JSONArray()
        db.rawQuery("SELECT * FROM history_logs ORDER BY id ASC", null).use { h ->
            while (h.moveToNext()) {
                val cid = h.getLong(h.getColumnIndexOrThrow("customer_id"))
                val ccode = custById[cid]?.optString("customer_code") ?: continue
                histArr.put(JSONObject().apply {
                    put("customer_code", ccode)
                    put("event_type", h.getString(h.getColumnIndexOrThrow("event_type")))
                    put("summary", h.getString(h.getColumnIndexOrThrow("summary")))
                    put("details", h.getString(h.getColumnIndexOrThrow("details")))
                    put("created_at", h.getString(h.getColumnIndexOrThrow("created_at")))
                })
            }
        }

        return JSONObject().apply {
            put("schema_version", 1)
            put("device_id", deviceId)
            put("exported_at", CustomerDbHelper.nowIso())
            put("customers", customersArr)
            put("documents", docsArr)
            put("tasks", tasksArr)
            put("payments", paysArr)
            put("family_links", JSONArray())
            put("history_logs", histArr)
        }
    }

    fun mergeSnapshot(snapshot: JSONObject, fileFetcher: ((String, File) -> Boolean)? = null): SyncStats {
        val db = dbHelper.writableDatabase
        var cCnt = 0
        var dCnt = 0
        var vCnt = 0
        var tCnt = 0
        var pCnt = 0
        var fCnt = 0

        db.beginTransaction()
        try {
            val codeToCid = mutableMapOf<String, Long>()
            db.rawQuery("SELECT id, customer_code FROM customers", null).use { c ->
                while (c.moveToNext()) codeToCid[c.getString(1).uppercase()] = c.getLong(0)
            }

            val custs = snapshot.optJSONArray("customers") ?: JSONArray()
            for (i in 0 until custs.length()) {
                val c = custs.getJSONObject(i)
                val code = c.optString("customer_code").trim()
                if (code.isEmpty()) continue
                val key = code.uppercase()
                var existingId: Long? = null
                var existingUpd = ""
                db.rawQuery("SELECT id, updated_at FROM customers WHERE UPPER(customer_code)=?", arrayOf(key)).use { cur ->
                    if (cur.moveToFirst()) {
                        existingId = cur.getLong(0)
                        existingUpd = cur.getString(1)
                    }
                }
                if (existingId == null) {
                    val cv = ContentValues().apply {
                        put("customer_code", code)
                        put("name", c.optString("name", "Customer"))
                        put("phone", c.optString("phone"))
                        put("email", c.optString("email"))
                        put("address", c.optString("address"))
                        put("notes", c.optString("notes"))
                        put("photo_path", "")
                        put("checklist_profile", c.optString("checklist_profile", "General"))
                        put("created_at", c.optString("created_at"))
                        put("updated_at", c.optString("updated_at"))
                    }
                    codeToCid[key] = db.insert("customers", null, cv)
                    cCnt++
                } else if (c.optString("updated_at") > existingUpd) {
                    val cv = ContentValues().apply {
                        put("name", c.optString("name"))
                        put("phone", c.optString("phone"))
                        put("email", c.optString("email"))
                        put("address", c.optString("address"))
                        put("notes", c.optString("notes"))
                        put("checklist_profile", c.optString("checklist_profile", "General"))
                        put("updated_at", c.optString("updated_at"))
                    }
                    db.update("customers", cv, "id=?", arrayOf(existingId.toString()))
                    cCnt++
                }
            }

            val docs = snapshot.optJSONArray("documents") ?: JSONArray()
            for (i in 0 until docs.length()) {
                val d = docs.getJSONObject(i)
                val duid = d.optString("sync_uid").trim()
                val ckey = d.optString("customer_code").trim().uppercase()
                val cid = codeToCid[ckey] ?: continue
                if (duid.isEmpty()) continue

                var localDid: Long? = null
                var localUpd = ""
                db.rawQuery("SELECT id, updated_at FROM documents WHERE sync_uid=?", arrayOf(duid)).use { cur ->
                    if (cur.moveToFirst()) {
                        localDid = cur.getLong(0)
                        localUpd = cur.getString(1)
                    }
                }
                if (localDid == null) {
                    val cv = ContentValues().apply {
                        put("customer_id", cid)
                        put("title", d.optString("title", "Document"))
                        put("category", d.optString("category", "Other"))
                        put("current_version", d.optInt("current_version", 1))
                        put("notes", d.optString("notes"))
                        put("deleted_at", d.optString("deleted_at"))
                        put("expiry_date", d.optString("expiry_date"))
                        put("sync_uid", duid)
                        put("created_at", d.optString("created_at"))
                        put("updated_at", d.optString("updated_at"))
                    }
                    localDid = db.insert("documents", null, cv)
                    dCnt++
                } else if (d.optString("updated_at") > localUpd) {
                    db.execSQL(
                        "UPDATE documents SET title=?, category=?, current_version=MAX(current_version,?), notes=?, deleted_at=?, expiry_date=?, updated_at=? WHERE id=?",
                        arrayOf(
                            d.optString("title"),
                            d.optString("category"),
                            d.optInt("current_version", 1),
                            d.optString("notes"),
                            d.optString("deleted_at"),
                            d.optString("expiry_date"),
                            d.optString("updated_at"),
                            localDid,
                        )
                    )
                }

                val vers = d.optJSONArray("versions") ?: JSONArray()
                for (vi in 0 until vers.length()) {
                    val v = vers.getJSONObject(vi)
                    val vnum = v.optInt("version_num", 1)
                    val rel = v.optString("vault_rel")
                    val orig = v.optString("original_name", "doc")
                    val docDir = File(dbHelper.vaultDir, "${CustomerDbHelper.sanitizeFilename(ckey)}/doc_$localDid").apply { mkdirs() }
                    val destFile = File(docDir, "v${vnum}_${CustomerDbHelper.sanitizeFilename(orig)}")
                    if (!destFile.isFile && fileFetcher != null && rel.isNotEmpty()) {
                        if (fileFetcher(rel, destFile)) fCnt++
                    }
                    var vId: Long? = null
                    db.rawQuery("SELECT id FROM document_versions WHERE document_id=? AND version_num=?", arrayOf(localDid.toString(), vnum.toString())).use { cur ->
                        if (cur.moveToFirst()) vId = cur.getLong(0)
                    }
                    if (vId == null) {
                        val cv = ContentValues().apply {
                            put("document_id", localDid)
                            put("version_num", vnum)
                            put("file_path", destFile.absolutePath)
                            put("original_name", orig)
                            put("file_format", v.optString("file_format"))
                            put("size_bytes", v.optLong("size_bytes"))
                            put("width", v.optInt("width"))
                            put("height", v.optInt("height"))
                            put("action_note", v.optString("action_note"))
                            put("created_at", v.optString("created_at"))
                        }
                        db.insert("document_versions", null, cv)
                        vCnt++
                    }
                }
            }

            val taskUidToId = mutableMapOf<String, Long>()
            db.rawQuery("SELECT id, sync_uid FROM tasks WHERE sync_uid!=''", null).use { cur ->
                while (cur.moveToNext()) taskUidToId[cur.getString(1)] = cur.getLong(0)
            }

            val tasks = snapshot.optJSONArray("tasks") ?: JSONArray()
            for (i in 0 until tasks.length()) {
                val t = tasks.getJSONObject(i)
                val tuid = t.optString("sync_uid").trim()
                val cid = codeToCid[t.optString("customer_code").trim().uppercase()] ?: continue
                if (tuid.isEmpty()) continue
                var existingId: Long? = null
                var existingUpd = ""
                db.rawQuery("SELECT id, updated_at FROM tasks WHERE sync_uid=?", arrayOf(tuid)).use { cur ->
                    if (cur.moveToFirst()) { existingId = cur.getLong(0); existingUpd = cur.getString(1) }
                }
                if (existingId == null) {
                    val cv = ContentValues().apply {
                        put("customer_id", cid)
                        put("title", t.optString("title"))
                        put("category", t.optString("category", "General"))
                        put("status", t.optString("status", "Pending"))
                        put("fee_amount", t.optDouble("fee_amount", 0.0))
                        put("discount_amount", t.optDouble("discount_amount", 0.0))
                        put("due_date", t.optString("due_date"))
                        put("notes", t.optString("notes"))
                        put("portal_name", t.optString("portal_name"))
                        put("ref_number", t.optString("ref_number"))
                        put("sync_uid", tuid)
                        put("created_at", t.optString("created_at"))
                        put("updated_at", t.optString("updated_at"))
                    }
                    taskUidToId[tuid] = db.insert("tasks", null, cv)
                    tCnt++
                } else if (t.optString("updated_at") > existingUpd) {
                    val cv = ContentValues().apply {
                        put("title", t.optString("title"))
                        put("category", t.optString("category"))
                        put("status", t.optString("status"))
                        put("fee_amount", t.optDouble("fee_amount"))
                        put("discount_amount", t.optDouble("discount_amount"))
                        put("due_date", t.optString("due_date"))
                        put("notes", t.optString("notes"))
                        put("portal_name", t.optString("portal_name"))
                        put("ref_number", t.optString("ref_number"))
                        put("updated_at", t.optString("updated_at"))
                    }
                    db.update("tasks", cv, "id=?", arrayOf(existingId.toString()))
                    tCnt++
                }
            }

            val pays = snapshot.optJSONArray("payments") ?: JSONArray()
            for (i in 0 until pays.length()) {
                val p = pays.getJSONObject(i)
                val puid = p.optString("sync_uid").trim()
                val cid = codeToCid[p.optString("customer_code").trim().uppercase()] ?: continue
                if (puid.isEmpty()) continue
                var exists = false
                db.rawQuery("SELECT 1 FROM payments WHERE sync_uid=?", arrayOf(puid)).use { cur -> exists = cur.moveToFirst() }
                if (exists) continue
                val tid = taskUidToId[p.optString("task_sync_uid")]
                val cv = ContentValues().apply {
                    put("customer_id", cid)
                    if (tid != null) put("task_id", tid) else putNull("task_id")
                    put("amount", p.optDouble("amount"))
                    put("discount", p.optDouble("discount", 0.0))
                    put("mode", p.optString("mode", "Cash"))
                    put("note", p.optString("note"))
                    put("sync_uid", puid)
                    put("paid_at", p.optString("paid_at"))
                }
                db.insert("payments", null, cv)
                pCnt++
            }

            val hists = snapshot.optJSONArray("history_logs") ?: JSONArray()
            for (i in 0 until hists.length()) {
                val h = hists.getJSONObject(i)
                val cid = codeToCid[h.optString("customer_code").trim().uppercase()] ?: continue
                val sum = h.optString("summary")
                val cat = h.optString("created_at")
                var exists = false
                db.rawQuery(
                    "SELECT 1 FROM history_logs WHERE customer_id=? AND created_at=? AND summary=?",
                    arrayOf(cid.toString(), cat, sum)
                ).use { cur -> exists = cur.moveToFirst() }
                if (!exists) {
                    val cv = ContentValues().apply {
                        put("customer_id", cid)
                        put("event_type", h.optString("event_type", "sync"))
                        put("summary", sum)
                        put("details", h.optString("details"))
                        put("created_at", cat)
                    }
                    db.insert("history_logs", null, cv)
                }
            }

            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        return SyncStats(cCnt, dCnt, vCnt, tCnt, pCnt, fCnt)
    }

    fun syncWithRemoteServer(serverUrl: String): SyncStats {
        val urlObj = URL(serverUrl.trim())
        val query = urlObj.query ?: ""
        val token = query.split("&").mapNotNull {
            val kv = it.split("=", limit = 2)
            if (kv.size == 2 && kv[0] == "t") kv[1] else null
        }.firstOrNull() ?: ""
        val base = "${urlObj.protocol}://${urlObj.authority}"
        val encTok = URLEncoder.encode(token, "UTF-8")

        // 1. Pull snapshot
        val snapConn = (URL("$base/api/sync/snapshot?t=$encTok").openConnection() as HttpURLConnection).apply {
            connectTimeout = 8000
            readTimeout = 15000
        }
        val remoteJson = snapConn.inputStream.bufferedReader().use { it.readText() }
        val remoteSnap = JSONObject(remoteJson)

        val merged = mergeSnapshot(remoteSnap) { rel, dest ->
            try {
                val fUrl = "$base/api/sync/file?t=$encTok&rel=${URLEncoder.encode(rel, "UTF-8")}"
                val fc = (URL(fUrl).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 8000
                    readTimeout = 20000
                }
                if (fc.responseCode == 200) {
                    dest.parentFile?.mkdirs()
                    fc.inputStream.use { inp -> dest.outputStream().use { out -> inp.copyTo(out) } }
                    true
                } else false
            } catch (_: Exception) {
                false
            }
        }

        // 2. Push local snapshot & files
        val localSnap = exportSnapshot()
        val docs = localSnap.optJSONArray("documents") ?: JSONArray()
        for (i in 0 until docs.length()) {
            val vers = docs.getJSONObject(i).optJSONArray("versions") ?: continue
            for (vi in 0 until vers.length()) {
                val v = vers.getJSONObject(vi)
                val lfile = File(v.optString("local_path"))
                val rel = v.optString("vault_rel")
                if (lfile.isFile && rel.isNotEmpty()) {
                    try {
                        val uUrl = "$base/api/sync/upload_file?t=$encTok&rel=${URLEncoder.encode(rel, "UTF-8")}"
                        val uc = (URL(uUrl).openConnection() as HttpURLConnection).apply {
                            requestMethod = "POST"
                            doOutput = true
                            connectTimeout = 8000
                            readTimeout = 20000
                        }
                        lfile.inputStream().use { inp -> uc.outputStream.use { out -> inp.copyTo(out) } }
                        uc.responseCode
                    } catch (_: Exception) {
                    }
                }
            }
        }

        val pushConn = (URL("$base/api/sync/push?t=$encTok").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connectTimeout = 8000
            readTimeout = 15000
        }
        pushConn.outputStream.use { it.write(localSnap.toString().toByteArray(Charsets.UTF_8)) }
        pushConn.responseCode
        dbHelper.setSetting("last_sync_at", CustomerDbHelper.nowIso())
        return merged
    }

    fun syncWithFolder(syncDir: File): SyncStats {
        val recDir = File(syncDir, "records").apply { mkdirs() }
        val vaultShared = File(syncDir, "vault").apply { mkdirs() }
        val devId = getOrCreateDeviceId()

        var totalC = 0
        var totalD = 0
        var totalV = 0
        var totalT = 0
        var totalP = 0
        var totalF = 0

        recDir.listFiles { f -> f.isFile && f.name.endsWith(".json") && f.nameWithoutExtension != devId }
            ?.sortedBy { it.name }
            ?.forEach { jf ->
                try {
                    val snap = JSONObject(jf.readText(Charsets.UTF_8))
                    val st = mergeSnapshot(snap) { rel, dest ->
                        val src = File(vaultShared, rel)
                        if (src.isFile) {
                            dest.parentFile?.mkdirs()
                            src.copyTo(dest, overwrite = false)
                            true
                        } else false
                    }
                    totalC += st.customers; totalD += st.documents; totalV += st.versions
                    totalT += st.tasks; totalP += st.payments; totalF += st.files
                } catch (_: Exception) {
                }
            }

        val mine = exportSnapshot()
        val docs = mine.optJSONArray("documents") ?: JSONArray()
        for (i in 0 until docs.length()) {
            val vers = docs.getJSONObject(i).optJSONArray("versions") ?: continue
            for (vi in 0 until vers.length()) {
                val v = vers.getJSONObject(vi)
                val lf = File(v.optString("local_path"))
                val rel = v.optString("vault_rel")
                if (lf.isFile && rel.isNotEmpty()) {
                    val target = File(vaultShared, rel)
                    if (!target.isFile) {
                        target.parentFile?.mkdirs()
                        lf.copyTo(target, overwrite = false)
                        totalF++
                    }
                }
            }
        }
        val tmp = File(recDir, ".$devId.json.tmp")
        val finalFile = File(recDir, "$devId.json")
        tmp.writeText(mine.toString(2), Charsets.UTF_8)
        tmp.renameTo(finalFile)
        dbHelper.setSetting("last_sync_at", CustomerDbHelper.nowIso())
        return SyncStats(totalC, totalD, totalV, totalT, totalP, totalF)
    }
}
