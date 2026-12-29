"""Native PySide6 Admin Console Window (ADMIN-1 Support & ADMIN-2 Master Owner, v3.0).

Features:
- Full resizable desktop window with Dark/Light theme, Security Health Warnings, and Sign Out
- ADMIN-1: +New Customer, Password-Gated Unlock Vault, Tasks/Calendar, Payments, Trash 30-Day Recovery
- ADMIN-2: All of ADMIN-1 PLUS Assign/Change Customer Username & Password, Direct Open Vault,
           Manage Admins (Username, PW1, PW2, Recovery Code), Global Categories & Unlimited Sub-Categories!
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

try:
    from local_legacy_migrator import (
        find_default_legacy_db,
        load_migrated_registry,
        scan_legacy_customers,
        sync_legacy_customer_to_cloud,
    )
    from local_sync_queue import create_scoped_sync_queue
    from net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg
    from ui_cloud_settings import CloudAndUpdaterDialog
    from ui_customer_window import CustomerPortalWindow
    from ui_icons import svg_icon
    from ui_theme import (
        CircularProgressBadge,
        FROST_THEMES,
        FlowLayout,
        GlowCard,
        apply_app_theme,
        load_saved_theme_id,
        paint_aurora_backdrop,
        show_frosted_toast,
        theme_tokens,
        try_apply_win_acrylic,
    )
except ImportError:
    from app.local_legacy_migrator import (  # type: ignore[no-redef]
        find_default_legacy_db,
        load_migrated_registry,
        scan_legacy_customers,
        sync_legacy_customer_to_cloud,
    )
    from app.local_sync_queue import create_scoped_sync_queue  # type: ignore[no-redef]
    from app.net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg  # type: ignore[no-redef]
    from app.ui_cloud_settings import CloudAndUpdaterDialog  # type: ignore[no-redef]
    from app.ui_customer_window import CustomerPortalWindow  # type: ignore[no-redef]
    from app.ui_icons import svg_icon  # type: ignore[no-redef]
    from app.ui_theme import (  # type: ignore[no-redef]
        CircularProgressBadge,
        FROST_THEMES,
        FlowLayout,
        GlowCard,
        apply_app_theme,
        load_saved_theme_id,
        paint_aurora_backdrop,
        show_frosted_toast,
        theme_tokens,
        try_apply_win_acrylic,
    )

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)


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
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.sign_out_requested = False
        self.admin_info = dict(admin_info or {})
        self.admin_id = str(self.admin_info.get("admin_id", "")).upper()
        self.is_owner = bool(
            self.admin_info.get("is_owner")
            or self.admin_info.get("role") == "backup_admin"
            or self.admin_id == "ADMIN-2"
        )
        self.customers: list[dict] = []
        self.categories: list[str] = ["ID Proof", "Education", "Finance", "General"]
        self.sub_categories: dict[str, list[str]] = {}
        self.tasks: list[dict] = []
        self._http = KeepAliveHttpClient(self.base_url)
        self._cache = DesktopDiskCache()
        self._sync_queue = create_scoped_sync_queue(self._cache, self.base_url, f"admin:{self.admin_id or 'ADMIN'}")
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(15_000)
        self._sync_timer.timeout.connect(self._auto_flush_offline_queue)
        self._sync_timer.start()
        self._refresh_gen = 0
        self._had_cache = False
        self._theme_mode = apply_app_theme(load_saved_theme_id())
        try_apply_win_acrylic(self)
        self.legacy_db_path: Path | None = find_default_legacy_db()
        self.legacy_customers: list[dict] = []
        self._sync_workers: dict[str, _LegacySyncWorker] = {}
        self._sync_states: dict[str, dict] = {}
        self._legacy_tile_labels: dict[str, QLabel] = {}

        role_lbl = "Full Owner Access" if self.is_owner else "Support Mode"
        self.setWindowTitle(f"Customer Desk Pro — {self.admin_id} ({role_lbl})")
        self.setMinimumSize(560, 440)
        self.resize(1220, 760)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        hdr_frame = GlowCard(self)
        hdr_col = QVBoxLayout(hdr_frame)
        hdr_col.setContentsMargins(14, 9, 14, 9)
        hdr_col.setSpacing(6)

        hdr_top = QHBoxLayout()
        hdr_top.setContentsMargins(0, 0, 0, 0)
        hdr_top.setSpacing(8)
        self.hdr_title = QLabel("")
        self.hdr_title.setStyleSheet("border:none;background:transparent;")
        hdr_top.addWidget(self.hdr_title)

        self.sync_status_lbl = QLabel("Ready")
        self.sync_status_lbl.setStyleSheet(f"color:{theme_tokens(self._theme_mode)['accent']};font-size:12px;padding:0 10px;border:none;background:transparent;")
        hdr_top.addWidget(self.sync_status_lbl, 1)
        hdr_col.addLayout(hdr_top)

        hdr = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        self.btn_theme = QPushButton(FROST_THEMES[self._theme_mode]["label"])
        self.btn_theme.setIcon(svg_icon("palette", theme_tokens(self._theme_mode)["accent"], 16))
        self.btn_theme.clicked.connect(self._toggle_theme)
        btn_upd = QPushButton("Updates")
        btn_upd.setIcon(svg_icon("download", theme_tokens(self._theme_mode)["accent"], 16))
        btn_upd.clicked.connect(lambda: CloudAndUpdaterDialog(self, default_portal_url=self.base_url).exec())
        btn_ref = QPushButton("Sync")
        btn_ref.setIcon(svg_icon("refresh", "#FFFFFF", 16))
        btn_ref.setProperty("accent", "cyan")
        btn_ref.clicked.connect(lambda _c=False: self.refresh_all(silent=False))
        btn_out = QPushButton("Sign Out")
        btn_out.setIcon(svg_icon("logout", theme_tokens(self._theme_mode)["danger_fg"], 16))
        btn_out.setProperty("accent", "danger")
        btn_out.clicked.connect(self._handle_sign_out)

        for b in (self.btn_theme, btn_upd, btn_ref, btn_out):
            hdr.addWidget(b)
        hdr_col.addLayout(hdr)
        root.addWidget(hdr_frame)

        self.warn_banner = QLabel("")
        self.warn_banner.setWordWrap(True)
        self.warn_banner.setVisible(False)
        root.addWidget(self.warn_banner)

        tabs = QTabWidget()

        # ── Tab 1: Customers ────────────────────────────────────────────────
        cust_tab = QWidget()
        cl = QVBoxLayout(cust_tab)
        self.cust_search = QLineEdit()
        self.cust_search.setPlaceholderText("🔍 Search customers by name, User ID, or mobile...")
        self.cust_search.textChanged.connect(self._render_customers)
        cl.addWidget(self.cust_search)
        self.cust_list = QListWidget()
        self.cust_list.itemDoubleClicked.connect(
            lambda _it: self.open_vault_direct() if self.is_owner else self.unlock_customer()
        )
        cl.addWidget(self.cust_list, 1)
        c_btns = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        b_adm_up = QPushButton("+ Upload Docs (Multi)"); b_adm_up.setProperty("accent", "primary"); b_adm_up.clicked.connect(self.upload_docs_for_customer)
        if self.is_owner:
            b_new = QPushButton("+ New Customer"); b_new.setProperty("accent", "emerald"); b_new.clicked.connect(self.new_customer)
            b_edit = QPushButton("Edit / Assign Username && PW"); b_edit.setProperty("accent", "primary"); b_edit.clicked.connect(self.edit_customer)
            b_open = QPushButton("Open Vault (Direct)"); b_open.setProperty("accent", "cyan"); b_open.clicked.connect(self.open_vault_direct)
            b_del = QPushButton("Trash"); b_del.setProperty("accent", "danger"); b_del.clicked.connect(self.delete_customer)
            b_trash = QPushButton("Trash / Recover"); b_trash.clicked.connect(self.open_trash_dialog)
            b_adm = QPushButton("Manage Admins"); b_adm.clicked.connect(self.open_manage_admins)
            for b in (b_new, b_edit, b_open, b_adm_up, b_del, b_trash, b_adm):
                c_btns.addWidget(b)
        else:
            b_new1 = QPushButton("+ New Customer"); b_new1.setProperty("accent", "emerald"); b_new1.clicked.connect(self.new_customer)
            b_unlock = QPushButton("Unlock Vault (Password)"); b_unlock.setProperty("accent", "cyan"); b_unlock.clicked.connect(self.unlock_customer)
            b_del = QPushButton("Trash"); b_del.setProperty("accent", "danger"); b_del.clicked.connect(self.delete_customer)
            b_trash = QPushButton("Trash / Recover"); b_trash.clicked.connect(self.open_trash_dialog)
            for b in (b_new1, b_unlock, b_adm_up, b_del, b_trash):
                c_btns.addWidget(b)
        cl.addLayout(c_btns)
        tabs.addTab(cust_tab, "Customers")

        # ── Tab 2: Tasks & Calendar ─────────────────────────────────────────
        task_tab = QWidget()
        tl = QVBoxLayout(task_tab)
        self.task_list = QListWidget()
        tl.addWidget(self.task_list, 1)
        t_btns = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        b_add_t = QPushButton("+ Add Task (Calendar / GST / Discount)")
        b_add_t.setProperty("accent", "cyan")
        b_add_t.clicked.connect(self.add_task)
        b_done_t = QPushButton("Mark Selected Completed")
        b_done_t.setProperty("accent", "emerald")
        b_done_t.clicked.connect(self.complete_selected_task)
        t_btns.addWidget(b_add_t)
        t_btns.addWidget(b_done_t)
        tl.addLayout(t_btns)
        tabs.addTab(task_tab, "Tasks && Calendar")

        # ── Tab 3: Payments & History ───────────────────────────────────────
        pay_tab = QWidget()
        pl = QVBoxLayout(pay_tab)
        self.pay_total_lbl = QLabel("Total Collection: ₹0.00")
        self.pay_total_lbl.setStyleSheet("font-size:15px;font-weight:bold;color:#10B981;")
        pl.addWidget(self.pay_total_lbl)
        self.pay_list = QListWidget()
        pl.addWidget(self.pay_list, 1)
        b_add_p = QPushButton("+ Record Payment")
        b_add_p.setProperty("accent", "emerald")
        b_add_p.clicked.connect(self.add_payment)
        pl.addWidget(b_add_p)
        tabs.addTab(pay_tab, "Payments && History")

        # ── Tab 4: Categories & Sub-Categories (ADMIN-2 ONLY) ───────────────
        if self.is_owner:
            cat_tab = QWidget()
            cat_lay = QVBoxLayout(cat_tab)
            self._cat_hdr_lbl = QLabel("")
            self._cat_hdr_lbl.setWordWrap(True)
            cat_lay.addWidget(self._cat_hdr_lbl)

            g_row = QHBoxLayout()
            self.ed_adm_cat = QLineEdit()
            self.ed_adm_cat.setPlaceholderText("New global category (e.g. PAN Card)")
            b_add_gcat = QPushButton("+ Add Global Category")
            b_add_gcat.setProperty("accent", "primary")
            b_add_gcat.clicked.connect(self._admin_add_category)
            g_row.addWidget(self.ed_adm_cat, 1)
            g_row.addWidget(b_add_gcat)
            cat_lay.addLayout(g_row)

            sub_row = QHBoxLayout()
            self.cb_sub_parent = QComboBox()
            self.cb_sub_parent.currentTextChanged.connect(lambda _t: self._render_sub_cats())
            self.ed_sub_name = QLineEdit()
            self.ed_sub_name.setPlaceholderText("Add sub-category inside selected category (comma-separated allowed)")
            b_add_sub = QPushButton("+ Add Sub-Category")
            b_add_sub.setProperty("accent", "emerald")
            b_add_sub.clicked.connect(self._admin_add_sub_category)
            sub_row.addWidget(QLabel("Parent Category:"))
            sub_row.addWidget(self.cb_sub_parent, 1)
            sub_row.addWidget(self.ed_sub_name, 2)
            sub_row.addWidget(b_add_sub)
            cat_lay.addLayout(sub_row)

            self.sub_list = QListWidget()
            cat_lay.addWidget(self.sub_list, 1)

            b_del_sub = QPushButton("Delete Selected Sub-Category")
            b_del_sub.setProperty("accent", "danger")
            b_del_sub.clicked.connect(self._admin_delete_sub_category)
            cat_lay.addWidget(b_del_sub)

            tabs.addTab(cat_tab, "Sub-Categories")

        # ── Tab 5: Old Local Customers (Assign ID/PW & Sync to Cloud) ───────
        old_tab = QWidget()
        ol = QVBoxLayout(old_tab)
        db_hdr = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        self.legacy_db_lbl = QLabel(f"Local DB: {self.legacy_db_path or 'Not detected'}")
        self.legacy_db_lbl.setStyleSheet(f"color:{theme_tokens(self._theme_mode)['muted']};font-size:12px;")
        db_hdr.addWidget(self.legacy_db_lbl)
        b_pick_db = QPushButton("Choose .db File...")
        b_pick_db.clicked.connect(self.choose_legacy_db)
        b_ref_old = QPushButton("Rescan Local")
        b_ref_old.clicked.connect(self._refresh_legacy_customers)
        b_bkp_now = QPushButton("Backup DB to Cloud Now")
        b_bkp_now.setProperty("accent", "emerald")
        b_bkp_now.clicked.connect(self.backup_cloud_db_now)
        db_hdr.addWidget(b_pick_db)
        db_hdr.addWidget(b_ref_old)
        db_hdr.addWidget(b_bkp_now)
        ol.addLayout(db_hdr)

        self.legacy_search = QLineEdit()
        self.legacy_search.setPlaceholderText("Search old customers by ID, name, or phone...")
        self.legacy_search.textChanged.connect(self._render_legacy_customers)
        ol.addWidget(self.legacy_search)

        self.legacy_live_banner = QLabel(
            "Select an old customer and click 'Assign ID / Password' — popup closes immediately while files back up in background."
        )
        ol.addWidget(self.legacy_live_banner)

        self.legacy_list = QListWidget()
        self.legacy_list.itemDoubleClicked.connect(lambda _it: self.assign_and_sync_legacy_customer())
        ol.addWidget(self.legacy_list, 1)

        old_btns = QHBoxLayout()
        b_assign = QPushButton("Assign ID / Password && Sync to Cloud")
        b_assign.setProperty("accent", "cyan")
        b_assign.clicked.connect(self.assign_and_sync_legacy_customer)
        old_btns.addWidget(b_assign)
        old_btns.addStretch()
        ol.addLayout(old_btns)

        self.tabs = tabs
        self.legacy_tab_idx = tabs.addTab(old_tab, "Old Local Customers")

        root.addWidget(tabs, 1)
        self._apply_theme_colors()
        self._load_cached_first()
        self._refresh_legacy_customers()
        self.refresh_all(silent=True)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        paint_aurora_backdrop(self, p, self._theme_mode)
        p.end()

    def _apply_theme_colors(self) -> None:
        t = theme_tokens(self._theme_mode)
        is_dark = bool(t.get("dark", True))
        self.btn_theme.setText(t["label"])
        self.btn_theme.setIcon(svg_icon("palette", t["accent"], 16))
        self.hdr_title.setText(
            f"<b style='font-size:15px;color:{t['text']}'>{html.escape(str(self.admin_info.get('display_name', self.admin_id)))}</b>"
            f" &nbsp; <span style='color:{t['accent']}'>v4.2.1</span>"
        )
        warn_fg = "#FDE68A" if is_dark else "#92400E"
        warn_bg = "rgba(251,191,36,0.14)" if is_dark else "rgba(245,158,11,0.14)"
        self.warn_banner.setStyleSheet(
            f"background:{warn_bg}; border:1px solid #F59E0B; border-radius:10px; "
            f"color:{warn_fg}; padding:8px 12px; font-size:12px;"
        )
        list_qss = (
            f"QListWidget {{ background:{t['tile']}; border:1px solid {t['border']}; border-radius:12px; padding:6px; }}"
            "QListWidget::item { padding:4px; border-radius:10px; margin-bottom:4px; }"
            f"QListWidget::item:selected {{ background:{t['sel_bg']}; color:{t['sel_fg']}; }}"
        )
        self.cust_list.setStyleSheet(list_qss)
        self.legacy_list.setStyleSheet(list_qss)
        self.legacy_db_lbl.setStyleSheet(f"color:{t['muted']};font-size:12px;")
        self.legacy_live_banner.setStyleSheet(
            f"color:{t['accent']};background:{t['tile']};border:1px solid {t['border']};border-radius:8px;padding:7px 10px;font-size:12px;"
        )
        if hasattr(self, "_cat_hdr_lbl"):
            self._cat_hdr_lbl.setText(
                f"<b>Categories &amp; Sub-Categories</b><br>"
                f"<span style='color:{t['muted']};font-size:12px'>Manage global categories and sub-categories across vaults.</span>"
            )
        if self.customers:
            self._render_customers()
        if self.legacy_customers:
            self._render_legacy_customers()

    def _toggle_theme(self) -> None:
        keys = list(FROST_THEMES.keys())
        idx = (keys.index(self._theme_mode) + 1) % len(keys) if self._theme_mode in keys else 0
        self._theme_mode = apply_app_theme(keys[idx])
        self._apply_theme_colors()
        self.update()
        show_frosted_toast(self, f"Theme: {FROST_THEMES[self._theme_mode]['label']}", "info")

    def _handle_sign_out(self) -> None:
        try:
            self._api("POST", "/api/admin/logout", {}, timeout=6.0)
        except Exception:
            pass
        self.sign_out_requested = True
        self.accept()

    def _api(self, method: str, path: str, body: dict | None = None, timeout: float = 25.0) -> dict:
        return self._http.request_json(method, path, body=body, token=self.token, timeout=timeout)

    def _api_mutate(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        op_tag: str = "admin_sync",
        timeout: float = 25.0,
    ) -> dict:
        return self._sync_queue.send_or_enqueue(
            method,
            path,
            body,
            token=self.token,
            op_tag=op_tag,
            timeout=timeout,
        )

    def _update_sync_badge(self, *, online: bool = True) -> None:
        pending = self._sync_queue.pending_count()
        if pending > 0:
            self.sync_status_lbl.setText(f"🔒 Encrypted Queue ({pending} pending) • Auto-syncs")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 10px;")
        elif online:
            self.sync_status_lbl.setText(f"⚡ Encrypted & Synced ({len(self.customers)} customers)")
            self.sync_status_lbl.setStyleSheet("color:#34d399;font-size:12px;padding:0 10px;")
        else:
            self.sync_status_lbl.setText("⚠ Offline Encrypted Cache")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 10px;")

    def _auto_flush_offline_queue(self) -> None:
        if not self.token or self._sync_queue.pending_count() <= 0:
            return

        def _work() -> dict:
            return self._sync_queue.flush_once(self.token)

        def _done(res: dict) -> None:
            if int(res.get("synced", 0)) > 0:
                self.refresh_all(silent=True)
            else:
                self._update_sync_badge(online=not bool(res.get("pending")))

        run_bg(self, _work, _done, lambda _m: None)

    def _bootstrap_cache_key(self) -> str:
        return f"admin_bootstrap_{self.admin_id or 'ADMIN'}"

    def _apply_bootstrap_payload(self, payload: dict, *, save_cache: bool) -> None:
        self.customers = list(payload.get("customers", []) or [])
        if isinstance(payload.get("categories"), list) and payload["categories"]:
            self.categories = list(payload["categories"])
        if isinstance(payload.get("sub_categories"), dict):
            self.sub_categories = dict(payload["sub_categories"])
        warns = payload.get("security_warnings") or []
        if warns:
            self.warn_banner.setText("⚠ Security Action Recommended: " + " • ".join(str(w) for w in warns))
            self.warn_banner.setVisible(True)
        else:
            self.warn_banner.setVisible(False)
        if hasattr(self, "cb_sub_parent"):
            cur = self.cb_sub_parent.currentText()
            self.cb_sub_parent.blockSignals(True)
            self.cb_sub_parent.clear()
            self.cb_sub_parent.addItems(self.categories)
            if cur in self.categories:
                self.cb_sub_parent.setCurrentText(cur)
            self.cb_sub_parent.blockSignals(False)
            self._render_sub_cats()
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

    def _render_sub_cats(self) -> None:
        if not hasattr(self, "sub_list"):
            return
        self.sub_list.clear()
        parent_cat = self.cb_sub_parent.currentText()
        subs = []
        for k, vals in (self.sub_categories or {}).items():
            if k.lower() == parent_cat.lower():
                subs = list(vals)
                break
        if not subs:
            self.sub_list.addItem(f"No sub-categories inside '{parent_cat}' yet — add unlimited sub-categories above.")
            return
        for s in subs:
            it = QListWidgetItem(f"{parent_cat}  ›  {s}")
            it.setData(Qt.UserRole, (parent_cat, s))
            self.sub_list.addItem(it)

    def _admin_add_category(self) -> None:
        name = self.ed_adm_cat.text().strip()
        if not name:
            return

        def _ok(res: dict) -> None:
            self.ed_adm_cat.clear()
            if res.get("queued_offline"):
                if name not in self.categories:
                    self.categories.append(name)
                if hasattr(self, "cb_sub_parent"):
                    self.cb_sub_parent.addItem(name)
                self._update_sync_badge(online=False)
                show_frosted_toast(self, f"Category '{name}' encrypted & queued offline", "info")
                return
            self.categories = list(res.get("categories", self.categories))
            self.refresh_all(silent=True)

        run_bg(
            self,
            lambda: self._api_mutate("POST", "/api/admin/categories", {"name": name}, op_tag="adm_cat"),
            _ok,
            lambda msg: QMessageBox.warning(self, "Error", msg),
        )

    def _admin_add_sub_category(self) -> None:
        cat = self.cb_sub_parent.currentText().strip()
        raw = self.ed_sub_name.text().strip()
        names = [s.strip() for s in raw.split(",") if s.strip()]
        if not cat or not names:
            return

        def _ok(res: dict) -> None:
            self.ed_sub_name.clear()
            if res.get("queued_offline"):
                cur = list(self.sub_categories.get(cat) or [])
                for nm in names:
                    if nm not in cur:
                        cur.append(nm)
                self.sub_categories[cat] = cur
                self._render_sub_cats()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Sub-categories queued offline", "info")
                return
            self.sub_categories = dict(res.get("sub_categories", {}))
            self._render_sub_cats()

        run_bg(
            self,
            lambda: self._api_mutate("POST", "/api/admin/subcategories", {"category": cat, "names": names}, op_tag="adm_subcat"),
            _ok,
            lambda msg: QMessageBox.warning(self, "Error", msg),
        )

    def _admin_delete_sub_category(self) -> None:
        it = self.sub_list.currentItem()
        data = it.data(Qt.UserRole) if it else None
        if not isinstance(data, tuple) or len(data) != 2:
            QMessageBox.information(self, "Select Sub-Category", "Select a sub-category from the list first.")
            return
        cat, sub = data

        def _ok(res: dict) -> None:
            if res.get("queued_offline"):
                self.sub_categories[cat] = [s for s in (self.sub_categories.get(cat) or []) if s != sub]
                self._render_sub_cats()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Sub-category delete queued offline", "info")
                return
            self.sub_categories = dict(res.get("sub_categories", {}))
            self._render_sub_cats()

        run_bg(
            self,
            lambda: self._api_mutate("POST", "/api/admin/subcategories/delete", {"category": cat, "name": sub}, op_tag="adm_subcat"),
            _ok,
            lambda msg: QMessageBox.warning(self, "Error", msg),
        )

    def _load_cached_first(self) -> None:
        cached = self._cache.load_json(self._bootstrap_cache_key())
        if isinstance(cached, dict) and (cached.get("customers") is not None):
            self._apply_bootstrap_payload(cached, save_cache=False)
            if self._sync_queue.pending_count() > 0:
                self._update_sync_badge(online=False)
            else:
                self.sync_status_lbl.setText(f"Cached ({len(self.customers)}) • Syncing...")
                self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 10px;")

    def refresh_all(self, _checked: bool = False, *, silent: bool = False) -> None:
        self._refresh_gen += 1
        gen = self._refresh_gen
        self.sync_status_lbl.setText("⏳ Syncing Cloud...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:12px;padding:0 10px;")

        def _fetch() -> dict:
            if self.token and self._sync_queue.pending_count() > 0:
                self._sync_queue.flush_once(self.token)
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
                "sub_categories": cres.get("sub_categories", {}),
                "security_warnings": cres.get("security_warnings", []),
                "tasks": tres.get("tasks", []),
                "payments": pres.get("payments", []),
                "total_amount": pres.get("total_amount", 0),
            }

        def _ok(res: dict) -> None:
            if gen != self._refresh_gen:
                return
            self._apply_bootstrap_payload(res, save_cache=True)
            self._update_sync_badge(online=True)

        def _err(msg: str) -> None:
            if gen != self._refresh_gen:
                return
            self._update_sync_badge(online=False)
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
        esc = html.escape

        live = self._sync_states.get(src_key)
        migrated = reg.get(src_key)
        matched_cloud = (
            (live.get("uid") if live else None)
            or (migrated.get("cloud_user_id") if migrated else None)
            or (old_uid if old_uid in cloud_uids else None)
        )

        is_pending = False
        t = theme_tokens(self._theme_mode)
        ok_col = "#10B981"
        ok_sub = "#059669" if not t.get("dark", True) else "#a7f3d0"
        if live and live.get("state") in ("assigned", "syncing"):
            uid_s = esc(str(live.get("uid", old_uid)))
            d_done = int(live.get("docs_done", 0))
            d_tot = int(live.get("docs_total", docs_n))
            msg = esc(str(live.get("text", f"Backing up {d_done}/{d_tot} files...")))
            status_html = (
                f"<span style='color:{t['accent']};font-weight:bold'>ASSIGNED ✓ [{uid_s}]</span>"
                f" &nbsp; <span style='color:#D97706;font-weight:bold'>⏳ Files Backed Up: {d_done}/{d_tot}</span>"
            )
            sub_line = f"{msg}  •  Tasks: {tasks_n}  •  Payments: {pays_n}"
        elif live and live.get("state") == "error":
            is_pending = True
            status_html = f"<span style='color:{t['danger_fg']};font-weight:bold'>SYNC FAILED — {esc(str(live.get('error', 'Retry')))}</span>"
            sub_line = f"{esc(str(c.get('phone', 'No phone') or 'No phone'))}  •  Docs: {docs_n}  •  Click to retry"
        elif migrated:
            d_done = int(migrated.get("docs_uploaded", 0))
            d_tot = int(migrated.get("docs_total", docs_n))
            uid_s = esc(str(migrated.get("cloud_user_id") or matched_cloud or old_uid))
            status_html = (
                f"<span style='color:{ok_col};font-weight:bold'>ASSIGNED &amp; BACKED UP ✓ [{uid_s}]</span>"
                f" &nbsp; <span style='color:{ok_sub};font-weight:bold'>📦 Files: {d_done}/{d_tot} Synced</span>"
            )
            sub_line = (
                f"{esc(str(c.get('phone', 'No phone') or 'No phone'))}  •  "
                f"Tasks: {migrated.get('tasks_synced', tasks_n)}  •  Payments: {migrated.get('pays_synced', pays_n)}  •  Cloud ✓"
            )
        elif matched_cloud:
            status_html = f"<span style='color:{ok_col};font-weight:bold'>ASSIGNED ✓ [{esc(matched_cloud)}]</span>"
            sub_line = f"{esc(str(c.get('phone', 'No phone') or 'No phone'))}  •  Docs: {docs_n}  •  Tasks: {tasks_n}  •  Payments: {pays_n}"
        else:
            is_pending = True
            status_html = "<span style='color:#D97706;font-weight:bold'>PENDING ID &amp; CLOUD SYNC</span>"
            sub_line = f"{esc(str(c.get('phone', 'No phone') or 'No phone'))}  •  Docs: {docs_n}  •  Tasks: {tasks_n}  •  Payments: {pays_n}"

        h = (
            f"<div style='line-height:1.48'>"
            f"<b style='color:{t['text']};font-size:13px'>{esc(str(c.get('full_name', '')))}</b>"
            f" &nbsp; <span style='color:{t['accent']};font-size:11px'>[Old: {esc(old_uid)}]</span>"
            f" &nbsp;&nbsp; {status_html}<br>"
            f"<span style='color:{t['muted']};font-size:11px'>{sub_line}</span>"
            f"</div>"
        )
        return h, matched_cloud, is_pending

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
                    f"⚡ {running_n} customer backup(s) uploading in background — you can assign ID/Password to the next customer now!"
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
            tile_html, matched_cloud, is_pending = self._build_legacy_tile_html(c, reg, cloud_uids)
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

            t = theme_tokens(self._theme_mode)
            it = QListWidgetItem(self.legacy_list)
            card = QLabel(tile_html)
            card.setStyleSheet(f"background:{t['tile']}; border:1px solid {t['border']}; border-radius:10px; padding:10px 14px;")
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
            tile_html, _, _ = self._build_legacy_tile_html(c, reg, cloud_uids)
            lbl.setText(tile_html)
        pending_cnt = sum(1 for item in self.legacy_customers if self._build_legacy_tile_html(item, reg, cloud_uids)[2])
        self._update_legacy_banner_and_tab(pending_cnt)

    def _refresh_cloud_customers_quiet(self) -> None:
        run_bg(
            self,
            lambda: self._api("GET", "/api/admin/customers"),
            lambda cres: (
                setattr(self, "customers", list(cres.get("customers", []) or [])),
                self._render_customers(),
                self._render_legacy_customers(),
            ),
        )

    def backup_cloud_db_now(self) -> None:
        self.sync_status_lbl.setText("⏳ Backing up DB...")
        run_bg(
            self,
            lambda: self._api("POST", "/api/admin/backup-db", {}, timeout=60.0),
            lambda _res: (
                self.sync_status_lbl.setText(f"⚡ Synced ({len(self.customers)} customers)"),
                QMessageBox.information(self, "Backup Complete", "AES-256-GCM encrypted database snapshot backed up to Dual Telegram!"),
            ),
            lambda msg: QMessageBox.warning(self, "Backup Error", msg),
        )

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
                f"'{lc.get('full_name', '')}' is already assigned [{cur_state.get('uid', '')}] and backing up in background.",
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Assign Cloud ID & Password — {lc.get('full_name', '')}")
        dlg.setMinimumWidth(480)
        lay = QVBoxLayout(dlg)
        form = QFormLayout()

        ed_uid = QLineEdit(str(lc.get("_synced_cloud_uid") or lc.get("old_user_id", "")))
        ed_name = QLineEdit(str(lc.get("full_name", "")))
        ed_phone = QLineEdit(str(lc.get("phone", "")))
        ed_email = QLineEdit(str(lc.get("email", "")))
        ed_addr = QLineEdit(str(lc.get("address", "")))
        ed_pw = QLineEdit(); ed_pw.setEchoMode(QLineEdit.Password); ed_pw.setPlaceholderText("Min 8 chars (letters + numbers)")
        ed_pw2 = QLineEdit(); ed_pw2.setEchoMode(QLineEdit.Password); ed_pw2.setPlaceholderText("Confirm Password")

        chk_docs = QCheckBox(f"Sync Documents ({len(lc.get('documents', []))} files -> AES-256-GCM + Dual Telegram)")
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
        btn_go.setProperty("accent", "cyan")
        lay.addWidget(btn_go)

        def _start() -> None:
            uid = ed_uid.text().strip().upper()
            pw = ed_pw.text()
            pw2 = ed_pw2.text()
            existing_match = next((c for c in self.customers if str(c.get("user_id", "")).upper() == uid), None)

            if not uid:
                QMessageBox.warning(dlg, "Missing User ID", "Please enter a Cloud User ID.")
                return
            if not existing_match and len(pw) < 8:
                QMessageBox.warning(dlg, "Weak Password", "Password must be at least 8 characters long (mix letters & numbers).")
                return
            if pw and pw != pw2:
                QMessageBox.warning(dlg, "Mismatch", "Password and Confirm Password do not match.")
                return
            if existing_match and pw and not self.is_owner:
                QMessageBox.warning(dlg, "Existing Cloud ID", f"'{uid}' already exists on Cloud. Owner permission is required to reset its password.")
                return

            docs_total = len([d for d in lc.get("documents", []) if Path(str(d.get("file_path") or "")).is_file()]) if chk_docs.isChecked() else 0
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
                st.update({"state": "syncing", "uid": uid, "docs_done": info.get("docs_done", 0), "docs_total": info.get("docs_total", docs_total), "text": info.get("message", "Backing up...")})
                self._sync_states[skey] = st
                self._refresh_single_legacy_tile(skey)

            def _on_done(skey: str, res: dict) -> None:
                self._sync_states[skey] = {"state": "done", "uid": str(res.get("cloud_user_id") or uid), "docs_done": int(res.get("docs_uploaded", 0)), "docs_total": int(res.get("docs_total", docs_total))}
                self._sync_workers.pop(skey, None)
                self._refresh_cloud_customers_quiet()
                self._refresh_single_legacy_tile(skey)

            def _on_fail(skey: str, msg: str) -> None:
                self._sync_states[skey] = {"state": "error", "uid": uid, "error": msg}
                self._sync_workers.pop(skey, None)
                self._refresh_single_legacy_tile(skey)

            worker.progress_info.connect(_on_progress)
            worker.finished_key.connect(_on_done)
            worker.failed_key.connect(_on_fail)
            worker.start()

        btn_go.clicked.connect(_start)
        dlg.exec()

    def closeEvent(self, event) -> None:
        if hasattr(self, "_sync_timer"):
            self._sync_timer.stop()
        running = [w for w in self._sync_workers.values() if w.isRunning()]
        if running:
            ans = QMessageBox.question(
                self,
                "Backup Running",
                f"{len(running)} customer file backup(s) are still uploading to Cloud.\nClose anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ans != QMessageBox.Yes:
                event.ignore()
                return
            for w in running:
                w.wait(2000)
        for th in list(getattr(self, "_bg_workers", [])):
            if th.isRunning():
                th.wait(5000)
        super().closeEvent(event)

    def _render_customers(self) -> None:
        q = self.cust_search.text().strip().lower() if hasattr(self, "cust_search") else ""
        self.filtered_customers = [
            c for c in self.customers
            if not q
            or q in str(c.get("full_name", "")).lower()
            or q in str(c.get("user_id", "")).lower()
            or q in str(c.get("phone", "")).lower()
        ]
        self.cust_list.clear()
        esc = html.escape
        t = theme_tokens(self._theme_mode)
        for c in self.filtered_customers:
            it = QListWidgetItem(self.cust_list)
            card = QLabel(
                f"<div style='line-height:1.45'>"
                f"<b style='color:{t['text']};font-size:13px'>{esc(str(c.get('full_name', '')))}</b>"
                f" &nbsp; <span style='color:{t['accent']};font-size:11px'>[{esc(str(c.get('user_id', '')))}]</span><br>"
                f"<span style='color:{t['muted']};font-size:11px'>{esc(str(c.get('phone', 'No phone') or 'No phone'))}  •  {c.get('doc_count', 0)} docs</span>"
                f"</div>"
            )
            card.setStyleSheet(f"background:{t['tile']}; border:1px solid {t['border']}; border-radius:10px; padding:10px 14px;")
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
        ed_pw = QLineEdit(); ed_pw.setEchoMode(QLineEdit.Password)
        form.addRow("Customer Password:", ed_pw)
        btn = QPushButton("Verify & Open Vault")
        btn.setProperty("accent", "cyan")
        form.addRow("", btn)

        def _go() -> None:
            btn.setEnabled(False)
            btn.setText("Verifying...")
            payload = {"user_id": cust["user_id"], "password": ed_pw.text()}

            def _ok(res: dict) -> None:
                dlg.accept()
                CustomerPortalWindow(self.base_url, res["token"], res["customer"], self, embedded_admin=True).exec()
                self._theme_mode = apply_app_theme(load_saved_theme_id(), persist=False)
                self._apply_theme_colors()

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
            CustomerPortalWindow(self.base_url, res["token"], res["customer"], self, embedded_admin=True).exec()
            self._theme_mode = apply_app_theme(load_saved_theme_id(), persist=False)
            self._apply_theme_colors()

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Error")
            QMessageBox.warning(self, "Error", msg)

        run_bg(self, lambda: self._api("POST", "/api/admin/impersonate", {"customer_id": cust["id"]}), _ok, _err)

    def upload_docs_for_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            f"Upload Documents for {cust.get('full_name', '')}",
            "",
            "Documents (*.pdf *.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.txt)",
        )
        if not paths:
            return
        files = [Path(p) for p in paths if Path(p).is_file()]
        if not files:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Upload {len(files)} Document(s) — {cust.get('user_id', '')}")
        dlg.setMinimumWidth(420)
        form = QFormLayout(dlg)
        lbl_f = QLabel(f"{len(files)} file(s): " + ", ".join(p.name for p in files[:4]) + (f" (+{len(files)-4})" if len(files) > 4 else ""))
        lbl_f.setWordWrap(True)
        ed_prefix = QLineEdit()
        if len(files) == 1:
            ed_prefix.setText(files[0].stem)
        else:
            ed_prefix.setPlaceholderText("Optional title prefix (blank = use filenames)")
        cb_cat = QComboBox()
        cb_cat.addItems(self.categories or ["General"])
        if "General" in self.categories:
            cb_cat.setCurrentText("General")
        cb_sub = QComboBox()

        def _sync_subs(c_name: str) -> None:
            cb_sub.clear()
            cb_sub.addItem("— Optional —", "")
            for s in (self.sub_categories or {}).get(c_name, []):
                cb_sub.addItem(s, s)

        cb_cat.currentTextChanged.connect(_sync_subs)
        _sync_subs(cb_cat.currentText())
        pbar = QProgressBar(); pbar.setVisible(False)
        ring_adm = CircularProgressBadge(38, dlg)
        ring_adm.setVisible(False)
        prog_row = QHBoxLayout()
        prog_row.addWidget(ring_adm)
        prog_row.addWidget(pbar, 1)
        ring_adm.progressPosted.connect(lambda p, _s: pbar.setValue(p))
        btn = QPushButton(f"Upload {len(files)} File(s)")
        btn.setProperty("accent", "emerald")
        form.addRow("Files:", lbl_f)
        form.addRow("Title:" if len(files) == 1 else "Prefix:", ed_prefix)
        form.addRow("Category:", cb_cat)
        form.addRow("Sub-Category:", cb_sub)
        form.addRow("", prog_row)
        form.addRow("", btn)

        def _go() -> None:
            oversized = [f.name for f in files if f.stat().st_size > 25 * 1024 * 1024]
            if oversized:
                QMessageBox.warning(dlg, "File Too Large", "Under 25 MB required:\n" + "\n".join(oversized[:6]))
                return
            btn.setEnabled(False)
            pbar.setRange(0, 100)
            pbar.setValue(0)
            pbar.setVisible(True)
            ring_adm.set_progress(0, "Starting...")
            ring_adm.setVisible(True)
            cat_n = cb_cat.currentText() or "General"
            sub_n = str(cb_sub.currentData() or "")
            pref = ed_prefix.text().strip()

            def _work() -> dict:
                ok_n = 0
                errs: list[str] = []
                tot_f = max(1, len(files))
                for idx_f, fp in enumerate(files, start=1):
                    try:
                        raw = fp.read_bytes()
                        title = (pref or fp.stem) if len(files) == 1 else (f"{pref} — {fp.stem}" if pref else fp.stem)
                        self._api(
                            "POST",
                            f"/api/admin/customers/{cust['id']}/upload",
                            {
                                "filename": fp.name,
                                "title": title,
                                "category": cat_n,
                                "sub_category": sub_n,
                                "content_base64": base64.b64encode(raw).decode("ascii"),
                            },
                            timeout=90.0,
                        )
                        ok_n += 1
                        ring_adm.post_progress(int(idx_f * 100 / tot_f), f"{idx_f}/{tot_f}")
                    except Exception as exc:
                        errs.append(f"{fp.name}: {exc}")
                return {"ok": ok_n, "errors": errs}

            def _done(res: dict) -> None:
                ring_adm.set_progress(100, "Done")
                pbar.setValue(100)
                errs = res.get("errors") or []
                if errs:
                    btn.setEnabled(True)
                    QMessageBox.warning(dlg, "Partial Upload", f"Uploaded {res['ok']}, failed {len(errs)}:\n" + "\n".join(errs[:5]))
                    if res["ok"]:
                        self.refresh_all(silent=True)
                    return
                dlg.accept()
                show_frosted_toast(self, f"Uploaded {res['ok']} doc(s) for {cust.get('user_id', '')}", "ok")
                self.refresh_all(silent=True)

            run_bg(self, _work, _done, lambda m: (btn.setEnabled(True), QMessageBox.warning(dlg, "Upload Failed", m)))

        btn.clicked.connect(_go)
        dlg.exec()

    def open_manage_admins(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Manage Admin Accounts")
        dlg.setMinimumWidth(460)
        form = QFormLayout(dlg)
        cb_target = QComboBox()
        cb_target.addItems(["ADMIN-1", "ADMIN-2"])

        chk_u = QCheckBox("Change Admin Username")
        ed_uid = QLineEdit(); ed_uid.setPlaceholderText("New Admin Username"); ed_uid.setEnabled(False)
        chk_u.toggled.connect(ed_uid.setEnabled)

        chk_p1 = QCheckBox("Change Password 1 (min 8 chars)")
        ed_p1 = QLineEdit(); ed_p1.setEchoMode(QLineEdit.Password); ed_p1.setEnabled(False)
        chk_p1.toggled.connect(ed_p1.setEnabled)

        chk_p2 = QCheckBox("Change Password 2 (Master Key)")
        ed_p2 = QLineEdit(); ed_p2.setEchoMode(QLineEdit.Password); ed_p2.setEnabled(False)
        chk_p2.toggled.connect(ed_p2.setEnabled)

        chk_rec = QCheckBox("Rotate Private Recovery Code (min 8 chars)")
        ed_rec = QLineEdit(); ed_rec.setPlaceholderText("New private recovery code"); ed_rec.setEnabled(False)
        chk_rec.toggled.connect(ed_rec.setEnabled)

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
        form.addRow(chk_rec, ed_rec)
        btn = QPushButton("Save Selected Changes")
        btn.setProperty("accent", "emerald")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "target_admin_id": cb_target.currentText(),
                "new_admin_id": ed_uid.text().strip() if chk_u.isChecked() and ed_uid.text().strip() else None,
                "new_password": ed_p1.text() if chk_p1.isChecked() and ed_p1.text() else None,
                "new_password2": ed_p2.text() if chk_p2.isChecked() and ed_p2.text() else None,
                "new_recovery_code": ed_rec.text().strip() if chk_rec.isChecked() and ed_rec.text().strip() else None,
            }
            if not any(v for k, v in payload.items() if k != "target_admin_id"):
                QMessageBox.information(dlg, "Nothing Selected", "Check at least one field to update.")
                return
            btn.setEnabled(False)
            btn.setText("Saving...")

            def _ok(_res: dict) -> None:
                QMessageBox.information(dlg, "Updated", f"{cb_target.currentText()} credentials updated!")
                dlg.accept()
                self.refresh_all(silent=True)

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

        def _ok(res: dict) -> None:
            if res.get("queued_offline"):
                self.customers = [c for c in self.customers if c.get("id") != cust["id"]]
                self._render_customers()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Delete queued securely offline", "info")
                return
            self.refresh_all(silent=True)

        run_bg(
            self,
            lambda: self._api_mutate("POST", f"/api/admin/customers/{cust['id']}/delete", {}, op_tag="adm_del_cust"),
            _ok,
            lambda msg: QMessageBox.warning(self, "Error", msg),
        )

    def open_trash_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Trash — Recover Deleted Customers (30 Days)")
        dlg.resize(620, 420)
        lay = QVBoxLayout(dlg)
        lst = QListWidget(); lst.addItem("Loading trash items...")
        lay.addWidget(lst, 1)
        btn = QPushButton("Restore Selected Customer")
        btn.setProperty("accent", "emerald")
        btn.setEnabled(False)
        lay.addWidget(btn)
        deleted_ref: list[dict] = []

        def _loaded(res: dict) -> None:
            deleted_ref[:] = list(res.get("customers", []) or [])
            lst.clear()
            for c in deleted_ref:
                lst.addItem(f"{c.get('full_name', '')}  [{c.get('user_id', '')}]  —  Deleted: {c.get('deleted_at', '')}")
            btn.setEnabled(bool(deleted_ref))

        run_bg(self, lambda: self._api("GET", "/api/admin/customers/trash"), _loaded, lambda m: (lst.clear(), lst.addItem(m)))

        def _restore() -> None:
            idx = lst.currentRow()
            if idx < 0 or idx >= len(deleted_ref):
                return
            cid = deleted_ref[idx]["id"]
            btn.setEnabled(False)
            run_bg(
                self,
                lambda: self._api("POST", f"/api/admin/customers/{cid}/restore", {}),
                lambda _res: (QMessageBox.information(dlg, "Restored", "Customer restored!"), dlg.accept(), self.refresh_all(silent=True)),
                lambda msg: (btn.setEnabled(True), QMessageBox.warning(dlg, "Error", msg)),
            )

        btn.clicked.connect(_restore)
        dlg.exec()

    def new_customer(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Create New Customer")
        dlg.setMinimumWidth(440)
        form = QFormLayout(dlg)
        u, n, fn, mn, ph, em, addr, dob, bg, pw = (QLineEdit() for _ in range(10))
        dob.setPlaceholderText("YYYY-MM-DD")
        pw.setEchoMode(QLineEdit.Password)
        pw.setPlaceholderText("Min 8 chars (letters + numbers)")
        form.addRow("Assign User ID:", u)
        form.addRow("Full Name *:", n)
        form.addRow("Father's Name:", fn)
        form.addRow("Mother's Name:", mn)
        form.addRow("Mobile:", ph)
        form.addRow("DOB:", dob)
        form.addRow("Email:", em)
        form.addRow("Address:", addr)
        form.addRow("Blood Group:", bg)
        form.addRow("Password *:", pw)
        btn = QPushButton("Create Customer")
        btn.setProperty("accent", "emerald")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "user_id": u.text().strip(),
                "full_name": n.text().strip(),
                "father_name": fn.text().strip(),
                "mother_name": mn.text().strip(),
                "phone": ph.text().strip(),
                "dob": dob.text().strip(),
                "email": em.text().strip(),
                "address": addr.text().strip(),
                "blood_group": bg.text().strip(),
                "password": pw.text(),
            }
            btn.setEnabled(False)
            run_bg(
                self,
                lambda: self._api("POST", "/api/admin/customers", payload),
                lambda _res: (dlg.accept(), self.refresh_all(silent=True)),
                lambda msg: (btn.setEnabled(True), QMessageBox.warning(dlg, "Error", msg)),
            )

        btn.clicked.connect(_save)
        dlg.exec()

    def edit_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Edit / Assign Username & PW — {cust.get('user_id', '')}")
        dlg.setMinimumWidth(460)
        form = QFormLayout(dlg)
        u = QLineEdit(str(cust.get("user_id", "")))
        n = QLineEdit(str(cust.get("full_name", "")))
        fn = QLineEdit(str(cust.get("father_name", "")))
        mn = QLineEdit(str(cust.get("mother_name", "")))
        ph = QLineEdit(str(cust.get("phone", "")))
        dob = QLineEdit(str(cust.get("dob", "")))
        em = QLineEdit(str(cust.get("email", "")))
        addr = QLineEdit(str(cust.get("address", "")))
        bg = QLineEdit(str(cust.get("blood_group", "")))
        pw = QLineEdit(); pw.setEchoMode(QLineEdit.Password); pw.setPlaceholderText("Leave blank to keep current (min 8 chars)")
        form.addRow("User ID:", u)
        form.addRow("Full Name (Constant):", n)
        form.addRow("Father's Name:", fn)
        form.addRow("Mother's Name:", mn)
        form.addRow("Mobile (Constant):", ph)
        form.addRow("DOB (Constant):", dob)
        form.addRow("Address (Constant):", addr)
        form.addRow("Email:", em)
        form.addRow("Blood Group:", bg)
        form.addRow("New Password:", pw)
        btn = QPushButton("Save Changes")
        btn.setProperty("accent", "cyan")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "user_id": u.text().strip(),
                "full_name": n.text().strip(),
                "father_name": fn.text().strip(),
                "mother_name": mn.text().strip(),
                "phone": ph.text().strip(),
                "dob": dob.text().strip(),
                "email": em.text().strip(),
                "address": addr.text().strip(),
                "blood_group": bg.text().strip(),
                "new_password": pw.text(),
            }
            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    cust.update({k: v for k, v in payload.items() if k != "new_password" and v})
                    self._render_customers()
                    self._update_sync_badge(online=False)
                    QMessageBox.information(dlg, "Saved Offline (Encrypted)", "Customer update encrypted locally and queued for auto-sync.")
                    dlg.accept()
                    return
                dlg.accept()
                self.refresh_all(silent=True)

            btn.setEnabled(False)
            run_bg(
                self,
                lambda: self._api_mutate("PUT", f"/api/admin/customers/{cust['id']}", payload, op_tag="adm_edit_cust")
                if not payload.get("new_password")
                else self._api("PUT", f"/api/admin/customers/{cust['id']}", payload),
                _ok,
                lambda msg: (btn.setEnabled(True), QMessageBox.warning(dlg, "Error", msg)),
            )

        btn.clicked.connect(_save)
        dlg.exec()

    def add_task(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Add Task (Linked to Customer)")
        form = QFormLayout(dlg)
        cb_cust = QComboBox()
        for c in self.customers:
            cb_cust.addItem(f"{c.get('full_name', '')} [{c.get('user_id', '')}]", c.get("id"))
        t = QLineEdit(); d = QLineEdit(); d.setPlaceholderText("YYYY-MM-DD")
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
        btn.setProperty("accent", "cyan")
        form.addRow("", btn)

        def _save() -> None:
            payload = {"customer_id": cb_cust.currentData(), "title": t.text().strip(), "due_date": d.text().strip(), "amount": amt.value(), "discount": disc.value(), "gst_pct": gst.value()}
            btn.setEnabled(False)

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    self.tasks.insert(0, {**payload, "id": 0, "status": "pending", "total_payable": amt.value()})
                    self.task_list.insertItem(0, f"[PENDING-OFFLINE]  {payload['title']}  —  Due: {payload['due_date'] or '—'}  |  ₹{amt.value()}")
                    self._update_sync_badge(online=False)
                    dlg.accept()
                    show_frosted_toast(self, "Task encrypted & queued offline", "info")
                    return
                dlg.accept()
                self.refresh_all(silent=True)

            run_bg(self, lambda: self._api_mutate("POST", "/api/admin/tasks", payload, op_tag="adm_task"), _ok, lambda m: (btn.setEnabled(True), QMessageBox.warning(dlg, "Error", m)))

        btn.clicked.connect(_save)
        dlg.exec()

    def complete_selected_task(self) -> None:
        idx = self.task_list.currentRow()
        if idx < 0 or idx >= len(self.tasks):
            return
        tid = self.tasks[idx].get("id")
        if not tid:
            QMessageBox.information(self, "Pending Sync", "Task is still waiting to sync online.")
            return

        def _ok(res: dict) -> None:
            if res.get("queued_offline"):
                self.tasks[idx]["status"] = "completed"
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Task completion queued offline", "info")
                return
            self.refresh_all(silent=True)

        run_bg(self, lambda: self._api_mutate("POST", f"/api/admin/tasks/{tid}/complete", {}, op_tag="adm_task_done"), _ok, lambda m: QMessageBox.warning(self, "Error", m))

    def add_payment(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Record Payment (Linked to Customer)")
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
                    cb_task.addItem(f"{t.get('title', '')}  (₹{t.get('total_payable') or t.get('amount') or 0} | {t.get('status', 'pending')})", t.get("title", ""))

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
        btn.setProperty("accent", "emerald")
        form.addRow("", btn)

        def _save() -> None:
            t_label = cb_task.currentData()
            final_note = f"[{t_label}] {note.text().strip()}".strip() if t_label else note.text().strip()
            payload = {"customer_id": cb_cust.currentData(), "amount": amt.value(), "paid_date": d.text().strip(), "note": final_note}
            btn.setEnabled(False)

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    self.pay_list.insertItem(0, f"₹{amt.value()}  •  {final_note or 'Payment'} [Offline Queue]")
                    self._update_sync_badge(online=False)
                    dlg.accept()
                    show_frosted_toast(self, "Payment encrypted & queued offline", "info")
                    return
                dlg.accept()
                self.refresh_all(silent=True)

            run_bg(self, lambda: self._api_mutate("POST", "/api/admin/payments", payload, op_tag="adm_pay"), _ok, lambda m: (btn.setEnabled(True), QMessageBox.warning(dlg, "Error", m)))

        btn.clicked.connect(_save)
        dlg.exec()
