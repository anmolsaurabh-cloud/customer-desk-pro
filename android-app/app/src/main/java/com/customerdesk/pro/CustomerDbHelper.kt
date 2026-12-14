package com.customerdesk.pro

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.io.File
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import java.util.UUID

data class CustomerRow(
    val id: Long,
    val customerCode: String,
    val name: String,
    val phone: String,
    val email: String,
    val address: String,
    val notes: String,
    val photoPath: String,
    val checklistProfile: String,
    val createdAt: String,
    val updatedAt: String,
    val docCount: Int = 0,
    val openTasks: Int = 0,
    val balanceDue: Double = 0.0,
)

data class DocumentRow(
    val id: Long,
    val customerId: Long,
    val title: String,
    val category: String,
    val currentVersion: Int,
    val notes: String,
    val expiryDate: String,
    val syncUid: String,
    val latestPath: String,
    val latestFormat: String,
    val latestSize: Long,
)

data class VersionRow(
    val id: Long,
    val versionNum: Int,
    val filePath: String,
    val originalName: String,
    val fileFormat: String,
    val sizeBytes: Long,
    val actionNote: String,
    val createdAt: String,
)

data class TaskRow(
    val id: Long,
    val customerId: Long,
    val customerCode: String,
    val customerName: String,
    val title: String,
    val category: String,
    val status: String,
    val feeAmount: Double,
    val discountAmount: Double,
    val dueDate: String,
    val portalName: String,
    val refNumber: String,
    val notes: String,
    val syncUid: String,
    val daysLeft: Int = 999,
)

data class PaymentRow(
    val id: Long,
    val customerId: Long,
    val amount: Double,
    val discount: Double,
    val mode: String,
    val note: String,
    val paidAt: String,
    val runningDue: Double,
)

data class HistoryRow(
    val id: Long,
    val eventType: String,
    val summary: String,
    val details: String,
    val createdAt: String,
)

data class DashboardStats(
    val customers: Int,
    val dueTasks: Int,
    val doneTasks: Int,
    val totalPaid: Double,
    val totalDue: Double,
)

class CustomerDbHelper(context: Context) :
    SQLiteOpenHelper(context, "customer_desk.db", null, 1) {

    val vaultDir: File = File(context.filesDir, "vault").apply { mkdirs() }
    private val rng = SecureRandom()

    override fun onConfigure(db: SQLiteDatabase) {
        super.onConfigure(db)
        db.setForeignKeyConstraintsEnabled(true)
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                photo_path TEXT NOT NULL DEFAULT '',
                checklist_profile TEXT NOT NULL DEFAULT 'General',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Other',
                current_version INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT '',
                deleted_at TEXT NOT NULL DEFAULT '',
                expiry_date TEXT NOT NULL DEFAULT '',
                sync_uid TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS document_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                version_num INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                original_name TEXT NOT NULL,
                file_format TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                action_note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(document_id, version_num)
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General',
                status TEXT NOT NULL DEFAULT 'Pending',
                fee_amount REAL NOT NULL DEFAULT 0.0,
                discount_amount REAL NOT NULL DEFAULT 0.0,
                due_date TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                portal_name TEXT NOT NULL DEFAULT '',
                ref_number TEXT NOT NULL DEFAULT '',
                sync_uid TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
                amount REAL NOT NULL,
                discount REAL NOT NULL DEFAULT 0.0,
                mode TEXT NOT NULL DEFAULT 'Cash',
                note TEXT NOT NULL DEFAULT '',
                sync_uid TEXT NOT NULL DEFAULT '',
                paid_at TEXT NOT NULL
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS history_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                summary TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS customer_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                related_customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                relation TEXT NOT NULL DEFAULT 'Family',
                created_at TEXT NOT NULL,
                UNIQUE(customer_id, related_customer_id)
            );
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = onCreate(db)

    companion object {
        fun nowIso(): String = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(Date())
        fun todayIso(): String = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
        fun newUid(): String = UUID.randomUUID().toString().replace("-", "")
        fun sanitizeFilename(name: String): String =
            name.replace(Regex("[^A-Za-z0-9._-]+"), "_").trim('.', '_').ifEmpty { "document" }
    }

    fun getSetting(key: String, defaultValue: String = ""): String {
        readableDatabase.rawQuery("SELECT value FROM app_settings WHERE key = ?", arrayOf(key)).use { c ->
            if (c.moveToFirst()) return c.getString(0)
        }
        return defaultValue
    }

    fun setSetting(key: String, value: String) {
        val cv = ContentValues().apply {
            put("key", key)
            put("value", value)
            put("updated_at", nowIso())
        }
        writableDatabase.insertWithOnConflict("app_settings", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    private fun nextCustomerCode(db: SQLiteDatabase): String {
        val chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        while (true) {
            val sb = StringBuilder("CUST-")
            repeat(6) { sb.append(chars[rng.nextInt(chars.length)]) }
            val code = sb.toString()
            db.rawQuery("SELECT 1 FROM customers WHERE customer_code = ?", arrayOf(code)).use { c ->
                if (!c.moveToFirst()) return code
            }
        }
    }

    private fun logHistory(db: SQLiteDatabase, customerId: Long, type: String, summary: String, details: String = "") {
        val cv = ContentValues().apply {
            put("customer_id", customerId)
            put("event_type", type)
            put("summary", summary)
            put("details", details)
            put("created_at", nowIso())
        }
        db.insert("history_logs", null, cv)
    }

    fun getDashboardStats(): DashboardStats {
        val db = readableDatabase
        var custCnt = 0
        var dueT = 0
        var doneT = 0
        var grossFee = 0.0
        var taskDisc = 0.0
        var totalPaid = 0.0
        var payDisc = 0.0

        db.rawQuery("SELECT COUNT(*) FROM customers", null).use { if (it.moveToFirst()) custCnt = it.getInt(0) }
        db.rawQuery(
            """
            SELECT
              COALESCE(SUM(CASE WHEN status IN ('Pending','In Progress') THEN 1 ELSE 0 END), 0),
              COALESCE(SUM(CASE WHEN status IN ('Completed','Delivered') THEN 1 ELSE 0 END), 0),
              COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN fee_amount ELSE 0 END), 0.0),
              COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN discount_amount ELSE 0 END), 0.0)
            FROM tasks
            """.trimIndent(),
            null
        ).use {
            if (it.moveToFirst()) {
                dueT = it.getInt(0)
                doneT = it.getInt(1)
                grossFee = it.getDouble(2)
                taskDisc = it.getDouble(3)
            }
        }
        db.rawQuery("SELECT COALESCE(SUM(amount), 0.0), COALESCE(SUM(discount), 0.0) FROM payments", null).use {
            if (it.moveToFirst()) {
                totalPaid = it.getDouble(0)
                payDisc = it.getDouble(1)
            }
        }
        val totalDue = maxOf(0.0, grossFee - taskDisc - payDisc - totalPaid)
        return DashboardStats(custCnt, dueT, doneT, totalPaid, totalDue)
    }

    fun createCustomer(
        name: String,
        phone: String = "",
        email: String = "",
        address: String = "",
        notes: String = "",
    ): Long {
        val db = writableDatabase
        val ts = nowIso()
        val code = nextCustomerCode(db)
        val cv = ContentValues().apply {
            put("customer_code", code)
            put("name", name.trim())
            put("phone", phone.trim())
            put("email", email.trim())
            put("address", address.trim())
            put("notes", notes.trim())
            put("photo_path", "")
            put("checklist_profile", "General")
            put("created_at", ts)
            put("updated_at", ts)
        }
        val id = db.insert("customers", null, cv)
        logHistory(db, id, "customer", "Customer registered: ${name.trim()} ($code)", phone.trim())
        return id
    }

    fun searchCustomers(query: String = ""): List<CustomerRow> {
        val q = query.trim()
        val like = "%$q%"
        val sql = if (q.isEmpty()) {
            """
            SELECT c.*,
              (SELECT COUNT(*) FROM documents d WHERE d.customer_id = c.id AND COALESCE(d.deleted_at,'') = '') AS doc_cnt,
              (SELECT COUNT(*) FROM tasks t WHERE t.customer_id = c.id AND t.status IN ('Pending','In Progress')) AS open_t,
              (SELECT COALESCE(SUM(t.fee_amount - t.discount_amount), 0.0) FROM tasks t WHERE t.customer_id = c.id AND t.status != 'Cancelled') AS net_fee,
              (SELECT COALESCE(SUM(p.amount + p.discount), 0.0) FROM payments p WHERE p.customer_id = c.id) AS settled
            FROM customers c
            ORDER BY c.updated_at DESC, c.id DESC
            """.trimIndent()
        } else {
            """
            SELECT c.*,
              (SELECT COUNT(*) FROM documents d WHERE d.customer_id = c.id AND COALESCE(d.deleted_at,'') = '') AS doc_cnt,
              (SELECT COUNT(*) FROM tasks t WHERE t.customer_id = c.id AND t.status IN ('Pending','In Progress')) AS open_t,
              (SELECT COALESCE(SUM(t.fee_amount - t.discount_amount), 0.0) FROM tasks t WHERE t.customer_id = c.id AND t.status != 'Cancelled') AS net_fee,
              (SELECT COALESCE(SUM(p.amount + p.discount), 0.0) FROM payments p WHERE p.customer_id = c.id) AS settled
            FROM customers c
            WHERE UPPER(c.customer_code) LIKE UPPER(?)
               OR LOWER(c.name) LIKE LOWER(?)
               OR c.phone LIKE ?
               OR LOWER(c.email) LIKE LOWER(?)
            ORDER BY c.updated_at DESC, c.id DESC
            """.trimIndent()
        }
        val args = if (q.isEmpty()) null else arrayOf(like, like, like, like)
        val out = mutableListOf<CustomerRow>()
        readableDatabase.rawQuery(sql, args).use { c ->
            while (c.moveToNext()) {
                val net = c.getDouble(c.getColumnIndexOrThrow("net_fee"))
                val settled = c.getDouble(c.getColumnIndexOrThrow("settled"))
                out.add(
                    CustomerRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        customerCode = c.getString(c.getColumnIndexOrThrow("customer_code")),
                        name = c.getString(c.getColumnIndexOrThrow("name")),
                        phone = c.getString(c.getColumnIndexOrThrow("phone")),
                        email = c.getString(c.getColumnIndexOrThrow("email")),
                        address = c.getString(c.getColumnIndexOrThrow("address")),
                        notes = c.getString(c.getColumnIndexOrThrow("notes")),
                        photoPath = c.getString(c.getColumnIndexOrThrow("photo_path")),
                        checklistProfile = c.getString(c.getColumnIndexOrThrow("checklist_profile")),
                        createdAt = c.getString(c.getColumnIndexOrThrow("created_at")),
                        updatedAt = c.getString(c.getColumnIndexOrThrow("updated_at")),
                        docCount = c.getInt(c.getColumnIndexOrThrow("doc_cnt")),
                        openTasks = c.getInt(c.getColumnIndexOrThrow("open_t")),
                        balanceDue = maxOf(0.0, net - settled),
                    )
                )
            }
        }
        return out
    }

    fun getCustomer(id: Long): CustomerRow? =
        searchCustomers("").firstOrNull { it.id == id }

    fun getExpiringTasks(daysAhead: Int = 3): List<TaskRow> {
        val sdf = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        val todayCal = Calendar.getInstance()
        val todayStr = sdf.format(todayCal.time)
        val todayDate = sdf.parse(todayStr) ?: Date()
        val cutCal = Calendar.getInstance().apply { add(Calendar.DAY_OF_YEAR, daysAhead) }
        val cutoffStr = sdf.format(cutCal.time)

        val out = mutableListOf<TaskRow>()
        readableDatabase.rawQuery(
            """
            SELECT t.*, c.customer_code, c.name AS cname
            FROM tasks t
            JOIN customers c ON c.id = t.customer_id
            WHERE t.status IN ('Pending', 'In Progress')
              AND t.due_date != ''
              AND substr(t.due_date, 1, 10) <= ?
            ORDER BY substr(t.due_date, 1, 10) ASC, t.id ASC
            """.trimIndent(),
            arrayOf(cutoffStr)
        ).use { c ->
            while (c.moveToNext()) {
                val due = c.getString(c.getColumnIndexOrThrow("due_date"))
                val diffDays = try {
                    val d = sdf.parse(due.take(10))
                    if (d != null) ((d.time - todayDate.time) / 86_400_000L).toInt() else 999
                } catch (_: Exception) { 999 }
                out.add(
                    TaskRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        customerId = c.getLong(c.getColumnIndexOrThrow("customer_id")),
                        customerCode = c.getString(c.getColumnIndexOrThrow("customer_code")),
                        customerName = c.getString(c.getColumnIndexOrThrow("cname")),
                        title = c.getString(c.getColumnIndexOrThrow("title")),
                        category = c.getString(c.getColumnIndexOrThrow("category")),
                        status = c.getString(c.getColumnIndexOrThrow("status")),
                        feeAmount = c.getDouble(c.getColumnIndexOrThrow("fee_amount")),
                        discountAmount = c.getDouble(c.getColumnIndexOrThrow("discount_amount")),
                        dueDate = due,
                        portalName = c.getString(c.getColumnIndexOrThrow("portal_name")),
                        refNumber = c.getString(c.getColumnIndexOrThrow("ref_number")),
                        notes = c.getString(c.getColumnIndexOrThrow("notes")),
                        syncUid = c.getString(c.getColumnIndexOrThrow("sync_uid")),
                        daysLeft = diffDays,
                    )
                )
            }
        }
        return out
    }

    fun listCustomerDocuments(customerId: Long): List<DocumentRow> {
        val out = mutableListOf<DocumentRow>()
        readableDatabase.rawQuery(
            """
            SELECT d.*, COALESCE(v.file_path,'') AS lp, COALESCE(v.file_format,'') AS lf, COALESCE(v.size_bytes,0) AS ls
            FROM documents d
            LEFT JOIN document_versions v ON v.document_id = d.id AND v.version_num = d.current_version
            WHERE d.customer_id = ? AND COALESCE(d.deleted_at,'') = ''
            ORDER BY d.updated_at DESC, d.id DESC
            """.trimIndent(),
            arrayOf(customerId.toString())
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    DocumentRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        customerId = customerId,
                        title = c.getString(c.getColumnIndexOrThrow("title")),
                        category = c.getString(c.getColumnIndexOrThrow("category")),
                        currentVersion = c.getInt(c.getColumnIndexOrThrow("current_version")),
                        notes = c.getString(c.getColumnIndexOrThrow("notes")),
                        expiryDate = c.getString(c.getColumnIndexOrThrow("expiry_date")),
                        syncUid = c.getString(c.getColumnIndexOrThrow("sync_uid")),
                        latestPath = c.getString(c.getColumnIndexOrThrow("lp")),
                        latestFormat = c.getString(c.getColumnIndexOrThrow("lf")),
                        latestSize = c.getLong(c.getColumnIndexOrThrow("ls")),
                    )
                )
            }
        }
        return out
    }

    fun listDocumentVersions(documentId: Long): List<VersionRow> {
        val out = mutableListOf<VersionRow>()
        readableDatabase.rawQuery(
            "SELECT * FROM document_versions WHERE document_id = ? ORDER BY version_num DESC",
            arrayOf(documentId.toString())
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    VersionRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        versionNum = c.getInt(c.getColumnIndexOrThrow("version_num")),
                        filePath = c.getString(c.getColumnIndexOrThrow("file_path")),
                        originalName = c.getString(c.getColumnIndexOrThrow("original_name")),
                        fileFormat = c.getString(c.getColumnIndexOrThrow("file_format")),
                        sizeBytes = c.getLong(c.getColumnIndexOrThrow("size_bytes")),
                        actionNote = c.getString(c.getColumnIndexOrThrow("action_note")),
                        createdAt = c.getString(c.getColumnIndexOrThrow("created_at")),
                    )
                )
            }
        }
        return out
    }

    fun addDocumentFromBytes(
        customerId: Long,
        customerCode: String,
        title: String,
        category: String,
        origName: String,
        bytes: ByteArray,
    ): Long {
        val db = writableDatabase
        val ts = nowIso()
        val uid = newUid()
        val fmt = origName.substringAfterLast('.', "BIN").uppercase(Locale.US).let { if (it == "JPG") "JPEG" else it }
        val docCv = ContentValues().apply {
            put("customer_id", customerId)
            put("title", title.trim().ifEmpty { "Document" })
            put("category", category.trim().ifEmpty { "Other" })
            put("current_version", 1)
            put("notes", "Added from Mobile")
            put("sync_uid", uid)
            put("created_at", ts)
            put("updated_at", ts)
        }
        val docId = db.insert("documents", null, docCv)
        val docDir = File(vaultDir, "${sanitizeFilename(customerCode)}/doc_$docId").apply { mkdirs() }
        val destFile = File(docDir, "v1_${sanitizeFilename(origName)}")
        destFile.writeBytes(bytes)

        val vCv = ContentValues().apply {
            put("document_id", docId)
            put("version_num", 1)
            put("file_path", destFile.absolutePath)
            put("original_name", origName)
            put("file_format", fmt)
            put("size_bytes", bytes.size)
            put("width", 0)
            put("height", 0)
            put("action_note", "Mobile upload (v1)")
            put("created_at", ts)
        }
        db.insert("document_versions", null, vCv)
        db.execSQL("UPDATE customers SET updated_at = ? WHERE id = ?", arrayOf(ts, customerId))
        logHistory(db, customerId, "document", "Document added on Mobile: $title (v1)", fmt)
        return docId
    }

    fun listCustomerTasks(customerId: Long): List<TaskRow> {
        val cust = getCustomer(customerId) ?: return emptyList()
        val out = mutableListOf<TaskRow>()
        readableDatabase.rawQuery(
            "SELECT * FROM tasks WHERE customer_id = ? ORDER BY updated_at DESC, id DESC",
            arrayOf(customerId.toString())
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    TaskRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        customerId = customerId,
                        customerCode = cust.customerCode,
                        customerName = cust.name,
                        title = c.getString(c.getColumnIndexOrThrow("title")),
                        category = c.getString(c.getColumnIndexOrThrow("category")),
                        status = c.getString(c.getColumnIndexOrThrow("status")),
                        feeAmount = c.getDouble(c.getColumnIndexOrThrow("fee_amount")),
                        discountAmount = c.getDouble(c.getColumnIndexOrThrow("discount_amount")),
                        dueDate = c.getString(c.getColumnIndexOrThrow("due_date")),
                        portalName = c.getString(c.getColumnIndexOrThrow("portal_name")),
                        refNumber = c.getString(c.getColumnIndexOrThrow("ref_number")),
                        notes = c.getString(c.getColumnIndexOrThrow("notes")),
                        syncUid = c.getString(c.getColumnIndexOrThrow("sync_uid")),
                    )
                )
            }
        }
        return out
    }

    fun createTask(
        customerId: Long,
        title: String,
        category: String = "General",
        feeAmount: Double = 0.0,
        discountAmount: Double = 0.0,
        dueDate: String = todayIso(),
        portalName: String = "",
        refNumber: String = "",
    ): Long {
        val db = writableDatabase
        val ts = nowIso()
        val cv = ContentValues().apply {
            put("customer_id", customerId)
            put("title", title.trim())
            put("category", category.trim().ifEmpty { "General" })
            put("status", "Pending")
            put("fee_amount", feeAmount)
            put("discount_amount", discountAmount)
            put("due_date", dueDate.trim())
            put("portal_name", portalName.trim())
            put("ref_number", refNumber.trim())
            put("notes", "")
            put("sync_uid", newUid())
            put("created_at", ts)
            put("updated_at", ts)
        }
        val id = db.insert("tasks", null, cv)
        db.execSQL("UPDATE customers SET updated_at = ? WHERE id = ?", arrayOf(ts, customerId))
        logHistory(db, customerId, "task", "Task added: ${title.trim()} (₹$feeAmount)", portalName)
        return id
    }

    fun updateTaskStatus(taskId: Long, customerId: Long, newStatus: String) {
        val db = writableDatabase
        val ts = nowIso()
        db.execSQL("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", arrayOf(newStatus, ts, taskId))
        db.execSQL("UPDATE customers SET updated_at = ? WHERE id = ?", arrayOf(ts, customerId))
        logHistory(db, customerId, "task", "Task status updated -> $newStatus", "")
    }

    fun addPayment(
        customerId: Long,
        amount: Double,
        discount: Double = 0.0,
        mode: String = "Cash",
        note: String = "",
        paidDate: String = todayIso(),
    ): Long {
        val db = writableDatabase
        val timePart = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
        val paidAt = "${paidDate.take(10)} $timePart"
        val cv = ContentValues().apply {
            put("customer_id", customerId)
            put("amount", amount)
            put("discount", discount)
            put("mode", mode)
            put("note", note.trim())
            put("sync_uid", newUid())
            put("paid_at", paidAt)
        }
        val id = db.insert("payments", null, cv)
        db.execSQL("UPDATE customers SET updated_at = ? WHERE id = ?", arrayOf(nowIso(), customerId))
        logHistory(db, customerId, "payment", "Payment (${paidDate.take(10)}): ₹$amount via $mode", note)
        return id
    }

    fun listCustomerPayments(customerId: Long): List<PaymentRow> {
        val db = readableDatabase
        var baseOwed = 0.0
        db.rawQuery(
            "SELECT COALESCE(SUM(fee_amount - discount_amount), 0.0) FROM tasks WHERE customer_id = ? AND status != 'Cancelled'",
            arrayOf(customerId.toString())
        ).use { if (it.moveToFirst()) baseOwed = maxOf(0.0, it.getDouble(0)) }

        var cum = 0.0
        val asc = mutableListOf<PaymentRow>()
        db.rawQuery(
            "SELECT * FROM payments WHERE customer_id = ? ORDER BY paid_at ASC, id ASC",
            arrayOf(customerId.toString())
        ).use { c ->
            while (c.moveToNext()) {
                val amt = c.getDouble(c.getColumnIndexOrThrow("amount"))
                val disc = c.getDouble(c.getColumnIndexOrThrow("discount"))
                cum += amt + disc
                asc.add(
                    PaymentRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        customerId = customerId,
                        amount = amt,
                        discount = disc,
                        mode = c.getString(c.getColumnIndexOrThrow("mode")),
                        note = c.getString(c.getColumnIndexOrThrow("note")),
                        paidAt = c.getString(c.getColumnIndexOrThrow("paid_at")),
                        runningDue = maxOf(0.0, baseOwed - cum),
                    )
                )
            }
        }
        return asc.reversed()
    }

    fun getFinancialSummary(customerId: Long): Map<String, Double> {
        val db = readableDatabase
        var fee = 0.0
        var tDisc = 0.0
        var paid = 0.0
        var pDisc = 0.0
        db.rawQuery(
            "SELECT COALESCE(SUM(fee_amount),0), COALESCE(SUM(discount_amount),0) FROM tasks WHERE customer_id=? AND status!='Cancelled'",
            arrayOf(customerId.toString())
        ).use { if (it.moveToFirst()) { fee = it.getDouble(0); tDisc = it.getDouble(1) } }
        db.rawQuery(
            "SELECT COALESCE(SUM(amount),0), COALESCE(SUM(discount),0) FROM payments WHERE customer_id=?",
            arrayOf(customerId.toString())
        ).use { if (it.moveToFirst()) { paid = it.getDouble(0); pDisc = it.getDouble(1) } }
        val totalDisc = tDisc + pDisc
        val net = maxOf(0.0, fee - totalDisc)
        val due = maxOf(0.0, net - paid)
        return mapOf("fee" to fee, "discount" to totalDisc, "net" to net, "paid" to paid, "due" to due)
    }

    fun listCustomerHistory(customerId: Long): List<HistoryRow> {
        val out = mutableListOf<HistoryRow>()
        readableDatabase.rawQuery(
            "SELECT * FROM history_logs WHERE customer_id = ? ORDER BY created_at DESC, id DESC",
            arrayOf(customerId.toString())
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    HistoryRow(
                        id = c.getLong(c.getColumnIndexOrThrow("id")),
                        eventType = c.getString(c.getColumnIndexOrThrow("event_type")),
                        summary = c.getString(c.getColumnIndexOrThrow("summary")),
                        details = c.getString(c.getColumnIndexOrThrow("details")),
                        createdAt = c.getString(c.getColumnIndexOrThrow("created_at")),
                    )
                )
            }
        }
        return out
    }
}
