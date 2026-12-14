"""Tests for Cross-Platform Two-Way Sync (Shared Syncthing Folder & LAN Wi-Fi Sync Server)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

from db import Database  # noqa: E402
from doc_engine import finalize_initial_vault_file  # noqa: E402
from sync_engine import LanSyncServer, sync_with_folder, sync_with_remote_server  # noqa: E402


def _make_img(path: Path) -> None:
    Image.new("RGB", (400, 260), (220, 235, 250)).save(path, format="PNG")


class CrossPlatformSyncTests(unittest.TestCase):
    def test_two_way_folder_sync_and_lan_wifi_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            db_linux = Database(tp / "linux_data")
            db_win = Database(tp / "win_data")
            db_mob = Database(tp / "mob_data")
            sync_dir = tp / "CustomerDeskSync"

            # Linux creates Customer + Document + Task + Payment
            c1 = db_linux.create_customer("Suresh Yadav", phone="9876501234", email="suresh@ex.com")
            f1 = tp / "aadhaar.png"
            _make_img(f1)
            d1 = db_linux.create_document(c1["id"], "Aadhaar Front", "Aadhaar Card", "", "aadhaar.png", "PNG", f1.stat().st_size, 400, 260)
            vp1 = finalize_initial_vault_file(db_linux.vault_dir, c1["customer_code"], d1["id"], f1, "aadhaar.png")
            with db_linux._connect() as conn:
                conn.execute("UPDATE document_versions SET file_path=? WHERE document_id=? AND version_num=1", (str(vp1), d1["id"]))
            db_linux.create_task(c1["id"], "PAN Card", fee_amount=250.0, due_date="2026-12-20", portal_name="NSDL", ref_number="ACK55")
            db_linux.add_payment(c1["id"], amount=100.0, mode="UPI")

            # Windows creates a DIFFERENT customer offline before syncing
            c2 = db_win.create_customer("Meena Kumari", phone="9111122222")
            db_win.create_task(c2["id"], "Income Cert", fee_amount=150.0, due_date="2026-12-21")

            # Sync Linux -> Folder -> Windows -> Folder -> Linux (Syncthing simulation)
            sync_with_folder(db_linux, sync_dir)
            st_win = sync_with_folder(db_win, sync_dir)
            self.assertEqual(st_win["customers"], 1)
            self.assertEqual(st_win["documents"], 1)
            self.assertEqual(st_win["files"], 1)

            st_lin = sync_with_folder(db_linux, sync_dir)
            self.assertEqual(st_lin["customers"], 1)

            self.assertEqual(len(db_linux.search_customers("")), 2)
            self.assertEqual(len(db_win.search_customers("")), 2)
            win_c1 = db_win.get_customer_by_code(c1["customer_code"])
            win_docs = db_win.list_customer_documents(win_c1["id"])
            self.assertEqual(len(win_docs), 1)
            self.assertTrue(Path(win_docs[0]["latest_path"]).is_file())

            # Mobile adds a payment offline and syncs with Linux via LAN Wi-Fi Sync Server
            c3 = db_mob.create_customer("Vikram Patel", phone="9333344444")
            srv = LanSyncServer(db_linux)
            try:
                st_mob = sync_with_remote_server(db_mob, srv.url)
                self.assertEqual(st_mob["customers"], 2)
            finally:
                srv.stop()

            self.assertEqual(len(db_mob.search_customers("")), 3)
            self.assertEqual(len(db_linux.search_customers("")), 3)

            # Re-running folder sync is strictly idempotent (0 duplicate customers/tasks/payments)
            st_idem = sync_with_folder(db_linux, sync_dir)
            self.assertEqual(st_idem["customers"], 0)
            self.assertEqual(st_idem["tasks"], 0)
            self.assertEqual(st_idem["payments"], 0)

    def test_offscreen_sync_dialog(self) -> None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from ui_sync_dialog import SyncDialog
        from ui_theme import STUDIO_QSS

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STUDIO_QSS)
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "data")
            dlg = SyncDialog(db)
            dlg._toggle_server()
            self.assertIsNotNone(dlg._server)
            self.assertIn("/?t=", dlg.ed_srv_url.text())
            dlg._toggle_server()
            self.assertIsNone(dlg._server)
            dlg.close()
        app.quit()


if __name__ == "__main__":
    unittest.main()
