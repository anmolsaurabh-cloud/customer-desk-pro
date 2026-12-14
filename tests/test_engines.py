"""Comprehensive unit & offscreen UI integration tests for Features #1–#34."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

from db import CHECKLIST_PROFILES, Database, SERVICE_TEMPLATES  # noqa: E402
from doc_engine import compose_smart_id_card_stick, finalize_initial_vault_file  # noqa: E402
from image_lab_engine import (  # noqa: E402
    apply_watermark_and_stamp,
    compose_paper_saver_sheet,
    compose_passport_sheet,
    enhance_document_image,
    warp_perspective,
)
from pdf_toolkit_engine import (  # noqa: E402
    build_merged_pdf,
    extract_pdf_pages_as_images,
    get_pdf_page_count,
    lock_pdf,
    split_pdf_pages,
    unlock_pdf,
)
from qr_wifi_engine import WifiUploadServer, encode_qr_matrix, render_qr_id_card, save_qr_id_card_pdf  # noqa: E402
from vault_ops_engine import (  # noqa: E402
    build_receipt_text,
    create_full_backup_zip,
    export_csv_report,
    export_customer_zip,
    hash_pin,
    render_receipt_pdf,
    restore_full_backup_zip,
    scan_new_hot_files,
    verify_pin,
)


def _sample_img(path: Path, w: int = 800, h: int = 520, bg=(240, 245, 252)) -> None:
    im = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(im)
    d.rectangle([30, 30, w - 30, h - 30], outline=(25, 65, 160), width=8)
    d.line([(50, 120), (w - 50, 120)], fill=(15, 23, 42), width=6)
    im.save(path, format="PNG")


class CustomerDesk34FeaturesTests(unittest.TestCase):
    def test_db_migrations_family_trash_expiry_udhaar_prints_and_analytics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            db = Database(tp / "data")
            c1 = db.create_customer("Amit Singh", phone="9876543210", email="amit@example.com")
            c2 = db.create_customer("Neha Singh", phone="9123456789")

            # Family links (#28)
            db.link_family_member(c1["id"], c2["id"], "Spouse")
            links = db.list_family_links(c1["id"])
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0]["relation"], "Spouse")

            # Checklist profiles (#32)
            db.set_customer_checklist_profile(c1["id"], "Student")
            cats = [x["category"] for x in db.get_document_availability(c1["id"])]
            self.assertIn("Transfer / TC", cats)

            # Tasks with portal + ref_number (#17)
            t1 = db.create_task(
                c1["id"],
                "PAN Correction",
                category="PAN / Aadhaar Service",
                fee_amount=300.0,
                discount_amount=50.0,
                due_date="2026-12-16",
                portal_name="NSDL",
                ref_number="ACK-998877",
            )
            self.assertEqual(t1["portal_name"], "NSDL")
            self.assertEqual(t1["ref_number"], "ACK-998877")

            # Today collection, Udhaar list, Print logging (#10, #18, #31)
            db.add_payment(c1["id"], amount=100.0, mode="UPI", task_id=t1["id"])
            today_col = db.get_today_collection()
            self.assertEqual(today_col["total"], 100.0)
            udhaar = db.list_udhaar_customers()
            self.assertEqual(len(udhaar), 1)
            self.assertEqual(udhaar[0]["balance_due"], 150.0)

            db.record_print_job(c1["id"], "PAN Form", color_mode="Color", pages=2, cost=20.0, add_to_bill=True)
            self.assertEqual(len(db.list_customer_prints(c1["id"])), 1)
            analytics = db.get_analytics_summary()
            self.assertEqual(analytics["prints"]["pages"], 2)

            # Soft-delete Trash & Restore + Document Expiry (#16, #20)
            f1 = tp / "dl.png"
            _sample_img(f1)
            doc = db.create_document(c1["id"], "Driving License", "Voter ID / DL", str(f1), "dl.png", "PNG", f1.stat().st_size, 800, 520)
            soon = (datetime.now().date() + timedelta(days=5)).strftime("%Y-%m-%d")
            db.set_document_expiry(doc["id"], soon)
            self.assertEqual(len(db.get_expiring_documents(days_ahead=15)), 1)

            db.soft_delete_document(doc["id"])
            self.assertEqual(len(db.list_customer_documents(c1["id"])), 0)
            self.assertEqual(len(db.list_trashed_documents(c1["id"])), 1)
            db.restore_document(doc["id"])
            self.assertEqual(len(db.list_customer_documents(c1["id"])), 1)

    def test_image_lab_and_smart_id_card_engines(self) -> None:
        im = Image.new("RGB", (600, 420), (220, 225, 230))
        d = ImageDraw.Draw(im)
        d.rectangle([80, 60, 520, 360], fill=(250, 250, 255), outline=(20, 40, 120), width=6)

        warped = warp_perspective(im, [(0.1, 0.1), (0.9, 0.12), (0.88, 0.9), (0.12, 0.88)])
        self.assertGreater(warped.width, 100)
        self.assertGreater(warped.height, 100)

        for mode in ("original", "magic_color", "bw_scan", "gray_doc"):
            enh = enhance_document_image(im, mode=mode, brightness=1.05, contrast=1.15, sharpness=1.2, remove_shadow=True)
            self.assertEqual(enh.size, im.size)

        stamped = apply_watermark_and_stamp(im, watermark_text="SELF ATTESTED", wm_opacity=90)
        self.assertEqual(stamped.size, im.size)

        p4x6 = compose_passport_sheet(im, sheet_size="4x6", photo_preset="35x45mm", copies=8)
        self.assertEqual(p4x6.size, (1800, 1200))
        pa4 = compose_passport_sheet(im, sheet_size="a4", photo_preset="2x2in", copies=12)
        self.assertEqual(pa4.size, (2480, 3508))

        saver2 = compose_paper_saver_sheet([im, im], copies_per_page=2, orientation="portrait")
        self.assertEqual(saver2.size, (1240, 1754))
        saver4 = compose_paper_saver_sheet([im, im, im, im], copies_per_page=4, orientation="landscape")
        self.assertEqual(saver4.size, (1754, 1240))

        id_sheet = compose_smart_id_card_stick(im, im, layout="id_a4_vertical", add_border=True)
        self.assertEqual(id_sheet.size, (2480, 3508))

    def test_pdf_maker_split_extract_and_lock_unlock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            imgs = []
            for i in range(4):
                p = tp / f"page_{i+1}.png"
                _sample_img(p, 900, 1200, (245 - i * 10, 248, 255))
                imgs.append(str(p))

            merged = build_merged_pdf(
                imgs,
                rotations=[0, 90, 0, 180],
                target_kb=120,
                add_page_numbers=True,
                margin_px=24,
            )
            self.assertEqual(merged.file_format, "PDF")
            self.assertLessEqual(merged.size_bytes, 120 * 1024)

            merged_pdf = tp / "merged.pdf"
            merged_pdf.write_bytes(merged.data)
            self.assertEqual(get_pdf_page_count(str(merged_pdf)), 4)

            split_out = tp / "split_2_3.pdf"
            split_pdf_pages(str(merged_pdf), 2, 3, str(split_out))
            self.assertEqual(get_pdf_page_count(str(split_out)), 2)

            extracted = extract_pdf_pages_as_images(str(merged_pdf), [1, 4], str(tp / "ext"), fmt="JPEG")
            self.assertEqual(len(extracted), 2)

            locked = tp / "locked.pdf"
            lock_pdf(str(split_out), "pass123", "owner123", str(locked))
            self.assertTrue(locked.is_file())

            with self.assertRaises(ValueError):
                unlock_pdf(str(locked), "wrong_pass", str(tp / "fail.pdf"))

            unlocked = tp / "unlocked.pdf"
            unlock_pdf(str(locked), "pass123", str(unlocked))
            self.assertEqual(get_pdf_page_count(str(unlocked)), 2)

    def test_qr_wifi_server_and_vault_ops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            mat = encode_qr_matrix("http://192.168.1.10:9000/?t=test123")
            self.assertEqual(len(mat), len(mat[0]))

            cust = {"customer_code": "CUST-TEST99", "name": "Ravi Kumar", "phone": "9876543210", "email": "ravi@ex.com", "address": "Patna"}
            card = render_qr_id_card(cust)
            self.assertEqual(card.size, (1050, 640))
            card_pdf = tp / "id_card.pdf"
            save_qr_id_card_pdf(card, str(card_pdf))
            self.assertTrue(card_pdf.is_file())

            received: list[str] = []
            srv = WifiUploadServer(str(tp / "wifi_stage"), on_files_received=received.extend)
            srv.start()
            try:
                with urllib.request.urlopen(srv.url, timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                boundary = b"----TestBoundary77"
                body = (
                    b"--" + boundary + b"\r\n"
                    b'Content-Disposition: form-data; name="files"; filename="phone_doc.png"\r\n'
                    b"Content-Type: image/png\r\n\r\n"
                    b"\x89PNG\r\n\x1a\nFAKEPNGDATA\r\n"
                    b"--" + boundary + b"--\r\n"
                )
                req = urllib.request.Request(
                    f"http://{srv.host}:{srv.port}/upload?t={srv.token}",
                    data=body,
                    method="POST",
                    headers={"Content-Type": f"multipart/form-data; boundary={boundary.decode()}"},
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertEqual(len(received), 1)
                self.assertTrue(Path(received[0]).is_file())
            finally:
                srv.stop()

            # PIN hash/verify, Backup/Restore, CSV, Receipt, Hot Folder
            pin_h = hash_pin("2580")
            self.assertTrue(verify_pin("2580", pin_h))
            self.assertFalse(verify_pin("1111", pin_h))

            db = Database(tp / "db_src")
            c = db.create_customer("Ramesh", phone="9000011111")
            db.create_task(c["id"], "Income Cert", fee_amount=150.0, due_date="2026-12-20")
            db.add_payment(c["id"], amount=50.0, mode="Cash")
            f1 = tp / "doc1.png"
            _sample_img(f1)
            doc = db.create_document(c["id"], "Aadhaar", "Aadhaar Card", "", "doc1.png", "PNG", f1.stat().st_size, 800, 520)
            vp = finalize_initial_vault_file(db.vault_dir, c["customer_code"], doc["id"], f1, "doc1.png")
            with db._connect() as conn:
                conn.execute("UPDATE document_versions SET file_path=? WHERE document_id=? AND version_num=1", (str(vp), doc["id"]))

            bk_zip, count = create_full_backup_zip(db.data_dir, str(tp / "backup.zip"))
            self.assertGreaterEqual(count, 2)
            restore_dir = tp / "db_restored"
            manifest = restore_full_backup_zip(bk_zip, restore_dir)
            self.assertGreaterEqual(manifest["counts"]["customers"], 1)

            cust_zip, zc = export_customer_zip(c, db.list_customer_documents(c["id"]), str(tp / "cust.zip"))
            self.assertEqual(zc, 1)
            self.assertTrue(Path(cust_zip).is_file())

            csvs = export_csv_report(db, str(tp / "csv_out"))
            self.assertEqual(len(csvs), 3)

            tasks = db.list_customer_tasks(c["id"])
            pays = db.list_customer_payments(c["id"])
            fin = db.get_financial_summary(c["id"])
            self.assertIn("Ramesh", build_receipt_text(c, tasks, pays, fin))
            rec_pdf = render_receipt_pdf(c, tasks, pays, fin, str(tp / "receipt.pdf"))
            self.assertTrue(Path(rec_pdf).is_file())

            hot_dir = tp / "hot"
            hot_dir.mkdir()
            known: dict[str, float] = {}
            _sample_img(hot_dir / "scan1.png")
            found = scan_new_hot_files(str(hot_dir), known)
            self.assertEqual(len(found), 1)
            self.assertEqual(scan_new_hot_files(str(hot_dir), known), [])

    def test_offscreen_all_new_dialogs_and_studio_tabs(self) -> None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from main import CustomerDeskWindow
        from ui_dashboard_tools import (
            BackupRestoreDialog,
            CsvExportDialog,
            HotFolderDialog,
            PinLockDialog,
            PinSetupDialog,
            ReportsChartsDialog,
            UdhaarListDialog,
        )
        from ui_doc_studio import DocStudioDialog
        from ui_doc_tools_dialogs import PdfMakerDialog, PdfToolkitDialog, TrashRestoreDialog, WifiQrUploadDialog
        from ui_documents_dialog import CustomerDocumentsDialog
        from ui_profile_dialog import CustomerProfileDialog, QrIdCardDialog
        from ui_theme import STUDIO_QSS

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STUDIO_QSS)
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            db = Database(tp / "data")
            c1 = db.create_customer("Sunita Devi", phone="9876500001", email="sunita@ex.com")
            db.create_task(c1["id"], "PAN Apply", fee_amount=250.0, due_date="2026-12-20", portal_name="NSDL", ref_number="REF123")
            f1 = tp / "card.png"
            _sample_img(f1)
            d1 = db.create_document(c1["id"], "Aadhaar Front", "Aadhaar Card", "", "card.png", "PNG", f1.stat().st_size, 800, 520)
            vp = finalize_initial_vault_file(db.vault_dir, c1["customer_code"], d1["id"], f1, "card.png")
            with db._connect() as conn:
                conn.execute("UPDATE document_versions SET file_path=? WHERE document_id=? AND version_num=1", (str(vp), d1["id"]))

            win = CustomerDeskWindow(db)
            win.toggle_theme()
            self.assertEqual(db.get_setting("theme_mode"), "light")
            win.toggle_theme()
            self.assertEqual(db.get_setting("theme_mode"), "dark")

            for dlg in (
                UdhaarListDialog(db, on_open_profile=lambda _id: None, parent=win),
                ReportsChartsDialog(db, parent=win),
                HotFolderDialog(db, on_assign_file=lambda _p: None, watcher=win.hot_watcher, parent=win),
                BackupRestoreDialog(db, parent=win),
                CsvExportDialog(db, parent=win),
                PinSetupDialog(db, parent=win),
            ):
                dlg.show()
                dlg.close()

            db.set_setting("pin_hash", hash_pin("4321"))
            lock = PinLockDialog(db, parent=win)
            lock.ed_pin.setText("4321")
            lock.attempt_unlock()
            self.assertEqual(lock.result(), 1)

            prof = CustomerProfileDialog(db, c1["id"], parent=win)
            prof.show()
            prof.btn_copy_toggle.setChecked(True)
            self.assertTrue(prof.copy_chips_box.isVisible())
            qr_dlg = QrIdCardDialog(c1, parent=prof)
            qr_dlg.close()

            docs_dlg = CustomerDocumentsDialog(db, c1["id"], parent=prof)
            pdf_maker = PdfMakerDialog(db, c1, parent=docs_dlg)
            pdf_tk = PdfToolkitDialog(db, c1, parent=docs_dlg)
            wifi_dlg = WifiQrUploadDialog(db, c1, parent=docs_dlg)
            trash_dlg = TrashRestoreDialog(db, c1["id"], parent=docs_dlg)
            for d in (pdf_maker, pdf_tk, wifi_dlg, trash_dlg, docs_dlg):
                d.close()

            studio = DocStudioDialog(db, c1, d1["id"], lambda _p: None, lambda _p: None, parent=prof)
            studio.btn_corners_mode.setChecked(True)
            studio._apply_perspective_straighten()
            studio.cb_enh_mode.setCurrentIndex(1)
            studio.ed_wm_text.setText("VERIFIED")
            studio._preview_single_pipeline()
            studio.right_tabs.setCurrentIndex(1)
            studio.grp_stick.setChecked(True)
            idx_pass = studio.cb_sheet_mode.findData("passport")
            studio.cb_sheet_mode.setCurrentIndex(idx_pass)
            studio._preview_stick_on_canvas()
            self.assertIsNotNone(studio.stuck_preview_image)
            studio.close()

            prof.close()
            win.close()
        app.quit()

    def test_windows_cross_platform_paths_and_fallbacks(self) -> None:
        import shutil
        import db as db_mod
        import doc_engine as de_mod
        import pdf_toolkit_engine as pte_mod
        import ui_widgets as uw_mod

        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            # Windows LOCALAPPDATA path resolution
            with patch.object(db_mod.sys, "platform", "win32"), patch.dict(
                os.environ, {"LOCALAPPDATA": str(tp / "LocalApp")}, clear=False
            ):
                os.environ.pop("CUSTOMER_DESK_DATA", None)
                wdb = Database()
                self.assertEqual(wdb.data_dir, tp / "LocalApp" / "CustomerDesk")
                self.assertTrue(wdb.db_path.is_file())

            # _find_gs_exe picks up gswin64c on Windows
            with patch.object(shutil, "which", side_effect=lambda n: "C:\\gs\\gswin64c.exe" if n == "gswin64c" else None):
                self.assertEqual(de_mod._find_gs_exe(), "C:\\gs\\gswin64c.exe")
                self.assertEqual(pte_mod._find_gs_exe(), "C:\\gs\\gswin64c.exe")

            # open_file_native dispatches to os.startfile on win32
            sample = tp / "demo.txt"
            sample.write_text("ok", encoding="utf-8")
            with patch.object(uw_mod.sys, "platform", "win32"), patch.object(
                uw_mod.os, "startfile", create=True
            ) as mock_start:
                uw_mod.open_file_native(str(sample))
                mock_start.assert_called_once_with(str(sample))


if __name__ == "__main__":
    unittest.main()
