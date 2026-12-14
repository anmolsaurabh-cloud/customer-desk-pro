"""Unit & integration tests for Customer Desk v2 (Dashboard, Calendar, Multi-Date Payments, Stick Front+Back, UI)."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

from db import Database  # noqa: E402
from doc_engine import (  # noqa: E402
    TransformOptions,
    detect_format,
    finalize_initial_vault_file,
    inspect_dimensions,
    load_editable_image,
    save_new_version_file,
    stick_two_documents,
    transform_document,
)


def _make_sample_image(path: Path, w: int = 1200, h: int = 800, color=(235, 242, 250)) -> None:
    im = Image.new("RGB", (w, h), color)
    draw = ImageDraw.Draw(im)
    for x in range(0, w, 40):
        draw.line([(x, 0), (x, h)], fill=(40 + (x % 180), 90, 170), width=4)
    for y in range(0, h, 40):
        draw.line([(0, y), (w, y)], fill=(180, 60 + (y % 150), 90), width=3)
    draw.rectangle([120, 100, w - 120, h - 100], outline=(10, 20, 30), width=10)
    im.save(path, format="PNG")


class CustomerDeskV2Tests(unittest.TestCase):
    def test_dashboard_calendar_multidate_payments_discount_and_running_due(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(tmp)
            c1 = db.create_customer("Rahul Sharma", phone="9876543210", email="rahul@example.com")
            c2 = db.create_customer("Priya Verma", phone="9123456780")
            self.assertRegex(c1["customer_code"], r"^CUST-[A-Z0-9]{6}$")
            self.assertRegex(c2["customer_code"], r"^CUST-[A-Z0-9]{6}$")
            self.assertNotEqual(c1["customer_code"], c2["customer_code"])

            t1 = db.create_task(
                c1["id"],
                "PAN Card Correction",
                category="PAN / Aadhaar Service",
                status="Pending",
                fee_amount=300.0,
                discount_amount=20.0,
                due_date="2026-12-14",
            )
            t2 = db.create_task(
                c2["id"],
                "Income Certificate",
                status="Completed",
                fee_amount=150.0,
                due_date="2026-12-15",
            )

            # Multi-date payments with per-payment discount
            db.add_payment(c1["id"], amount=100.0, discount=0.0, mode="Cash", task_id=t1["id"], paid_date="2026-12-10")
            db.add_payment(c1["id"], amount=80.0, discount=20.0, mode="UPI", task_id=t1["id"], paid_date="2026-12-14")

            fin = db.get_financial_summary(c1["id"])
            # Gross 300 - (20 task disc + 20 pay disc) = 260 net; paid 180 => due 80
            self.assertEqual(fin["total_fee"], 300.0)
            self.assertEqual(fin["total_discount"], 40.0)
            self.assertEqual(fin["net_payable"], 260.0)
            self.assertEqual(fin["total_paid"], 180.0)
            self.assertEqual(fin["balance_due"], 80.0)

            pays = db.list_customer_payments(c1["id"])
            self.assertEqual(len(pays), 2)
            # Newest first: 2026-12-14 running_due = 80; 2026-12-10 running_due = 180
            self.assertEqual(pays[0]["running_due"], 80.0)
            self.assertEqual(pays[1]["running_due"], 180.0)

            # Dashboard stats & Calendar checks
            stats = db.get_dashboard_stats()
            self.assertEqual(stats["customers"], 2)
            self.assertEqual(stats["due_tasks"], 1)
            self.assertEqual(stats["done_tasks"], 1)
            self.assertEqual(stats["total_paid"], 180.0)
            self.assertEqual(stats["total_due"], 230.0)  # 80 (c1) + 150 (c2)

            cal = db.get_calendar_events_map()
            self.assertEqual(cal["2026-12-14"]["due_tasks"], 1)
            self.assertEqual(cal["2026-12-14"]["payments"], 1)
            day14 = db.get_day_activity("2026-12-14")
            self.assertEqual(len(day14["tasks"]), 1)
            self.assertEqual(len(day14["payments"]), 1)

            # Expiring within 3 days filter (ref_date = 2026-12-14)
            db.create_task(c2["id"], "Due in 2 days", status="Pending", due_date="2026-12-16")
            db.create_task(c2["id"], "Due in 5 days", status="Pending", due_date="2026-12-19")
            exp3 = db.get_expiring_tasks(days_ahead=3, ref_date="2026-12-14")
            titles = [x["title"] for x in exp3]
            self.assertEqual(titles, ["PAN Card Correction", "Due in 2 days"])
            self.assertEqual(exp3[0]["days_left"], 0)
            self.assertEqual(exp3[1]["days_left"], 2)

    def test_document_stick_front_back_and_versioning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db = Database(tmp_path / "data")
            cust = db.create_customer("Amit Kumar")

            front_png = tmp_path / "aadhaar_front.png"
            back_png = tmp_path / "aadhaar_back.png"
            _make_sample_image(front_png, 1000, 640, (245, 248, 255))
            _make_sample_image(back_png, 1000, 640, (255, 245, 240))

            w, h = inspect_dimensions(front_png)
            doc = db.create_document(cust["id"], "Aadhaar Front", "Aadhaar Card", "", front_png.name, "PNG", front_png.stat().st_size, w, h)
            v1_path = finalize_initial_vault_file(db.vault_dir, cust["customer_code"], doc["id"], front_png, front_png.name)
            with db._connect() as conn:
                conn.execute("UPDATE document_versions SET file_path = ? WHERE document_id = ? AND version_num = 1", (str(v1_path), doc["id"]))

            db.update_document_metadata(doc["id"], "Aadhaar Card Combined", "Aadhaar Card", "Front & Back")

            front_im = load_editable_image(v1_path)
            composed, res_pdf = stick_two_documents(
                front_im=front_im,
                back_path=back_png,
                back_rotate_deg=0,
                layout="a4_vertical",
                output_format="PDF",
                target_kb=80,
            )
            self.assertEqual((composed.width, composed.height), (1240, 1754))
            self.assertEqual(res_pdf.file_format, "PDF")
            self.assertLessEqual(res_pdf.size_bytes, 80 * 1024)

            v2_path = save_new_version_file(db.vault_dir, cust["customer_code"], doc["id"], 2, "Aadhaar Card Combined", res_pdf)
            db.add_document_version(doc["id"], str(v2_path), v2_path.name, res_pdf.file_format, res_pdf.size_bytes, res_pdf.width, res_pdf.height, res_pdf.summary)
            doc_after = db.get_document(doc["id"])
            self.assertEqual(doc_after["title"], "Aadhaar Card Combined")
            self.assertEqual(doc_after["current_version"], 2)
            self.assertTrue(v1_path.is_file() and v2_path.is_file())

    def test_offscreen_dashboard_privacy_profile_versions_and_stick_studio(self) -> None:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QMessageBox
        from main import CustomerDeskWindow
        from ui_doc_preview import DocumentPreviewDialog
        from ui_doc_studio import DocStudioDialog
        from ui_profile_dialog import (
            CustomerDocumentsDialog,
            CustomerHistoryDialog,
            CustomerPaymentsDialog,
            CustomerProfileDialog,
            CustomerTasksDialog,
        )
        from ui_theme import STUDIO_QSS

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STUDIO_QSS)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db = Database(tmp_path / "data")
            cust = db.create_customer("Sita Devi", phone="9988776655", email="sita@example.com", address="Patna, Bihar")
            today_dt = datetime.now().date()
            d_tomorrow = (today_dt + timedelta(days=1)).strftime("%Y-%m-%d")
            d_later = (today_dt + timedelta(days=6)).strftime("%Y-%m-%d")
            db.create_task(cust["id"], "PAN Correction", status="Pending", fee_amount=200.0, due_date=d_tomorrow)
            db.create_task(cust["id"], "Later Task", status="Pending", fee_amount=100.0, due_date=d_later)
            db.add_payment(cust["id"], amount=50.0, discount=0.0, mode="Cash", paid_date=today_dt.strftime("%Y-%m-%d"))

            f1 = tmp_path / "front.png"
            f2 = tmp_path / "back.png"
            _make_sample_image(f1, 700, 450)
            _make_sample_image(f2, 700, 450)

            d1 = db.create_document(cust["id"], "Aadhaar Front", "Aadhaar Card", "", f1.name, "PNG", f1.stat().st_size, 700, 450)
            p1 = finalize_initial_vault_file(db.vault_dir, cust["customer_code"], d1["id"], f1, f1.name)
            d2 = db.create_document(cust["id"], "Aadhaar Back", "Aadhaar Card", "", f2.name, "PNG", f2.stat().st_size, 700, 450)
            p2 = finalize_initial_vault_file(db.vault_dir, cust["customer_code"], d2["id"], f2, f2.name)
            with db._connect() as conn:
                conn.execute("UPDATE document_versions SET file_path = ? WHERE document_id = ? AND version_num = 1", (str(p1), d1["id"]))
                conn.execute("UPDATE document_versions SET file_path = ? WHERE document_id = ? AND version_num = 1", (str(p2), d2["id"]))

            win = CustomerDeskWindow(db)
            win.show()

            # Dashboard shows Total Pending Tasks, date-wise pending counts, and 3-day expiring menu
            self.assertEqual(win.d_val_due_t.text(), "2")
            self.assertEqual(win.tbl_date_counts.rowCount(), 2)
            self.assertEqual(win.lst_expiring_3d.count(), 1)
            self.assertIn("PAN Correction", win.lst_expiring_3d.item(0).text())

            # Typing in Search reveals instant clickable popup; clicking or pressing Enter opens ID Card Popup
            opened_ids: list[int] = []
            with patch.object(win, "open_customer_profile", side_effect=opened_ids.append):
                win.ed_search.setText("Sita")
                self.assertTrue(win.search_popup.isVisible())
                win._on_search_popup_clicked(win.search_popup.item(0))
                win.ed_search.setText(cust["customer_code"])
                win._on_search_enter()
            self.assertEqual(opened_ids, [cust["id"], cust["id"]])

            # Compact ID Card Popup: Circle Photo -> Randomized ID -> Contact -> 4 dedicated buttons
            prof = CustomerProfileDialog(db, cust["id"], parent=win)
            self.assertLessEqual(prof.width(), 560)
            self.assertFalse(prof.p_photo.pixmap().isNull())
            self.assertEqual(prof.p_code.text(), f"ID: {cust['customer_code']}")
            self.assertEqual(prof.p_name.text(), "Sita Devi")
            self.assertIn("9988776655", prof.p_contact.text())
            self.assertIn("Patna, Bihar", prof.p_addr.text())

            # Rename + Save as New Version inside DocStudioDialog
            studio = DocStudioDialog(db, cust, d1["id"], lambda _p: None, lambda _p: None, start_stick_mode=False, parent=prof)
            studio.ed_save_name.setText("Aadhaar_Front_Renamed")
            studio.cb_format.setCurrentText("JPEG")
            studio.sp_target_kb.setValue(40)
            with patch.object(QMessageBox, "information"):
                studio._save_new_version()
            doc_updated = db.get_document(d1["id"])
            self.assertEqual(doc_updated["current_version"], 2)
            self.assertIn("v2_Aadhaar_Front_Renamed", doc_updated["versions"][0]["original_name"])

            # Stick Studio: Swap & Horizontal layout
            studio.grp_stick.setChecked(True)
            before_p1, before_p2 = studio.cb_doc1.currentData(), studio.cb_doc2.currentData()
            studio.chk_fh1.setChecked(True)
            studio._swap_stick_docs()
            self.assertEqual(studio.cb_doc1.currentData(), before_p2)
            self.assertEqual(studio.cb_doc2.currentData(), before_p1)
            self.assertTrue(studio.chk_fh2.isChecked())
            idx_horiz = studio.cb_stick_layout.findData("a4_horizontal")
            studio.cb_stick_layout.setCurrentIndex(idx_horiz)
            studio._preview_stick_on_canvas()
            self.assertEqual((studio.stuck_preview_image.width, studio.stuck_preview_image.height), (1754, 1240))
            studio.close()

            # Dedicated Documents Popup + Versions + Copy Path + Built-in Preview Menu
            docs_dlg = CustomerDocumentsDialog(db, cust["id"], parent=prof)
            for r in range(docs_dlg.tbl_docs.rowCount()):
                if docs_dlg.tbl_docs.item(r, 0).data(Qt.ItemDataRole.UserRole) == d1["id"]:
                    docs_dlg.tbl_docs.selectRow(r)
                    break
            self.assertEqual(docs_dlg.tbl_versions.rowCount(), 2)
            self.assertEqual(docs_dlg.tbl_versions.item(0, 0).text(), "v2")
            self.assertEqual(docs_dlg.tbl_versions.item(1, 0).text(), "v1")
            docs_dlg._copy_path(str(p1))
            self.assertEqual(app.clipboard().text(), str(p1))

            prev_dlg = DocumentPreviewDialog(str(p1), title="Aadhaar Front", version_label="v1", parent=docs_dlg)
            self.assertFalse(prev_dlg.lbl_img.pixmap().isNull())
            prev_dlg._adjust_zoom(1.25)
            prev_dlg._rotate_preview()
            prev_dlg.close()
            docs_dlg.close()

            # Dedicated Tasks, History, Payment History popups
            tasks_dlg = CustomerTasksDialog(db, cust["id"], parent=prof)
            self.assertEqual(tasks_dlg.tbl_tasks.rowCount(), 2)
            tasks_dlg.close()

            hist_dlg = CustomerHistoryDialog(db, cust["id"], parent=prof)
            self.assertGreater(hist_dlg.tbl_history.rowCount(), 0)
            hist_dlg.close()

            pay_dlg = CustomerPaymentsDialog(db, cust["id"], parent=prof)
            self.assertEqual(pay_dlg.tbl_payments.rowCount(), 1)
            pay_dlg.close()

            prof.close()
            win.close()
        app.quit()


if __name__ == "__main__":
    unittest.main()
