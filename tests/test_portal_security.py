"""Comprehensive security, crypto, RBAC, UI, and desktop hardening tests for Customer Desk Pro v3.0."""

from __future__ import annotations

import base64
import contextlib
import gc
import importlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
APP_DIR = ROOT_DIR / "app"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _tiny_png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (24, 24), (16, 120, 210)).save(buf, format="PNG")
    return buf.getvalue()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PortalHttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(_NoRedirect)

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict | None = None,
        token: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict, dict[str, str]]:
        hdrs = dict(headers or {})
        data: bytes | None = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, method=method, headers=hdrs)
        try:
            with self.opener.open(req, timeout=10) as resp:
                raw = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except Exception:
                    parsed = {"_raw": raw.decode("utf-8", errors="replace")}
                return resp.status, parsed, resp_headers
        except urllib.error.HTTPError as err:
            try:
                raw = err.read()
                resp_headers = {k.lower(): v for k, v in err.headers.items()}
                code = err.code
            finally:
                err.close()
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                parsed = {"_raw": raw.decode("utf-8", errors="replace")}
            return code, parsed, resp_headers


class CryptoAndDesktopHardeningTests(unittest.TestCase):
    def test_aes256_gcm_cdp2_tamper_and_v1_compat(self) -> None:
        from portal import crypto_vault

        info = crypto_vault.encryption_backend_info()
        self.assertEqual(info["key_bits"], 256)
        self.assertEqual(info["cipher"], "AES-256-GCM")
        self.assertEqual(info["format"], "CDP2")

        secret = "test-master-secret-256-bit-key-material"
        plain = b"Sensitive customer Aadhaar & PAN payload\x00\x01\x02"
        blob = crypto_vault.encrypt_bytes(plain, secret, aad=b"doc:DOC-1")
        self.assertTrue(blob.startswith(b"CDP2"))
        self.assertTrue(crypto_vault.is_encrypted_blob(blob))
        self.assertEqual(crypto_vault.decrypt_bytes(blob, secret, aad=b"doc:DOC-1"), plain)

        with self.assertRaises(ValueError):
            crypto_vault.decrypt_bytes(blob, secret, aad=b"doc:WRONG")

        tampered = bytearray(blob)
        tampered[-1] ^= 0x55
        with self.assertRaises(ValueError):
            crypto_vault.decrypt_bytes(bytes(tampered), secret, aad=b"doc:DOC-1")

        # Legacy CDP1 backward compatibility
        legacy_blob = crypto_vault._encrypt_v1(plain, secret)
        self.assertTrue(legacy_blob.startswith(b"CDP1"))
        self.assertEqual(crypto_vault.decrypt_bytes(legacy_blob, secret), plain)

    def test_desktop_disk_cache_encrypted_at_rest(self) -> None:
        from net_client import DesktopDiskCache

        with tempfile.TemporaryDirectory() as tmp:
            cache = DesktopDiskCache(root=Path(tmp))
            secret_payload = {"full_name": "Secret User", "phone": "+91-9999988888"}
            cache.save_json("cust_secret", secret_payload)

            cache_files = list((Path(tmp) / "meta").glob("*.json"))
            self.assertEqual(len(cache_files), 1)
            raw = cache_files[0].read_bytes()
            self.assertTrue(raw.startswith(b"CDPC2"))
            self.assertNotIn(b"9999988888", raw)
            self.assertEqual(cache.load_json("cust_secret"), secret_payload)

            blob_secret = b"Top-secret binary PDF bytes"
            cache.put_bytes("doc_1", blob_secret)
            raw_blob = (Path(tmp) / "blobs" / "doc_1").read_bytes()
            self.assertTrue(raw_blob.startswith(b"CDPC2"))
            self.assertNotIn(b"Top-secret", raw_blob)
            self.assertEqual(cache.get_bytes("doc_1"), blob_secret)

    def test_updater_zip_slip_blocked(self) -> None:
        import updater

        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "evil.zip"
            out_dir = Path(tmp) / "extract"
            out_dir.mkdir()
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("../../escaped.txt", "pwned")
            with self.assertRaises(ValueError):
                updater._extract_archive(zpath, out_dir)
            self.assertFalse((Path(tmp) / "escaped.txt").exists())

    def test_csv_formula_injection_escaped(self) -> None:
        import vault_ops_engine

        self.assertEqual(vault_ops_engine._safe_csv_cell("=CMD()"), "'=CMD()")
        self.assertEqual(vault_ops_engine._safe_csv_cell("+1+1"), "'+1+1")
        self.assertEqual(vault_ops_engine._safe_csv_cell("-2+3"), "'-2+3")
        self.assertEqual(vault_ops_engine._safe_csv_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(vault_ops_engine._safe_csv_cell("normal text"), "normal text")


class PortalEndToEndSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.data_dir = Path(cls._tmp.name)
        cls._old_env = {k: os.environ.get(k) for k in (
            "PORTAL_DATA_DIR",
            "PORTAL_ALLOW_PUBLIC_REGISTER",
            "PORTAL_QUIET",
            "PORTAL_VAULT_KEY",
            "PORTAL_SECRET_KEY",
        )}
        os.environ["PORTAL_DATA_DIR"] = str(cls.data_dir)
        os.environ["PORTAL_ALLOW_PUBLIC_REGISTER"] = "0"
        os.environ["PORTAL_QUIET"] = "1"
        os.environ["PORTAL_VAULT_KEY"] = "unit-test-256-bit-vault-master-key-xyz"
        os.environ["PORTAL_SECRET_KEY"] = "unit-test-256-bit-session-hmac-secret"

        if "portal.server" in sys.modules:
            cls.server_mod = importlib.reload(sys.modules["portal.server"])
        else:
            cls.server_mod = importlib.import_module("portal.server")

        cls.server_mod.PORTAL_DB.ensure_default_admins()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), cls.server_mod.PortalHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.http = PortalHttpClient(cls.base_url)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        try:
            cls.server_mod.HYBRID_STORAGE._executor.shutdown(wait=True)
        except Exception:
            pass
        for k, v in cls._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        gc.collect()
        cls._tmp.cleanup()

    def test_01_security_headers_csp_and_public_register_disabled(self) -> None:
        code, data, hdrs = self.http.request("GET", "/api/auth/config")
        self.assertEqual(code, 200)
        self.assertFalse(data["public_register_enabled"])
        self.assertEqual(data["encryption"]["key_bits"], 256)
        self.assertIn("script-src 'self'", hdrs.get("content-security-policy", ""))
        self.assertIn(hdrs.get("x-frame-options"), ("DENY", "SAMEORIGIN"))

        code, _, _ = self.http.request(
            "POST",
            "/api/auth/register",
            json_body={"user_id": "CUST-HACK", "full_name": "Hack", "password": "Password1"},
        )
        self.assertEqual(code, 403)

    def test_02_rbac_subcategories_categories_profile_username_and_encryption(self) -> None:
        # Login ADMIN-1 (support) & ADMIN-2 (owner)
        code, a1_login, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-1", "password": "admin1234"})
        self.assertEqual(code, 200)
        a1_tok = a1_login["token"]

        code, a2_login, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-2", "password": "admin2345"})
        self.assertEqual(code, 200)
        self.assertTrue(a2_login["requires_password2"])
        preauth_tok = a2_login["preauth_token"]

        # Verify P2 for ADMIN-2
        code, p2_res, _ = self.http.request(
            "POST",
            "/api/admin/verify-p2",
            json_body={"preauth_token": preauth_tok, "password2": "master2026"},
        )
        self.assertEqual(code, 200)
        a2_tok = p2_res["token"]

        # Security warnings should warn about default passwords & recovery codes initially
        code, sec_status, _ = self.http.request("GET", "/api/admin/security-status", token=a2_tok)
        self.assertEqual(code, 200)
        self.assertTrue(len(sec_status["warnings"]) >= 3)

        # Create customer via ADMIN-2
        code, cust_res, _ = self.http.request(
            "POST",
            "/api/admin/customers",
            token=a2_tok,
            json_body={
                "user_id": "CUST-3001",
                "full_name": "Rohan Verma",
                "phone": "+91-9876543210",
                "email": "rohan.secret@example.com",
                "address": "42 MG Road, Lucknow",
                "dob": "1996-05-14",
                "blood_group": "O+",
                "password": "RohanPass123",
            },
        )
        self.assertEqual(code, 201)
        cust_id = cust_res["customer"]["id"]

        # Raw SQLite inspection: confirm PII fields are encrypted in DB (no plaintext leak!)
        with contextlib.closing(sqlite3.connect(self.data_dir / "portal.db")) as conn:
            row = conn.execute(
                "SELECT phone, email, address, dob, blood_group FROM customers WHERE id = ?",
                (cust_id,),
            ).fetchone()
            for col in row:
                self.assertTrue(str(col).startswith("enc:CDP2:"), f"Unencrypted PII column found: {col!r}")
            self.assertNotIn("9876543210", row[0])
            self.assertNotIn("rohan.secret", row[1])
            self.assertNotIn("Lucknow", row[2])

        # Customer login
        code, c_login, _ = self.http.request("POST", "/api/auth/login", json_body={"user_id": "CUST-3001", "password": "RohanPass123"})
        self.assertEqual(code, 200)
        c_tok = c_login["token"]

        # Upload PNG document as customer & confirm encrypted on disk (zero plaintext write)
        png_b64 = base64.b64encode(_tiny_png_bytes()).decode("ascii")
        code, up_res, _ = self.http.request(
            "POST",
            "/api/documents/upload",
            token=c_tok,
            json_body={
                "title": "Aadhaar Front",
                "category": "ID Proof",
                "sub_category": "Aadhaar",
                "filename": "aadhaar.png",
                "content_base64": png_b64,
            },
        )
        self.assertEqual(code, 201)
        stored_files = [p for p in (self.data_dir / "vault").rglob("*") if p.is_file()]
        self.assertEqual(len(stored_files), 1)
        on_disk = stored_files[0].read_bytes()
        self.assertTrue(on_disk.startswith(b"CDP2"), "Document on disk is NOT encrypted with CDP2!")

        # Customer CANNOT change user_id via /api/me/profile
        code, err_uid, _ = self.http.request(
            "PUT",
            "/api/me/profile",
            token=c_tok,
            json_body={"user_id": "CUST-HACKED", "full_name": "Rohan Verma"},
        )
        self.assertEqual(code, 403)

        # Customer CAN edit profile & add custom fields
        code, prof_ok, _ = self.http.request(
            "PUT",
            "/api/me/profile",
            token=c_tok,
            json_body={
                "full_name": "Rohan Verma Updated",
                "phone": "+91-9876543211",
                "address": "99 Gomti Nagar, Lucknow",
                "dob": "1996-05-14",
                "custom_fields": [{"key": "PAN Number", "value": "ABCDE1234F"}],
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(prof_ok["customer"]["custom_fields"][0]["key"], "PAN Number")

        # Customer CANNOT shadow protected constant fields ("Mobile", "Name", "DOB", "Address", "Photo")
        code, _, _ = self.http.request(
            "PUT",
            "/api/me/profile",
            token=c_tok,
            json_body={"custom_fields": [{"key": "Mobile", "value": "000"}]},
        )
        self.assertEqual(code, 400)

        # Every customer CAN add and delete their own categories (General protected)
        code, cat_add, _ = self.http.request("POST", "/api/me/categories", token=c_tok, json_body={"name": "Vehicle Docs"})
        self.assertEqual(code, 201)
        self.assertIn("Vehicle Docs", cat_add["categories"])
        code, cat_del_gen, _ = self.http.request("POST", "/api/me/categories/delete", token=c_tok, json_body={"name": "General"})
        self.assertEqual(code, 400)
        code, cat_del_ok, _ = self.http.request("POST", "/api/me/categories/delete", token=c_tok, json_body={"name": "Vehicle Docs"})
        self.assertEqual(code, 200)
        self.assertNotIn("Vehicle Docs", cat_del_ok["categories"])

        # Sub-categories: ONLY ADMIN-2 can add/delete unlimited sub-categories (403 for Customer and ADMIN-1!)
        code, _, _ = self.http.request("POST", "/api/admin/subcategories", token=c_tok, json_body={"category": "ID Proof", "name": "Passport"})
        self.assertEqual(code, 403)
        code, _, _ = self.http.request("POST", "/api/admin/subcategories", token=a1_tok, json_body={"category": "ID Proof", "name": "Passport"})
        self.assertEqual(code, 403)
        code, sub_add, _ = self.http.request(
            "POST",
            "/api/admin/subcategories",
            token=a2_tok,
            json_body={"category": "ID Proof", "names": ["Passport", "Voter ID", "Driving License"]},
        )
        self.assertEqual(code, 201)
        self.assertIn("Voter ID", sub_add["sub_categories"]["ID Proof"])
        code, _, _ = self.http.request("POST", "/api/admin/subcategories/delete", token=a1_tok, json_body={"category": "ID Proof", "name": "Voter ID"})
        self.assertEqual(code, 403)
        code, sub_del, _ = self.http.request("POST", "/api/admin/subcategories/delete", token=a2_tok, json_body={"category": "ID Proof", "name": "Voter ID"})
        self.assertEqual(code, 200)
        self.assertNotIn("Voter ID", sub_del["sub_categories"]["ID Proof"])

        # ONLY ADMIN-2 can change customer username (user_id); ADMIN-1 gets 403
        code, _, _ = self.http.request(
            "PUT",
            f"/api/admin/customers/{cust_id}",
            token=a1_tok,
            json_body={"user_id": "CUST-3002", "full_name": "Rohan Verma"},
        )
        self.assertEqual(code, 403)
        code, uid_ok, _ = self.http.request(
            "PUT",
            f"/api/admin/customers/{cust_id}",
            token=a2_tok,
            json_body={"user_id": "CUST-3002", "full_name": "Rohan Verma Updated"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(uid_ok["customer"]["user_id"], "CUST-3002")

        # SVG XSS photo rejected & MZ spoofed .pdf rejected
        svg_b64 = base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>").decode("ascii")
        code, _, _ = self.http.request(
            "POST",
            "/api/me/photo",
            token=c_tok,
            json_body={"photo_base64": f"data:image/svg+xml;base64,{svg_b64}"},
        )
        self.assertEqual(code, 400)

        code, _, _ = self.http.request(
            "POST",
            "/api/documents/upload",
            token=c_tok,
            json_body={
                "title": "Fake PDF",
                "category": "General",
                "filename": "payload.pdf",
                "content_base64": base64.b64encode(b"MZ\x90\x00not-a-pdf").decode("ascii"),
            },
        )
        self.assertEqual(code, 400)

        # Cross-origin cookie CSRF blocked
        code, _, _ = self.http.request(
            "POST",
            "/api/me/categories",
            json_body={"name": "CsrfCat"},
            headers={"Cookie": f"cdp_session={c_tok}", "Origin": "https://evil.example"},
        )
        self.assertEqual(code, 403)
        code, _, _ = self.http.request(
            "POST",
            "/api/me/categories",
            json_body={"name": "CsrfCat"},
            headers={"Cookie": f"cdp_session={c_tok}", "Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(code, 403)

        # Customer password change immediately revokes old token via token_version
        old_tok = c_tok
        code, pw_res, _ = self.http.request(
            "POST",
            "/api/me/password",
            token=old_tok,
            json_body={"current_password": "RohanPass123", "new_password": "RohanNewPass99"},
        )
        self.assertEqual(code, 200)
        new_tok = pw_res["token"]
        self.assertNotEqual(old_tok, new_tok)

        code, _, _ = self.http.request("GET", "/api/me", token=old_tok)
        self.assertEqual(code, 401)
        code, me_ok, _ = self.http.request("GET", "/api/me", token=new_tok)
        self.assertEqual(code, 200)
        self.assertTrue(me_ok["ok"])

        # Logout revokes JTI immediately
        code, _, _ = self.http.request("POST", "/api/auth/logout", token=new_tok, json_body={})
        self.assertEqual(code, 200)
        code, _, _ = self.http.request("GET", "/api/me", token=new_tok)
        self.assertEqual(code, 401)

        # Recovery code & admin secret rotation via ADMIN-2 clears security warnings
        code, _, _ = self.http.request(
            "POST",
            "/api/admin/manage-admins",
            token=a2_tok,
            json_body={
                "target_admin_id": "ADMIN-1",
                "new_password": "Admin1Strong!99",
                "new_recovery_code": "A1-PRIVATE-REC-9911",
            },
        )
        self.assertEqual(code, 200)
        code, _, _ = self.http.request(
            "POST",
            "/api/admin/manage-admins",
            token=a2_tok,
            json_body={
                "target_admin_id": "ADMIN-2",
                "new_password": "Admin2Strong!99",
                "new_password2": "Master2Strong!99",
                "new_recovery_code": "A2-PRIVATE-REC-8822",
            },
        )
        self.assertEqual(code, 200)

        # Re-login ADMIN-2 with rotated secrets and confirm zero warnings
        code, a2_new, _ = self.http.request(
            "POST", "/api/admin/login", json_body={"admin_id": "ADMIN-2", "password": "Admin2Strong!99"}
        )
        self.assertEqual(code, 200)
        code, a2_new_p2, _ = self.http.request(
            "POST",
            "/api/admin/verify-p2",
            json_body={"preauth_token": a2_new["preauth_token"], "password2": "Master2Strong!99"},
        )
        self.assertEqual(code, 200)
        code, clean_sec, _ = self.http.request("GET", "/api/admin/security-status", token=a2_new_p2["token"])
        self.assertEqual(code, 200)
        self.assertEqual(clean_sec["warnings"], [])

    def test_03_login_rate_limiter_blocks_brute_force(self) -> None:
        last_code = 0
        for _ in range(10):
            last_code, _, _ = self.http.request(
                "POST",
                "/api/auth/login",
                json_body={"user_id": "BRUTE-USER", "password": "WrongPassword1"},
            )
        self.assertEqual(last_code, 429)


class _InstantStubHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        body = b'{"ok":false,"error":"stub"}'
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET


class DesktopOffscreenQtTests(unittest.TestCase):
    def test_qt_windows_construct_cleanly(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        import ui_portal_login
        import ui_customer_window
        import ui_admin_window

        stub_srv = ThreadingHTTPServer(("127.0.0.1", 0), _InstantStubHandler)
        stub_port = stub_srv.server_address[1]
        threading.Thread(target=stub_srv.serve_forever, daemon=True).start()
        stub_url = f"http://127.0.0.1:{stub_port}"

        old_cd_data = os.environ.get("CUSTOMER_DESK_DATA")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            os.environ["CUSTOMER_DESK_DATA"] = tmp
            try:
                app = QApplication.instance() or QApplication([])
                dlg = ui_portal_login.PortalLoginDialog(default_url=stub_url)
                self.assertIsNotNone(dlg)
                dlg.close()

                cw = ui_customer_window.CustomerPortalWindow(
                    base_url=stub_url,
                    token="dummy-token",
                    customer={"id": 1, "user_id": "CUST-1", "full_name": "Test User", "categories": ["General"], "custom_fields": []},
                )
                self.assertIsNotNone(cw)

                aw = ui_admin_window.AdminPortalWindow(
                    base_url=stub_url,
                    token="dummy-token",
                    admin_info={"id": 2, "admin_id": "ADMIN-2", "role": "backup_admin", "is_owner": True},
                )
                self.assertIsNotNone(aw)

                for w in (cw, aw):
                    for th in list(getattr(w, "_bg_workers", [])):
                        th.wait(10000)
                    w.close()
                app.processEvents()
            finally:
                if old_cd_data is None:
                    os.environ.pop("CUSTOMER_DESK_DATA", None)
                else:
                    os.environ["CUSTOMER_DESK_DATA"] = old_cd_data
                stub_srv.shutdown()
                stub_srv.server_close()


if __name__ == "__main__":
    unittest.main()
