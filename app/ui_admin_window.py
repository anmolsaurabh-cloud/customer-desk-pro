"""Native PySide6 Admin Console Window (ADMIN-1 Support & ADMIN-2 Full Owner).

Synced live with the shared `portal/` backend (zero webview).
- ADMIN-1: Customer list + password-gated Unlock -> opens full CustomerPortalWindow, Tasks/Calendar, Payments & History.
- ADMIN-2: All of the above PLUS +New Customer, Edit / Reset Password, direct Open Vault (no password), and Categories.
"""

from __future__ import annotations

from pathlib import Path

try:
    from net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg
except ImportError:
    from app.net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg  # type: ignore[no-redef]

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from local_legacy_migrator import (
        find_default_legacy_db,
        load_migrated_registry,
        scan_legacy_customers,
        sync_legacy_customer_to_cloud,
    )
    from ui_customer_window import CustomerPortalWindow
    from ui_theme import STUDIO_QSS
except ImportError:
    from app.local_legacy_migrator import (  # type: ignore[no-redef]
        find_default_legacy_db,
        load_migrated_registry,
        scan_legacy_customers,
        sync_legacy_customer_to_cloud,
    )
    from app.ui_customer_window import CustomerPortalWindow  # type: ignore[no-redef]
    from app.ui_theme import STUDIO_QSS  # type: ignore[no-redef]


class _LegacySyncWorker(QThread):
    progress_info = Signal(str, dict)
    finished_key = Signal(str, dict)
    failed_key = Signal(str, str)

    def __init__(self, source_key: str, kwargs: dict) -> None:
        super().__init__()
        self.source_key = source_key
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            res = sync_legacy_customer_to_cloud(
                **self._kwargs,
                status_cb=lambda info: self.progress_info.emit(self.source_key, info),
            )
            self.finished_key.emit(self.source_key, res)
        except Exception as exc:
            self.failed_key.emit(self.source_key, str(exc))


class AdminPortalWindow(QDialog):
    def __init__(self, base_url: str, token: str, admin_info: dict, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.admin_info = dict(admin_info or {})
        self.admin_id = str(self.admin_info.get("admin_id", "")).upper()
        self.is_owner = bool(
            self.admin_info.get("is_owner")
            or self.admin_info.get("role") == "backup_admin"
            or self.admin_id == "ADMIN-2"
        )
        self.customers: list[dict] = []
        self.tasks: list[dict] = []
        self._http = KeepAliveHttpClient(self.base_url)
        self._cache = DesktopDiskCache()
        self._refresh_gen = 0
        self._had_cache = False
        self.legacy_db_path: Path | None = find_default_legacy_db()
        self.legacy_customers: list[dict] = []
        self._sync_workers: dict[str, _LegacySyncWorker] = {}
        self._sync_states: dict[str, dict] = {}
        self._legacy_tile_labels: dict[str, QLabel] = {}

        role_lbl = "Full Owner Access" if self.is_owner else "Support Mode"
        self.setWindowTitle(f"Customer Desk Pro — {self.admin_id} ({role_lbl})")
        self.resize(1120, 680)
        self.setStyleSheet(STUDIO_QSS)

        root = QVBoxLayout(self)
        hdr = QHBoxLayout()
        title = QLabel(f"<b>{self.admin_info.get('display_name', self.admin_id)}</b> &nbsp; [{role_lbl}]")
        title.setStyleSheet("font-size:15px;")
        hdr.addWidget(title)
        self.sync_status_lbl = QLabel("Loading...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:12px;padding:0 10px;")
        hdr.addWidget(self.sync_status_lbl)
        hdr.addStretch()
        btn_ref = QPushButton("Refresh All")
        btn_ref.clicked.connect(lambda _c=False: self.refresh_all(silent=False))
        hdr.addWidget(btn_ref)
        root.addLayout(hdr)

        tabs = QTabWidget()

        # ── Tab 1: Customers ────────────────────────────────────────────────
        cust_tab = QWidget()
        cl = QVBoxLayout(cust_tab)
        self.cust_search = QLineEdit()
        self.cust_search.setPlaceholderText("Search customers by name, ID, or phone...")
        self.cust_search.textChanged.connect(self._render_customers)
        cl.addWidget(self.cust_search)
        self.cust_list = QListWidget()
        self.cust_list.setStyleSheet(
            "QListWidget { background:#0e1628; border:1px solid #1e2d4a; border-radius:12px; padding:6px; }"
            "QListWidget::item { padding:4px; border-radius:10px; margin-bottom:4px; }"
            "QListWidget::item:selected { background:#1d4ed8; }"
        )
        self.cust_list.itemDoubleClicked.connect(
            lambda _it: self.open_vault_direct() if self.is_owner else self.unlock_customer()
        )
        cl.addWidget(self.cust_list, 1)
        c_btns = QHBoxLayout()
        if self.is_owner:
            b_new = QPushButton("+ New Customer")
            b_new.clicked.connect(self.new_customer)
            b_edit = QPushButton("Edit / Reset PW")
            b_edit.clicked.connect(self.edit_customer)
            b_open = QPushButton("Open Vault (Direct)")
            b_open.clicked.connect(self.open_vault_direct)
            b_adm = QPushButton("Manage Admins (ADMIN-1 / ADMIN-2)")
            b_adm.clicked.connect(self.open_manage_admins)
            c_btns.addWidget(b_new)
            c_btns.addWidget(b_edit)
            c_btns.addWidget(b_open)
            c_btns.addWidget(b_adm)
        else:
            b_new1 = QPushButton("+ New Customer")
            b_new1.clicked.connect(self.new_customer)
            b_unlock = QPushButton("Unlock Customer Vault (Password)")
            b_unlock.clicked.connect(self.unlock_customer)
            b_del = QPushButton("Delete (Move to Trash)")
            b_del.clicked.connect(self.delete_customer)
            b_trash = QPushButton("Trash / Recover (30 Days)")
            b_trash.clicked.connect(self.open_trash_dialog)
            c_btns.addWidget(b_new1)
            c_btns.addWidget(b_unlock)
            c_btns.addWidget(b_del)
            c_btns.addWidget(b_trash)
        c_btns.addStretch()
        cl.addLayout(c_btns)
        tabs.addTab(cust_tab, "Customers")

        # ── Tab 2: Tasks & Calendar ─────────────────────────────────────────
        task_tab = QWidget()
        tl = QVBoxLayout(task_tab)
        self.task_list = QListWidget()
        tl.addWidget(self.task_list, 1)
        t_btns = QHBoxLayout()
        b_add_t = QPushButton("+ Add Task (Calendar / GST / Discount)")
        b_add_t.clicked.connect(self.add_task)
        b_done_t = QPushButton("Mark Selected Completed")
        b_done_t.clicked.connect(self.complete_selected_task)
        t_btns.addWidget(b_add_t)
        t_btns.addWidget(b_done_t)
        t_btns.addStretch()
        tl.addLayout(t_btns)
        tabs.addTab(task_tab, "Tasks & Calendar")

        # ── Tab 3: Payments & History ───────────────────────────────────────
        pay_tab = QWidget()
        pl = QVBoxLayout(pay_tab)
        self.pay_total_lbl = QLabel("Total Collection: ₹0.00")
        self.pay_total_lbl.setStyleSheet("font-size:15px;font-weight:bold;color:#34d399;")
        pl.addWidget(self.pay_total_lbl)
        self.pay_list = QListWidget()
        pl.addWidget(self.pay_list, 1)
        b_add_p = QPushButton("+ Record Payment")
        b_add_p.clicked.connect(self.add_payment)
        pl.addWidget(b_add_p)
        tabs.addTab(pay_tab, "Payments & History")

        # ── Tab 4: Old Local Customers (Assign ID/PW & Sync to Cloud) ───────
        old_tab = QWidget()
        ol = QVBoxLayout(old_tab)
        db_hdr = QHBoxLayout()
        self.legacy_db_lbl = QLabel(f"Local DB: {self.legacy_db_path or 'Not detected'}")
        self.legacy_db_lbl.setStyleSheet("color:#94a3b8;font-size:12px;")
        db_hdr.addWidget(self.legacy_db_lbl, 1)
        b_pick_db = QPushButton("Choose .db File...")
        b_pick_db.clicked.connect(self.choose_legacy_db)
        b_ref_old = QPushButton("Rescan Local")
        b_ref_old.clicked.connect(self._refresh_legacy_customers)
        b_bkp_now = QPushButton("Backup DB to Cloud Now")
        b_bkp_now.clicked.connect(self.backup_cloud_db_now)
        db_hdr.addWidget(b_pick_db)
        db_hdr.addWidget(b_ref_old)
        db_hdr.addWidget(b_bkp_now)
        ol.addLayout(db_hdr)

        self.legacy_search = QLineEdit()
        self.legacy_search.setPlaceholderText("Search old customers by ID, name, or phone...")
        self.legacy_search.textChanged.connect(self._render_legacy_customers)
        ol.addWidget(self.legacy_search)

        self.legacy_live_banner = QLabel("Select an old customer and click 'Assign ID / Password' — popup closes immediately while files back up in background.")
        self.legacy_live_banner.setStyleSheet("color:#7dd3fc;background:#0b1222;border:1px solid #1e2d4a;border-radius:8px;padding:7px 10px;font-size:12px;")
        ol.addWidget(self.legacy_live_banner)

        self.legacy_list = QListWidget()
        self.legacy_list.setStyleSheet(
            "QListWidget { background:#0e1628; border:1px solid #1e2d4a; border-radius:12px; padding:6px; }"
            "QListWidget::item { padding:4px; border-radius:10px; margin-bottom:4px; }"
            "QListWidget::item:selected { background:#1d4ed8; }"
        )
        self.legacy_list.itemDoubleClicked.connect(lambda _it: self.assign_and_sync_legacy_customer())
        ol.addWidget(self.legacy_list, 1)

        old_btns = QHBoxLayout()
        b_assign = QPushButton("Assign ID / Password && Sync to Cloud")
        b_assign.clicked.connect(self.assign_and_sync_legacy_customer)
        old_btns.addWidget(b_assign)
        old_btns.addStretch()
        ol.addLayout(old_btns)

        self.tabs = tabs
        self.legacy_tab_idx = tabs.addTab(old_tab, "Old Local Customers")

        root.addWidget(tabs, 1)
        self._load_cached_first()
        self._refresh_legacy_customers()
        self.refresh_all(silent=True)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "User-Agent": "CustomerDeskPro-Desktop/2.7",
        }

    def _api(self, method: str, path: str, body: dict | None = None, timeout: float = 25.0) -> dict:
        return self._http.request_json(
            method,
            path,
            body=body,
            token=self.token,
            timeout=timeout,
        )

    def _bootstrap_cache_key(self) -> str:
        return f"admin_bootstrap_{self.admin_id or 'ADMIN'}"

    def _apply_bootstrap_payload(self, payload: dict, *, save_cache: bool) -> None:
        self.customers = list(payload.get("customers", []) or [])
        self._render_customers()

        self.tasks = list(payload.get("tasks", []) or [])
        self.task_list.clear()
        for t in self.tasks:
            self.task_list.addItem(
                f"[{t.get('status', 'pending').upper()}]  {t.get('title', '')}  —  Due: {t.get('due_date', '—') or '—'}  |  ₹{t.get('total_payable') or t.get('amount') or 0}"
            )

        self.pay_total_lbl.setText(f"Total Collection: ₹{float(payload.get('total_amount', 0) or 0):.2f}")
        self.pay_list.clear()
        for p in payload.get("payments", []) or []:
            self.pay_list.addItem(
                f"₹{p.get('amount', 0)}  •  {p.get('note', 'Payment') or 'Payment'}  —  {p.get('paid_date', '') or str(p.get('created_at', ''))[:10]}"
            )
        if save_cache:
            self._cache.save_json(self._bootstrap_cache_key(), payload)
        self._had_cache = True
        if hasattr(self, "legacy_customers"):
            self._render_legacy_customers()

    def _load_cached_first(self) -> None:
        cached = self._cache.load_json(self._bootstrap_cache_key())
        if isinstance(cached, dict) and (cached.get("customers") is not None):
            self._apply_bootstrap_payload(cached, save_cache=False)
            self.sync_status_lbl.setText(f"Cached ({len(self.customers)}) • Syncing...")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 10px;")

    def refresh_all(self, _checked: bool = False, *, silent: bool = False) -> None:
        self._refresh_gen += 1
        gen = self._refresh_gen
        self.sync_status_lbl.setText("⏳ Syncing Cloud...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:12px;padding:0 10px;")

        def _fetch() -> dict:
            try:
                res = self._api("GET", "/api/admin/bootstrap")
                if isinstance(res, dict) and "customers" in res:
                    return res
            except Exception as exc:
                msg = str(exc).lower()
                if "404" not in msg and "not found" not in msg and "mock" not in msg:
                    raise
            cres = self._api("GET", "/api/admin/customers")
            tres = self._api("GET", "/api/admin/tasks")
            pres = self._api("GET", "/api/admin/payments")
            return {
                "ok": True,
                "customers": cres.get("customers", []),
                "categories": cres.get("categories", []),
                "tasks": tres.get("tasks", []),
                "payments": pres.get("payments", []),
                "total_amount": pres.get("total_amount", 0),
            }

        def _ok(res: dict) -> None:
            if gen != self._refresh_gen:
                return
            self._apply_bootstrap_payload(res, save_cache=True)
            self.sync_status_lbl.setText(f"⚡ Synced ({len(self.customers)} customers)")
            self.sync_status_lbl.setStyleSheet("color:#34d399;font-size:12px;padding:0 10px;")

        def _err(msg: str) -> None:
            if gen != self._refresh_gen:
                return
            self.sync_status_lbl.setText("⚠ Offline / Sync delayed")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 10px;")
            if not silent and not self._had_cache:
                QMessageBox.warning(self, "Sync Error", msg)

        run_bg(self, _fetch, _ok, _err)

    def choose_legacy_db(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Old Customer Desk Database",
            str(self.legacy_db_path.parent if self.legacy_db_path else Path.home()),
            "SQLite Databases (*.db);;All Files (*)",
        )
        if chosen:
            self.legacy_db_path = Path(chosen)
            self._refresh_legacy_customers()

    def _refresh_legacy_customers(self) -> None:
        if hasattr(self, "legacy_db_lbl"):
            self.legacy_db_lbl.setText(f"Local DB: {self.legacy_db_path or 'Not found'}")
        if self.legacy_db_path and self.legacy_db_path.is_file():
            try:
                self.legacy_customers = scan_legacy_customers(self.legacy_db_path)
            except Exception:
                self.legacy_customers = []
        else:
            self.legacy_customers = []
        self._render_legacy_customers()

    def _build_legacy_tile_html(self, c: dict, reg: dict, cloud_uids: dict) -> tuple[str, str | None, bool]:
        src_key = str(c.get("source_key", ""))
        old_uid = str(c.get("old_user_id", "")).upper()
        docs_n = len(c.get("documents", []))
        tasks_n = len(c.get("tasks", []))
        pays_n = len(c.get("payments", []))

        live = self._sync_states.get(src_key)
        migrated = reg.get(src_key)
        matched_cloud = (
            (live.get("uid") if live else None)
            or (migrated.get("cloud_user_id") if migrated else None)
            or (old_uid if old_uid in cloud_uids else None)
        )

        is_pending = False
        if live and live.get("state") in ("assigned", "syncing"):
            uid_s = live.get("uid", old_uid)
            d_done = int(live.get("docs_done", 0))
            d_tot = int(live.get("docs_total", docs_n))
            msg = live.get("text", f"Backing up {d_done}/{d_tot} files...")
            status_html = (
                f"<span style='color:#38bdf8;font-weight:bold'>ASSIGNED ✓ [{uid_s}]</span>"
                f" &nbsp; <span style='color:#fbbf24;font-weight:bold'>⏳ Files Backed Up: {d_done}/{d_tot}</span>"
            )
            sub_line = f"{msg}  •  Tasks: {tasks_n}  •  Payments: {pays_n}"
        elif live and live.get("state") == "error":
            is_pending = True
            status_html = f"<span style='color:#fb7185;font-weight:bold'>SYNC FAILED — {live.get('error', 'Retry')}</span>"
            sub_line = f"{c.get('phone', 'No phone') or 'No phone'}  •  Docs: {docs_n}  •  Click to retry"
        elif migrated:
            d_done = int(migrated.get("docs_uploaded", 0))
            d_tot = int(migrated.get("docs_total", docs_n))
            uid_s = str(migrated.get("cloud_user_id") or matched_cloud or old_uid)
            status_html = (
                f"<span style='color:#34d399;font-weight:bold'>ASSIGNED &amp; BACKED UP ✓ [{uid_s}]</span>"
                f" &nbsp; <span style='color:#a7f3d0;font-weight:bold'>📦 Files: {d_done}/{d_tot} Synced</span>"
            )
            sub_line = (
                f"{c.get('phone', 'No phone') or 'No phone'}  •  "
                f"Tasks: {migrated.get('tasks_synced', tasks_n)}  •  Payments: {migrated.get('pays_synced', pays_n)}  •  Cloud ✓"
            )
        elif matched_cloud:
            status_html = f"<span style='color:#34d399;font-weight:bold'>ASSIGNED ✓ [{matched_cloud}]</span>"
            sub_line = f"{c.get('phone', 'No phone') or 'No phone'}  •  Docs: {docs_n}  •  Tasks: {tasks_n}  •  Payments: {pays_n}"
        else:
            is_pending = True
            status_html = "<span style='color:#fbbf24;font-weight:bold'>PENDING ID &amp; CLOUD SYNC</span>"
            sub_line = f"{c.get('phone', 'No phone') or 'No phone'}  •  Docs: {docs_n}  •  Tasks: {tasks_n}  •  Payments: {pays_n}"

        html = (
            f"<div style='line-height:1.48'>"
            f"<b style='color:#f8fafc;font-size:13px'>{c.get('full_name', '')}</b>"
            f" &nbsp; <span style='color:#7dd3fc;font-size:11px'>[Old: {old_uid}]</span>"
            f" &nbsp;&nbsp; {status_html}<br>"
            f"<span style='color:#cbd5e1;font-size:11px'>{sub_line}</span>"
            f"</div>"
        )
        return html, matched_cloud, is_pending

    def _update_legacy_banner_and_tab(self, pending_cnt: int) -> None:
        if hasattr(self, "tabs"):
            running_n = sum(1 for s in self._sync_states.values() if s.get("state") in ("assigned", "syncing"))
            if running_n:
                self.tabs.setTabText(self.legacy_tab_idx, f"Old Local Customers ({running_n} Syncing)")
            elif pending_cnt:
                self.tabs.setTabText(self.legacy_tab_idx, f"Old Local Customers ({pending_cnt} Pending)")
            else:
                self.tabs.setTabText(self.legacy_tab_idx, "Old Local Customers ✓")
        if hasattr(self, "legacy_live_banner"):
            running_n = sum(1 for s in self._sync_states.values() if s.get("state") in ("assigned", "syncing"))
            if running_n:
                self.legacy_live_banner.setText(
                    f"⚡ {running_n} customer backup(s) uploading in background — you can freely assign ID/Password to the next customer now!"
                )
            else:
                self.legacy_live_banner.setText(
                    "Select an old customer and click 'Assign ID / Password' — popup closes immediately while files back up in background."
                )

    def _render_legacy_customers(self) -> None:
        if not hasattr(self, "legacy_list"):
            return
        reg = load_migrated_registry()
        cloud_uids = {str(c.get("user_id", "")).upper(): c for c in self.customers}
        q = self.legacy_search.text().strip().lower() if hasattr(self, "legacy_search") else ""

        pending_cnt = 0
        self.filtered_legacy: list[dict] = []
        self._legacy_tile_labels.clear()
        self.legacy_list.clear()

        for c in self.legacy_customers:
            src_key = str(c.get("source_key", ""))
            old_uid = str(c.get("old_user_id", "")).upper()
            html, matched_cloud, is_pending = self._build_legacy_tile_html(c, reg, cloud_uids)
            if is_pending:
                pending_cnt += 1
            if q and (
                q not in str(c.get("full_name", "")).lower()
                and q not in old_uid.lower()
                and q not in str(c.get("phone", "")).lower()
            ):
                continue

            item_data = dict(c)
            item_data["_synced_cloud_uid"] = matched_cloud
            self.filtered_legacy.append(item_data)

            it = QListWidgetItem(self.legacy_list)
            card = QLabel(html)
            card.setStyleSheet("background:#111c33; border:1px solid #24365a; border-radius:10px; padding:10px 14px;")
            card.setMinimumHeight(64)
            sh = card.sizeHint()
            sh.setHeight(max(68, sh.height() + 12))
            it.setSizeHint(sh)
            self.legacy_list.addItem(it)
            self.legacy_list.setItemWidget(it, card)
            self._legacy_tile_labels[src_key] = card

        self._update_legacy_banner_and_tab(pending_cnt)

    def _refresh_single_legacy_tile(self, src_key: str) -> None:
        lbl = self._legacy_tile_labels.get(src_key)
        c = next((x for x in self.legacy_customers if str(x.get("source_key", "")) == src_key), None)
        reg = load_migrated_registry()
        cloud_uids = {str(x.get("user_id", "")).upper(): x for x in self.customers}
        if lbl is not None and c is not None:
            html, _, _ = self._build_legacy_tile_html(c, reg, cloud_uids)
            lbl.setText(html)
        pending_cnt = 0
        for item in self.legacy_customers:
            _, _, pnd = self._build_legacy_tile_html(item, reg, cloud_uids)
            if pnd:
                pending_cnt += 1
        self._update_legacy_banner_and_tab(pending_cnt)

    def _refresh_cloud_customers_quiet(self) -> None:
        def _ok(cres: dict) -> None:
            self.customers = list(cres.get("customers", []) or [])
            self._render_customers()
            self._render_legacy_customers()

        run_bg(self, lambda: self._api("GET", "/api/admin/customers"), _ok)

    def backup_cloud_db_now(self) -> None:
        self.sync_status_lbl.setText("⏳ Backing up DB...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:12px;padding:0 10px;")

        def _ok(_res: dict) -> None:
            self.sync_status_lbl.setText(f"⚡ Synced ({len(self.customers)} customers)")
            self.sync_status_lbl.setStyleSheet("color:#34d399;font-size:12px;padding:0 10px;")
            QMessageBox.information(self, "Backup Complete", "Encrypted database snapshot backed up to Dual Telegram!")

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Backup error")
            QMessageBox.warning(self, "Backup Error", msg)

        run_bg(self, lambda: self._api("POST", "/api/admin/backup-db", {}, timeout=60.0), _ok, _err)

    def assign_and_sync_legacy_customer(self) -> None:
        items = getattr(self, "filtered_legacy", [])
        idx = self.legacy_list.currentRow()
        if idx < 0 or idx >= len(items):
            QMessageBox.information(self, "Select Old Customer", "Please select an old customer from the list first.")
            return
        lc = items[idx]
        src_key = str(lc.get("source_key", ""))
        cur_state = self._sync_states.get(src_key, {})
        if cur_state.get("state") in ("assigned", "syncing"):
            QMessageBox.information(
                self,
                "Backup Running",
                f"'{lc.get('full_name', '')}' is already assigned [{cur_state.get('uid', '')}] and backing up in background.\nYou can assign another customer right now!",
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Assign Cloud ID & Password — {lc.get('full_name', '')}")
        dlg.setMinimumWidth(480)
        dlg.setStyleSheet(STUDIO_QSS)
        lay = QVBoxLayout(dlg)
        form = QFormLayout()

        ed_uid = QLineEdit(str(lc.get("_synced_cloud_uid") or lc.get("old_user_id", "")))
        ed_name = QLineEdit(str(lc.get("full_name", "")))
        ed_phone = QLineEdit(str(lc.get("phone", "")))
        ed_email = QLineEdit(str(lc.get("email", "")))
        ed_addr = QLineEdit(str(lc.get("address", "")))
        ed_pw = QLineEdit()
        ed_pw.setEchoMode(QLineEdit.Password)
        ed_pw.setPlaceholderText("Assign Cloud Password (min 6 chars)")
        ed_pw2 = QLineEdit()
        ed_pw2.setEchoMode(QLineEdit.Password)
        ed_pw2.setPlaceholderText("Confirm Password")

        chk_docs = QCheckBox(f"Sync Documents & Versions ({len(lc.get('documents', []))} files -> Encrypted + Dual Telegram)")
        chk_docs.setChecked(True)
        chk_photo = QCheckBox("Sync ID Card Photo")
        chk_photo.setChecked(True)
        chk_ledger = QCheckBox(f"Sync Tasks ({len(lc.get('tasks', []))}) & Payments ({len(lc.get('payments', []))})")
        chk_ledger.setChecked(True)
        chk_backup = QCheckBox("Run Cloud Database Backup after sync")
        chk_backup.setChecked(True)

        form.addRow("Cloud User ID:", ed_uid)
        form.addRow("Full Name:", ed_name)
        form.addRow("Phone:", ed_phone)
        form.addRow("Email:", ed_email)
        form.addRow("Address:", ed_addr)
        form.addRow("Assign Password:", ed_pw)
        form.addRow("Confirm Password:", ed_pw2)
        lay.addLayout(form)
        lay.addWidget(chk_docs)
        lay.addWidget(chk_photo)
        lay.addWidget(chk_ledger)
        lay.addWidget(chk_backup)

        btn_go = QPushButton("Assign ID/Password && Start Background Backup")
        lay.addWidget(btn_go)

        def _start() -> None:
            uid = ed_uid.text().strip().upper()
            pw = ed_pw.text()
            pw2 = ed_pw2.text()
            existing_match = next((c for c in self.customers if str(c.get("user_id", "")).upper() == uid), None)

            if not uid:
                QMessageBox.warning(dlg, "Missing User ID", "Please enter a Cloud User ID.")
                return
            if not existing_match and len(pw) < 6:
                QMessageBox.warning(dlg, "Password Required", "Password must be at least 6 characters long.")
                return
            if pw and pw != pw2:
                QMessageBox.warning(dlg, "Mismatch", "Password and Confirm Password do not match.")
                return
            if existing_match and pw and not self.is_owner:
                QMessageBox.warning(
                    dlg,
                    "Existing Cloud ID",
                    f"'{uid}' already exists on Cloud. Pick a unique new User ID (or sign in as ADMIN-2 to reset its password).",
                )
                return

            docs_total = (
                len([d for d in lc.get("documents", []) if Path(str(d.get("file_path") or "")).is_file()])
                if chk_docs.isChecked()
                else 0
            )
            self._sync_states[src_key] = {
                "state": "assigned",
                "uid": uid,
                "docs_done": 0,
                "docs_total": docs_total,
                "text": f"Assigned [{uid}] • Backing up files (0/{docs_total})...",
            }
            dlg.accept()
            self._refresh_single_legacy_tile(src_key)

            worker = _LegacySyncWorker(
                src_key,
                {
                    "base_url": self.base_url,
                    "token": self.token,
                    "legacy_cust": lc,
                    "assigned_user_id": uid,
                    "assigned_password": pw,
                    "full_name": ed_name.text().strip(),
                    "phone": ed_phone.text().strip(),
                    "email": ed_email.text().strip(),
                    "address": ed_addr.text().strip(),
                    "existing_cloud_customers": list(self.customers),
                    "is_owner": self.is_owner,
                    "sync_photo": chk_photo.isChecked(),
                    "sync_docs": chk_docs.isChecked(),
                    "sync_ledger": chk_ledger.isChecked(),
                    "trigger_backup": chk_backup.isChecked(),
                },
            )
            self._sync_workers[src_key] = worker

            def _on_progress(skey: str, info: dict) -> None:
                st = self._sync_states.get(skey, {})
                st.update({
                    "state": "syncing",
                    "uid": uid,
                    "docs_done": info.get("docs_done", 0),
                    "docs_total": info.get("docs_total", docs_total),
                    "text": info.get("message", "Backing up..."),
                })
                self._sync_states[skey] = st
                self._refresh_single_legacy_tile(skey)

            def _on_done(skey: str, res: dict) -> None:
                self._sync_states[skey] = {
                    "state": "done",
                    "uid": str(res.get("cloud_user_id") or uid),
                    "docs_done": int(res.get("docs_uploaded", 0)),
                    "docs_total": int(res.get("docs_total", docs_total)),
                    "text": f"Assigned & Backed up {res.get('docs_uploaded', 0)}/{res.get('docs_total', docs_total)} files ✓",
                }
                self._sync_workers.pop(skey, None)
                self._refresh_cloud_customers_quiet()
                self._refresh_single_legacy_tile(skey)

            def _on_fail(skey: str, msg: str) -> None:
                self._sync_states[skey] = {
                    "state": "error",
                    "uid": uid,
                    "error": msg,
                }
                self._sync_workers.pop(skey, None)
                self._refresh_single_legacy_tile(skey)

            worker.progress_info.connect(_on_progress)
            worker.finished_key.connect(_on_done)
            worker.failed_key.connect(_on_fail)
            worker.start()

        btn_go.clicked.connect(_start)
        dlg.exec()

    def closeEvent(self, event) -> None:
        running = [w for w in self._sync_workers.values() if w.isRunning()]
        if running:
            ans = QMessageBox.question(
                self,
                "Backup Running",
                f"{len(running)} customer file backup(s) are still uploading to Cloud.\n"
                "Close anyway? (Better to wait a few seconds until the tile shows Backed Up ✓)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                event.ignore()
                return
            for w in running:
                w.wait(2000)
        super().closeEvent(event)

    def _render_customers(self) -> None:
        from PySide6.QtWidgets import QListWidgetItem
        q = self.cust_search.text().strip().lower() if hasattr(self, "cust_search") else ""
        self.filtered_customers = [
            c for c in self.customers
            if not q
            or q in str(c.get("full_name", "")).lower()
            or q in str(c.get("user_id", "")).lower()
            or q in str(c.get("phone", "")).lower()
        ]
        self.cust_list.clear()
        for c in self.filtered_customers:
            it = QListWidgetItem(self.cust_list)
            card = QLabel(
                f"<div style='line-height:1.45'>"
                f"<b style='color:#f8fafc;font-size:13px'>{c.get('full_name', '')}</b>"
                f" &nbsp; <span style='color:#7dd3fc;font-size:11px'>[{c.get('user_id', '')}]</span><br>"
                f"<span style='color:#94a3b8;font-size:11px'>{c.get('phone', 'No phone') or 'No phone'}  •  {c.get('doc_count', 0)} docs</span>"
                f"</div>"
            )
            card.setStyleSheet("background:#111c33; border:1px solid #24365a; border-radius:10px; padding:10px 14px;")
            card.setMinimumHeight(62)
            sh = card.sizeHint()
            sh.setHeight(max(66, sh.height() + 12))
            it.setSizeHint(sh)
            self.cust_list.addItem(it)
            self.cust_list.setItemWidget(it, card)

    def _selected_customer(self) -> dict | None:
        items = getattr(self, "filtered_customers", self.customers)
        idx = self.cust_list.currentRow()
        if idx < 0 or idx >= len(items):
            QMessageBox.information(self, "Select Customer", "Please select a customer first.")
            return None
        return items[idx]

    def unlock_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Unlock {cust.get('full_name', '')} ({cust.get('user_id', '')})")
        form = QFormLayout(dlg)
        ed_pw = QLineEdit()
        ed_pw.setEchoMode(QLineEdit.Password)
        form.addRow("Customer Password:", ed_pw)
        btn = QPushButton("Verify & Open Vault")
        form.addRow("", btn)

        def _go() -> None:
            btn.setEnabled(False)
            btn.setText("Verifying...")
            payload = {"user_id": cust["user_id"], "password": ed_pw.text()}

            def _ok(res: dict) -> None:
                dlg.accept()
                CustomerPortalWindow(self.base_url, res["token"], res["customer"], self).exec()

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Verify & Open Vault")
                QMessageBox.warning(dlg, "Unlock Failed", msg)

            run_bg(self, lambda: self._api("POST", "/api/auth/login", payload), _ok, _err)

        btn.clicked.connect(_go)
        dlg.exec()

    def open_vault_direct(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        self.sync_status_lbl.setText(f"⏳ Opening {cust.get('user_id', '')}...")

        def _ok(res: dict) -> None:
            self.sync_status_lbl.setText(f"⚡ Synced ({len(self.customers)} customers)")
            CustomerPortalWindow(self.base_url, res["token"], res["customer"], self).exec()

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Error")
            QMessageBox.warning(self, "Error", msg)

        run_bg(self, lambda: self._api("POST", "/api/admin/impersonate", {"customer_id": cust["id"]}), _ok, _err)

    def open_manage_admins(self) -> None:
        from PySide6.QtWidgets import QCheckBox, QComboBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Master Admin — Manage ADMIN-1 / ADMIN-2")
        dlg.setMinimumWidth(440)
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        cb_target = QComboBox()
        cb_target.addItems(["ADMIN-1", "ADMIN-2"])

        chk_u = QCheckBox("Change Username")
        ed_uid = QLineEdit()
        ed_uid.setPlaceholderText("New Admin Username")
        ed_uid.setEnabled(False)
        chk_u.toggled.connect(ed_uid.setEnabled)

        chk_p1 = QCheckBox("Change Password 1")
        ed_p1 = QLineEdit()
        ed_p1.setEchoMode(QLineEdit.Password)
        ed_p1.setPlaceholderText("New Password 1")
        ed_p1.setEnabled(False)
        chk_p1.toggled.connect(ed_p1.setEnabled)

        chk_p2 = QCheckBox("Change Password 2 (Master Key)")
        ed_p2 = QLineEdit()
        ed_p2.setEchoMode(QLineEdit.Password)
        ed_p2.setPlaceholderText("New Password 2")
        ed_p2.setEnabled(False)
        chk_p2.toggled.connect(ed_p2.setEnabled)

        def _sync_target(t: str) -> None:
            is_a2 = t == "ADMIN-2"
            chk_p2.setVisible(is_a2)
            ed_p2.setVisible(is_a2)
            if not is_a2:
                chk_p2.setChecked(False)

        cb_target.currentTextChanged.connect(_sync_target)
        _sync_target(cb_target.currentText())

        form.addRow("Target Admin:", cb_target)
        form.addRow(chk_u, ed_uid)
        form.addRow(chk_p1, ed_p1)
        form.addRow(chk_p2, ed_p2)
        btn = QPushButton("Save Selected Changes")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "target_admin_id": cb_target.currentText(),
                "new_admin_id": ed_uid.text().strip() if chk_u.isChecked() and ed_uid.text().strip() else None,
                "new_password": ed_p1.text() if chk_p1.isChecked() and ed_p1.text() else None,
                "new_password2": ed_p2.text() if chk_p2.isChecked() and ed_p2.text() else None,
            }
            if not any((payload["new_admin_id"], payload["new_password"], payload["new_password2"])):
                QMessageBox.information(dlg, "Nothing Selected", "Check at least one field to update.")
                return
            btn.setEnabled(False)
            btn.setText("Saving...")

            def _ok(_res: dict) -> None:
                QMessageBox.information(dlg, "Updated", f"{cb_target.currentText()} updated successfully!")
                dlg.accept()

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Save Selected Changes")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api("POST", "/api/admin/manage-admins", payload), _ok, _err)

        btn.clicked.connect(_save)
        dlg.exec()

    def delete_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        if QMessageBox.question(self, "Move to Trash", f"Move '{cust.get('full_name', '')}' to Trash? Recoverable for 30 days.") != QMessageBox.Yes:
            return
        self.sync_status_lbl.setText("⏳ Moving to Trash...")

        def _ok(_res: dict) -> None:
            self.refresh_all(silent=True)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Error")
            QMessageBox.warning(self, "Error", msg)

        run_bg(self, lambda: self._api("POST", f"/api/admin/customers/{cust['id']}/delete", {}), _ok, _err)

    def open_trash_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Trash — Recover Deleted Customers (30 Days)")
        dlg.resize(620, 420)
        dlg.setStyleSheet(STUDIO_QSS)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        lst.addItem("Loading trash items...")
        lay.addWidget(lst, 1)
        btn = QPushButton("Restore Selected Customer")
        btn.setEnabled(False)
        lay.addWidget(btn)
        deleted_ref: list[dict] = []

        def _loaded(res: dict) -> None:
            deleted_ref[:] = list(res.get("customers", []) or [])
            lst.clear()
            for c in deleted_ref:
                lst.addItem(f"{c.get('full_name', '')}  [{c.get('user_id', '')}]  —  Deleted: {c.get('deleted_at', '')}")
            btn.setEnabled(bool(deleted_ref))

        def _load_err(msg: str) -> None:
            lst.clear()
            lst.addItem(f"Failed to load trash: {msg}")

        run_bg(self, lambda: self._api("GET", "/api/admin/customers/trash"), _loaded, _load_err)

        def _restore() -> None:
            idx = lst.currentRow()
            if idx < 0 or idx >= len(deleted_ref):
                return
            cid = deleted_ref[idx]["id"]
            btn.setEnabled(False)
            btn.setText("Restoring...")

            def _ok(_res: dict) -> None:
                QMessageBox.information(dlg, "Restored", "Customer restored successfully!")
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Restore Selected Customer")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api("POST", f"/api/admin/customers/{cid}/restore", {}), _ok, _err)

        btn.clicked.connect(_restore)
        dlg.exec()

    def new_customer(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Create New Customer")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        u, n, ph, em, addr, pw = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        pw.setEchoMode(QLineEdit.Password)
        form.addRow("User ID:", u)
        form.addRow("Full Name:", n)
        form.addRow("Phone:", ph)
        form.addRow("Email:", em)
        form.addRow("Address:", addr)
        form.addRow("Password:", pw)
        btn = QPushButton("Create")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "user_id": u.text().strip(),
                "full_name": n.text().strip(),
                "phone": ph.text().strip(),
                "email": em.text().strip(),
                "address": addr.text().strip(),
                "password": pw.text(),
            }
            btn.setEnabled(False)
            btn.setText("Creating...")

            def _ok(_res: dict) -> None:
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Create")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api("POST", "/api/admin/customers", payload), _ok, _err)

        btn.clicked.connect(_save)
        dlg.exec()

    def edit_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Edit {cust.get('user_id', '')}")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        u = QLineEdit(str(cust.get("user_id", "")))
        n = QLineEdit(str(cust.get("full_name", "")))
        ph = QLineEdit(str(cust.get("phone", "")))
        em = QLineEdit(str(cust.get("email", "")))
        addr = QLineEdit(str(cust.get("address", "")))
        pw = QLineEdit()
        pw.setEchoMode(QLineEdit.Password)
        pw.setPlaceholderText("Leave blank to keep current")
        form.addRow("User ID:", u)
        form.addRow("Full Name:", n)
        form.addRow("Phone:", ph)
        form.addRow("Email:", em)
        form.addRow("Address:", addr)
        form.addRow("New Password:", pw)
        btn = QPushButton("Save Changes")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "user_id": u.text().strip(),
                "full_name": n.text().strip(),
                "phone": ph.text().strip(),
                "email": em.text().strip(),
                "address": addr.text().strip(),
                "new_password": pw.text(),
            }
            btn.setEnabled(False)
            btn.setText("Saving...")

            def _ok(_res: dict) -> None:
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Save Changes")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api("PUT", f"/api/admin/customers/{cust['id']}", payload), _ok, _err)

        btn.clicked.connect(_save)
        dlg.exec()

    def add_task(self) -> None:
        from PySide6.QtWidgets import QComboBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Add Task (Linked to Customer)")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        cb_cust = QComboBox()
        for c in self.customers:
            cb_cust.addItem(f"{c.get('full_name', '')} [{c.get('user_id', '')}]", c.get("id"))
        t = QLineEdit()
        d = QLineEdit()
        d.setPlaceholderText("YYYY-MM-DD")
        amt = QDoubleSpinBox(); amt.setMaximum(999999)
        disc = QDoubleSpinBox(); disc.setMaximum(999999)
        gst = QDoubleSpinBox(); gst.setMaximum(100)
        form.addRow("Customer:", cb_cust)
        form.addRow("Title:", t)
        form.addRow("Due Date:", d)
        form.addRow("Base Charge ₹:", amt)
        form.addRow("Discount ₹:", disc)
        form.addRow("GST %:", gst)
        btn = QPushButton("Save Task")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "customer_id": cb_cust.currentData(),
                "title": t.text().strip(),
                "due_date": d.text().strip(),
                "amount": amt.value(),
                "discount": disc.value(),
                "gst_pct": gst.value(),
            }
            btn.setEnabled(False)
            btn.setText("Saving...")

            def _ok(_res: dict) -> None:
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Save Task")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api("POST", "/api/admin/tasks", payload), _ok, _err)

        btn.clicked.connect(_save)
        dlg.exec()

    def complete_selected_task(self) -> None:
        idx = self.task_list.currentRow()
        if idx < 0 or idx >= len(self.tasks):
            return
        tid = self.tasks[idx]["id"]
        self.sync_status_lbl.setText("⏳ Completing task...")

        def _ok(_res: dict) -> None:
            self.refresh_all(silent=True)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Error")
            QMessageBox.warning(self, "Error", msg)

        run_bg(self, lambda: self._api("POST", f"/api/admin/tasks/{tid}/complete", {}), _ok, _err)

    def add_payment(self) -> None:
        from PySide6.QtWidgets import QComboBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Record Payment (Linked to Customer)")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        cb_cust = QComboBox()
        for c in self.customers:
            cb_cust.addItem(f"{c.get('full_name', '')} [{c.get('user_id', '')}]", c.get("id"))
        cb_task = QComboBox()

        def _sync_tasks() -> None:
            cb_task.clear()
            cb_task.addItem("General / Account Payment", None)
            cid = cb_cust.currentData()
            for t in self.tasks:
                if t.get("customer_id") == cid:
                    cb_task.addItem(
                        f"{t.get('title', '')}  (₹{t.get('total_payable') or t.get('amount') or 0} | {t.get('status', 'pending')})",
                        t.get("title", ""),
                    )

        cb_cust.currentIndexChanged.connect(_sync_tasks)
        _sync_tasks()
        amt = QDoubleSpinBox(); amt.setMaximum(999999)
        d = QLineEdit(); d.setPlaceholderText("YYYY-MM-DD")
        note = QLineEdit()
        form.addRow("Customer:", cb_cust)
        form.addRow("For Task:", cb_task)
        form.addRow("Amount ₹:", amt)
        form.addRow("Paid Date:", d)
        form.addRow("Note:", note)
        btn = QPushButton("Save Payment")
        form.addRow("", btn)

        def _save() -> None:
            t_label = cb_task.currentData()
            final_note = f"[{t_label}] {note.text().strip()}".strip() if t_label else note.text().strip()
            payload = {
                "customer_id": cb_cust.currentData(),
                "amount": amt.value(),
                "paid_date": d.text().strip(),
                "note": final_note,
            }
            btn.setEnabled(False)
            btn.setText("Saving...")

            def _ok(_res: dict) -> None:
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Save Payment")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api("POST", "/api/admin/payments", payload), _ok, _err)

        btn.clicked.connect(_save)
        dlg.exec()
