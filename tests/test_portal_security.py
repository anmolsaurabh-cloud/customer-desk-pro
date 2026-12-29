"""Comprehensive security, crypto, RBAC, UI, and desktop hardening tests for Customer Desk Pro v3.0."""

from __future__ import annotations

import base64
import contextlib
import gc
import importlib
import io
import json
import os
import socket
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

            # Tampered or unencrypted plaintext file must NEVER be accepted by authenticated cache
            (Path(tmp) / "meta" / "tampered.json").write_text('{"full_name":"Evil Plaintext"}', encoding="utf-8")
            self.assertIsNone(cache.load_json("tampered"))

            # HKDF purpose subkeys must differ from cache root key and across purposes
            k1 = cache.derive_subkey(b"cdp-sync-queue-v2")
            k2 = cache.derive_subkey(b"other-purpose")
            self.assertEqual(len(k1), 32)
            self.assertNotEqual(k1, k2)

    def test_https_enforced_and_encrypted_offline_sync_queue(self) -> None:
        from unittest import mock
        import net_client
        import local_sync_queue
        import updater

        # Remote non-HTTPS URLs must be rejected; HTTPS and loopback HTTP stay allowed
        with self.assertRaises(ValueError):
            net_client.validate_portal_url("http://customer-desk-pro.onrender.com")
        self.assertEqual(net_client.validate_portal_url("https://customer-desk-pro.onrender.com/"), "https://customer-desk-pro.onrender.com")
        self.assertEqual(net_client.validate_portal_url("http://127.0.0.1:8080/"), "http://127.0.0.1:8080")

        with self.assertRaises(ValueError):
            updater.download_file_with_progress("http://example.com/Setup.exe", Path("/tmp/nope.exe"))

        # DPAPI wrapper test on mocked Windows platform
        with mock.patch.object(net_client.sys, "platform", "win32"), mock.patch.object(
            net_client, "_dpapi_call", side_effect=lambda b, encrypt: b"ENC:" + b if encrypt else b[4:]
        ):
            raw_k = b"A" * 32
            sealed_txt = net_client.protect_local_key_bytes(raw_k)
            self.assertTrue(sealed_txt.startswith("CDP_DPAPI1:"))
            dec_k, upgrade = net_client.unprotect_local_key_text(sealed_txt)
            self.assertEqual(dec_k, raw_k)
            self.assertFalse(upgrade)

        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            db_path = tp / "offline_sync_queue.db"
            cache = net_client.DesktopDiskCache(root=tp / "cache")
            subkey = cache.derive_subkey(b"cdp-sync-queue-v2")

            # Legacy plaintext SQLite migration test -> scrubs all plaintext on init
            with contextlib.closing(sqlite3.connect(str(db_path))) as legacy_conn:
                with legacy_conn:
                    legacy_conn.execute(
                        "CREATE TABLE sync_queue (id INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT, endpoint TEXT, payload_json TEXT, status TEXT, attempts INTEGER, last_error TEXT, created_at REAL)"
                    )
                    legacy_conn.execute(
                        "INSERT INTO sync_queue (method, endpoint, payload_json, status, attempts, last_error, created_at) VALUES (?, ?, ?, 'pending', 0, '', 1.0)",
                        ("POST", "/api/me/categories", '{"name":"LegacyPlaintextSecret"}'),
                    )

            # Reserve an unreachable localhost port briefly by closing a socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            dead_port = sock.getsockname()[1]
            sock.close()

            q = local_sync_queue.LocalSyncQueue(
                db_path, f"http://127.0.0.1:{dead_port}", cipher_key=subkey, user_scope="cust:CUST-1"
            )
            self.assertEqual(q.pending_count(), 1)

            # Enqueue encrypted offline note & document upload via send_or_enqueue when server is unreachable
            r1 = q.send_or_enqueue(
                "POST",
                "/api/me/workspace-items",
                {"item_uid": "WS-TEST1", "kind": "note", "title": "Secret Offline Note", "body": "Private Bank PIN"},
                token="tok1",
                op_tag="workspace",
            )
            self.assertTrue(r1.get("queued_offline"))
            self.assertEqual(q.pending_count(), 2)

            # Scope isolation check: different user sees 0 pending items
            self.assertEqual(q.pending_count(user_scope="cust:CUST-999"), 0)

            # Verify zero plaintext in SQLite file bytes
            raw_db = db_path.read_bytes()
            self.assertNotIn(b"LegacyPlaintextSecret", raw_db)
            self.assertNotIn(b"Secret Offline Note", raw_db)
            self.assertNotIn(b"Private Bank PIN", raw_db)
            self.assertNotIn(b"/api/me/workspace-items", raw_db)

            with contextlib.closing(sqlite3.connect(str(db_path))) as check_conn:
                blobs = [r[0] for r in check_conn.execute("SELECT sealed_blob FROM sync_queue").fetchall()]
                self.assertEqual(len(blobs), 2)
                for b in blobs:
                    self.assertTrue(bytes(b).startswith(b"CDPSQ2"))

            # Now spin up a live local server and verify strict FIFO flush & cleanup
            received: list[tuple[str, str]] = []

            class _FlushHandler(BaseHTTPRequestHandler):
                def log_message(self, format, *args):
                    return

                def do_POST(self):
                    ln = int(self.headers.get("Content-Length") or 0)
                    body = json.loads((self.rfile.read(ln) if ln else b"{}").decode("utf-8"))
                    received.append((self.path, str(body.get("name") or body.get("title") or "")))
                    if self.path == "/api/fail-perm":
                        self.send_response(400)
                        out = json.dumps({"ok": False, "error": "Bad item"}).encode("utf-8")
                    else:
                        self.send_response(200)
                        out = json.dumps({"ok": True}).encode("utf-8")
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)

            srv = ThreadingHTTPServer(("127.0.0.1", 0), _FlushHandler)
            live_port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                # Re-bind URL using same encrypted SQLite & scope
                q_live = local_sync_queue.LocalSyncQueue(
                    db_path, f"http://127.0.0.1:{dead_port}", cipher_key=subkey, user_scope="cust:CUST-1"
                )
                # Point client to live port cleanly for flush verification
                q_live._client = net_client.KeepAliveHttpClient(f"http://127.0.0.1:{live_port}")
                q_live.enqueue("POST", "/api/fail-perm", {"title": "Bad"}, op_tag="test")
                res = q_live.flush_once("tok1")
                self.assertEqual(res["synced"], 2)
                self.assertEqual(res["failed"], 1)
                self.assertEqual(q_live.pending_count(), 0)
                self.assertEqual(q_live.failed_count(), 1)
                self.assertEqual(
                    received[:2],
                    [
                        ("/api/me/categories", "LegacyPlaintextSecret"),
                        ("/api/me/workspace-items", "Secret Offline Note"),
                    ],
                )
            finally:
                srv.shutdown()
                srv.server_close()

    def test_updater_zip_slip_blocked(self) -> None:
        import tarfile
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

            # apply_update_with_rollback must preserve portal/data and .venv while updating app files
            app_root = Path(tmp) / "app_root"
            (app_root / "app").mkdir(parents=True)
            (app_root / "app" / "main.py").write_text("v1", encoding="utf-8")
            (app_root / "portal" / "data").mkdir(parents=True)
            (app_root / "portal" / "data" / "portal.db").write_text("keep-db", encoding="utf-8")
            (app_root / ".venv").mkdir()
            (app_root / ".venv" / "marker.txt").write_text("keep-venv", encoding="utf-8")

            src_pkg = Path(tmp) / "pkg_src"
            (src_pkg / "app").mkdir(parents=True)
            (src_pkg / "app" / "main.py").write_text("v2", encoding="utf-8")
            tgz_path = Path(tmp) / "update.tar.gz"
            with tarfile.open(tgz_path, "w:gz") as tf:
                tf.add(src_pkg / "app", arcname="app")

            res = updater.apply_update_with_rollback(app_dir=app_root, archive_path=tgz_path)
            self.assertEqual(res.get("status"), "updated")
            self.assertEqual((app_root / "app" / "main.py").read_text(encoding="utf-8"), "v2")
            self.assertEqual((app_root / "portal" / "data" / "portal.db").read_text(encoding="utf-8"), "keep-db")
            self.assertEqual((app_root / ".venv" / "marker.txt").read_text(encoding="utf-8"), "keep-venv")

    def test_csv_formula_injection_escaped(self) -> None:
        import vault_ops_engine

        self.assertEqual(vault_ops_engine._safe_csv_cell("=CMD()"), "'=CMD()")
        self.assertEqual(vault_ops_engine._safe_csv_cell("+1+1"), "'+1+1")
        self.assertEqual(vault_ops_engine._safe_csv_cell("-2+3"), "'-2+3")
        self.assertEqual(vault_ops_engine._safe_csv_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(vault_ops_engine._safe_csv_cell("normal text"), "normal text")

    def test_ed25519_hotpatch_sign_verify_and_rollback(self) -> None:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        import hotpatch

        priv = Ed25519PrivateKey.generate()
        pub_hex = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()

        def make_zip(files: dict[str, str]) -> bytes:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                for k, v in files.items():
                    zf.writestr(k, v)
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "patches"
            z1 = make_zip({"ui_icons.py": "PATCH_VER = 1\n"})
            sig1 = priv.sign(z1)
            res1 = hotpatch.verify_and_install_hotpatch(z1, sig1, patch_version="4.0.1", public_key_hex=pub_hex, root_dir=root)
            self.assertTrue(res1["ok"])
            self.assertEqual((root / "current/code/ui_icons.py").read_text(), "PATCH_VER = 1\n")

            # Install second patch & verify rollback back to first
            z2 = make_zip({"ui_icons.py": "PATCH_VER = 2\n"})
            res2 = hotpatch.verify_and_install_hotpatch(z2, priv.sign(z2), patch_version="4.0.2", public_key_hex=pub_hex, root_dir=root)
            self.assertTrue(res2["ok"])
            self.assertEqual((root / "current/code/ui_icons.py").read_text(), "PATCH_VER = 2\n")
            self.assertTrue(hotpatch.rollback_hotpatch(root_dir=root))
            self.assertEqual((root / "current/code/ui_icons.py").read_text(), "PATCH_VER = 1\n")

            # Tampered payload rejected
            bad_zip = make_zip({"ui_icons.py": "PWNED = True\n"})
            with self.assertRaises(ValueError):
                hotpatch.verify_and_install_hotpatch(bad_zip, sig1, patch_version="4.0.9", public_key_hex=pub_hex, root_dir=root)

            # Even signed Zip-Slip or banned executable extension rejected
            evil_zip = make_zip({"../../escape.py": "x=1"})
            with self.assertRaises(ValueError):
                hotpatch.verify_and_install_hotpatch(evil_zip, priv.sign(evil_zip), public_key_hex=pub_hex, root_dir=root)
            exe_zip = make_zip({"evil.sh": "rm -rf /"})
            with self.assertRaises(ValueError):
                hotpatch.verify_and_install_hotpatch(exe_zip, priv.sign(exe_zip), public_key_hex=pub_hex, root_dir=root)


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

    def test_99_login_rate_limiter_blocks_brute_force(self) -> None:
        last_code = 0
        for _ in range(10):
            last_code, _, _ = self.http.request(
                "POST",
                "/api/auth/login",
                json_body={"user_id": "BRUTE-USER", "password": "WrongPassword1"},
            )
        self.assertEqual(last_code, 429)

    def test_04_v4_customer_subcategories_isolation_and_manifest(self) -> None:
        # Runtime config, patch manifest & static JS modules (without traversal)
        code, cfg, _ = self.http.request("GET", "/api/auth/config")
        self.assertEqual(code, 200)
        self.assertEqual(cfg.get("version"), "4.2.3")

        code, rt, _ = self.http.request("GET", "/api/app/runtime-config")
        self.assertEqual(code, 200)

        # Ensure PostgreSQL compatibility: no SELECT DISTINCT with unprojected ORDER BY id
        db_src = (Path(__file__).resolve().parent.parent / "portal" / "database.py").read_text(encoding="utf-8")
        self.assertNotRegex(db_src, r"SELECT\s+DISTINCT\s+category_name\s+AS\s+name\s+FROM\s+sub_categories\s+ORDER\s+BY\s+id")
        self.assertTrue(rt.get("ok"))

        code, pm, _ = self.http.request("GET", "/api/desktop/patch-manifest")
        self.assertEqual(code, 200)
        self.assertTrue(pm.get("ok"))

        code, mod_js, _ = self.http.request("GET", "/modules/icons.js")
        self.assertEqual(code, 200)
        self.assertIn("svg", mod_js.get("_raw", "").lower())

        code, _, _ = self.http.request("GET", "/modules/../server.py")
        self.assertIn(code, (403, 404))

        # Login rotated ADMIN-2 (from test_02) or fallback cleanly if run standalone
        code, a2_l1, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-2", "password": "Admin2Strong!99"})
        p2_secret = "Master2Strong!99"
        if code != 200:
            code, a2_l1, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-2", "password": "admin2345"})
            p2_secret = "master2026"
        self.assertEqual(code, 200)
        code, a2_l2, _ = self.http.request(
            "POST",
            "/api/admin/verify-p2",
            json_body={"preauth_token": a2_l1["preauth_token"], "password2": p2_secret},
        )
        self.assertEqual(code, 200)
        a2_tok = a2_l2["token"]

        for uid, name in (("CUST-V4A", "Alice Alpha"), ("CUST-V4B", "Bob Beta")):
            code, _, _ = self.http.request(
                "POST",
                "/api/admin/customers",
                token=a2_tok,
                json_body={"user_id": uid, "full_name": name, "password": "PassUser400"},
            )
            self.assertEqual(code, 201)

        _, la, _ = self.http.request("POST", "/api/auth/login", json_body={"user_id": "CUST-V4A", "password": "PassUser400"})
        _, lb, _ = self.http.request("POST", "/api/auth/login", json_body={"user_id": "CUST-V4B", "password": "PassUser400"})
        tok_a, tok_b = la["token"], lb["token"]

        # Customer A adds personal sub-categories under ID Proof
        code, add_res, _ = self.http.request(
            "POST",
            "/api/me/subcategories",
            token=tok_a,
            json_body={"category": "ID Proof", "names": ["ePassport", "SmartCard"]},
        )
        self.assertEqual(code, 201)
        self.assertIn("ePassport", add_res["sub_categories"].get("ID Proof", []))

        # Customer B remains isolated from Customer A's personal sub-categories
        code, boot_b, _ = self.http.request("GET", "/api/customer/bootstrap", token=tok_b)
        self.assertEqual(code, 200)
        self.assertNotIn("ePassport", boot_b.get("sub_categories", {}).get("ID Proof", []))

        # Customer A deletes own sub-category, but global /api/admin/subcategories still 403
        code, del_res, _ = self.http.request(
            "POST",
            "/api/me/subcategories/delete",
            token=tok_a,
            json_body={"category": "ID Proof", "name": "ePassport"},
        )
        self.assertEqual(code, 200)
        self.assertNotIn("ePassport", del_res["sub_categories"].get("ID Proof", []))
        code, _, _ = self.http.request(
            "POST",
            "/api/admin/subcategories",
            token=tok_a,
            json_body={"category": "ID Proof", "name": "ForbiddenGlobal"},
        )
        self.assertEqual(code, 403)

    def test_05_v41_perspective_replace_notes_todos_and_unified_recover(self) -> None:
        from portal import doc_processor

        # Pure-Pillow 4-corner perspective warp test
        src_png = _tiny_png_bytes()
        warped, ext = doc_processor.process_image_document(
            src_png,
            output_format="png",
            quad_pct=[(10.0, 10.0), (90.0, 15.0), (88.0, 90.0), (8.0, 85.0)],
        )
        self.assertEqual(ext, ".png")
        self.assertGreater(len(warped), 20)

        # Login CUST-V4A for Studio save modes & Encrypted Notes / To-Do tests
        code, login_a, _ = self.http.request("POST", "/api/auth/login", json_body={"user_id": "CUST-V4A", "password": "PassUser400"})
        self.assertEqual(code, 200)
        tok = login_a["token"]

        png_b64 = base64.b64encode(src_png).decode("ascii")
        code, up_doc, _ = self.http.request(
            "POST",
            "/api/documents/upload",
            token=tok,
            json_body={"title": "Skewed Bill", "category": "Finance", "filename": "bill.png", "content_base64": png_b64},
        )
        self.assertEqual(code, 201)
        doc_uid = up_doc["document"]["doc_uid"]

        # Studio replace mode with quad_pct keeps doc_uid and bumps version
        code, rep_res, _ = self.http.request(
            "POST",
            f"/api/documents/{doc_uid}/process",
            token=tok,
            json_body={
                "format": "jpg",
                "save_mode": "replace",
                "new_title": "Aligned Receipt",
                "category": "Finance",
                "quad_pct": [[5, 5], [95, 10], [90, 95], [8, 90]],
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(rep_res["document"]["doc_uid"], doc_uid)
        self.assertEqual(rep_res["document"]["title"], "Aligned Receipt")
        self.assertEqual(rep_res["document"]["version_num"], 2)

        # Studio new_file mode saves separate document cleanly
        code, nf_res, _ = self.http.request(
            "POST",
            f"/api/documents/{doc_uid}/process",
            token=tok,
            json_body={"format": "png", "save_mode": "new_file", "new_title": "Archive Copy", "category": "General"},
        )
        self.assertEqual(code, 201)
        self.assertNotEqual(nf_res["document"]["doc_uid"], doc_uid)
        self.assertEqual(nf_res["document"]["title"], "Archive Copy")

        # Encrypted Notes & To-Do items stored encrypted in SQLite
        code, ws_add, _ = self.http.request(
            "POST",
            "/api/me/workspace-items",
            token=tok,
            json_body={"kind": "note", "title": "Secret Vault PIN Note", "body": "Lock pin reminder xyz987"},
        )
        self.assertEqual(code, 200)
        note_uid = ws_add["item"]["item_uid"]
        code, todo_add, _ = self.http.request(
            "POST",
            "/api/me/workspace-items",
            token=tok,
            json_body={"kind": "todo", "title": "Renew Insurance", "is_done": False, "due_date": "2027-01-15"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(len(todo_add["items"]), 2)

        with contextlib.closing(sqlite3.connect(self.data_dir / "portal.db")) as conn:
            row = conn.execute("SELECT title_enc, body_enc FROM customer_workspace_items WHERE item_uid = ?", (note_uid,)).fetchone()
            self.assertTrue(str(row[0]).startswith("enc:CDP2:"))
            self.assertNotIn("xyz987", str(row[1]))

        code, boot, _ = self.http.request("GET", "/api/customer/bootstrap", token=tok)
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(boot.get("workspace_items", [])), 2)

        code, del_ws, _ = self.http.request("DELETE", f"/api/me/workspace-items/{note_uid}", token=tok)
        self.assertEqual(code, 200)
        self.assertEqual(len(del_ws["items"]), 1)

        # Unified recovery resets rotated ADMIN-1 silently without exposing role hints
        code, rec_ok, _ = self.http.request(
            "POST",
            "/api/auth/unified-recover",
            json_body={"account_id": "ADMIN-1", "proof": "A1-PRIVATE-REC-9911", "new_password": "Admin1Recovered!9"},
        )
        self.assertEqual(code, 200)
        self.assertTrue(rec_ok.get("reset"))
        code, rec_cust, _ = self.http.request(
            "POST",
            "/api/auth/unified-recover",
            json_body={"account_id": "CUST-V4A", "proof": "+919999999999"},
        )
        self.assertEqual(code, 200)
        self.assertFalse(rec_cust.get("reset"))
        self.assertNotIn("ADMIN", rec_cust.get("message", ""))

    def test_06_folder_locks_rbac_zip_file_and_studio_ops(self) -> None:
        # Login ADMIN-2 (Master) and create isolated customer CUST-LOCK
        code, a2_l1, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-2", "password": "Admin2Strong!99"})
        self.assertEqual(code, 200)
        code, a2_l2, _ = self.http.request(
            "POST",
            "/api/admin/verify-p2",
            json_body={"preauth_token": a2_l1["preauth_token"], "password2": "Master2Strong!99"},
        )
        self.assertEqual(code, 200)
        a2_tok = a2_l2["token"]

        code, cc_res, _ = self.http.request(
            "POST",
            "/api/admin/customers",
            token=a2_tok,
            json_body={"user_id": "CUST-LOCK", "full_name": "Locked Folder User", "password": "LockUser!99"},
        )
        self.assertEqual(code, 201)
        cust_lock_id = cc_res["customer"]["id"]

        code, cust_login, _ = self.http.request("POST", "/api/auth/login", json_body={"user_id": "CUST-LOCK", "password": "LockUser!99"})
        self.assertEqual(code, 200)
        ctok = cust_login["token"]

        # Create password-protected category + upload docs into General & SecretFin
        code, c_res, _ = self.http.request(
            "POST",
            "/api/me/categories",
            token=ctok,
            json_body={"name": "SecretFin", "folder_password": "fin1234"},
        )
        self.assertIn(code, (200, 201))
        self.assertIn("SecretFin", c_res.get("folder_locks", {}).get("categories", []))

        # Unlock SecretFin temporarily so user can upload into it
        code, bad_u, _ = self.http.request(
            "POST",
            "/api/me/folders/unlock",
            token=ctok,
            json_body={"scope_type": "category", "scope_key": "SecretFin", "password": "wrongpw"},
        )
        self.assertEqual(bad_u.get("ok"), False)
        self.assertEqual(code, 403)

        code, u_res, _ = self.http.request(
            "POST",
            "/api/me/folders/unlock",
            token=ctok,
            json_body={"scope_type": "category", "scope_key": "SecretFin", "password": "fin1234"},
        )
        self.assertEqual(code, 200)
        ftok = u_res["folder_token"]

        png_b64 = base64.b64encode(_tiny_png_bytes()).decode("ascii")
        code, up_pub, _ = self.http.request(
            "POST",
            "/api/documents/upload",
            token=ctok,
            json_body={"title": "Public Slip", "category": "General", "filename": "dup.png", "content_base64": png_b64},
        )
        self.assertEqual(code, 201)
        pub_uid = up_pub["document"]["doc_uid"]

        code, up_sec, _ = self.http.request(
            "POST",
            "/api/documents/upload",
            token=ctok,
            headers={"X-Folder-Tokens": ftok},
            json_body={"title": "Private Tax", "category": "SecretFin", "filename": "dup.png", "content_base64": png_b64},
        )
        self.assertEqual(code, 201)
        sec_uid = up_sec["document"]["doc_uid"]

        # Without X-Folder-Tokens, customer bootstrap omits SecretFin docs & endpoints return 423 Locked
        code, boot_locked, _ = self.http.request("GET", "/api/customer/bootstrap", token=ctok)
        self.assertEqual(code, 200)
        self.assertFalse(boot_locked.get("owner_unlocked_all"))
        self.assertEqual([d["doc_uid"] for d in boot_locked["documents"]], [pub_uid])
        self.assertEqual(boot_locked.get("locked_doc_counts", {}).get("SecretFin"), 1)

        for ep in (f"/api/documents/{sec_uid}/file", f"/api/documents/{sec_uid}/download", f"/api/documents/{sec_uid}/preview-image"):
            code, _, _ = self.http.request("GET", ep, token=ctok)
            self.assertEqual(code, 423, f"Expected 423 for locked {ep}")

        # With X-Folder-Tokens, /file returns 200 PNG and download-zip bundles deduplicated dup.png & dup (2).png
        code, _, fhdrs = self.http.request(
            "GET",
            f"/api/documents/{sec_uid}/file?ftok={ftok}",
            token=ctok,
        )
        self.assertEqual(code, 200)
        self.assertIn("image/png", fhdrs.get("content-type", ""))

        # Download ZIP without token fails 423; with token succeeds & deduplicates collision filenames
        code, _, _ = self.http.request(
            "POST",
            "/api/documents/download-zip",
            token=ctok,
            json_body={"doc_uids": [pub_uid, sec_uid]},
        )
        self.assertEqual(code, 423)

        req = urllib.request.Request(
            f"{self.base_url}/api/documents/download-zip",
            data=json.dumps({"doc_uids": [pub_uid, sec_uid]}).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {ctok}",
                "Content-Type": "application/json",
                "X-Folder-Tokens": ftok,
            },
        )
        with urllib.request.urlopen(req, timeout=10) as zresp:
            self.assertEqual(zresp.status, 200)
            zraw = zresp.read()
        with zipfile.ZipFile(io.BytesIO(zraw), "r") as zf:
            names = sorted(zf.namelist())
            self.assertEqual(len(names), 2)
            self.assertEqual(len(set(names)), 2)
            self.assertIn("dup.png", names)

        # Auto-relock immediately invalidates ftok
        code, rel_res, _ = self.http.request(
            "POST",
            "/api/me/folders/relock",
            token=ctok,
            json_body={"tokens": [ftok]},
        )
        self.assertEqual(code, 200)
        code, _, _ = self.http.request(
            "GET",
            f"/api/documents/{sec_uid}/download",
            token=ctok,
            headers={"X-Folder-Tokens": ftok},
        )
        self.assertEqual(code, 423)

        # Change folder password requires current password
        code, _, _ = self.http.request(
            "POST",
            "/api/me/folders/lock",
            token=ctok,
            json_body={"scope_type": "category", "scope_key": "SecretFin", "action": "change", "current_password": "wrong", "new_password": "newfin5678"},
        )
        self.assertEqual(code, 403)
        code, _, _ = self.http.request(
            "POST",
            "/api/me/folders/lock",
            token=ctok,
            json_body={"scope_type": "category", "scope_key": "SecretFin", "action": "change", "current_password": "fin1234", "new_password": "newfin5678"},
        )
        self.assertEqual(code, 200)

        # ADMIN-1 login into customer vault MUST stay locked even when unlocking via customer login password
        code, a1_login, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-1", "password": "Admin1Recovered!9"})
        self.assertEqual(code, 200)
        a1_tok = a1_login["token"]
        code, _, _ = self.http.request("POST", "/api/admin/impersonate", token=a1_tok, json_body={"customer_id": cust_lock_id})
        self.assertEqual(code, 403)

        code, a1_cust_login, _ = self.http.request("POST", "/api/auth/login", json_body={"user_id": "CUST-LOCK", "password": "LockUser!99"})
        self.assertEqual(code, 200)
        code, boot_a1, _ = self.http.request("GET", "/api/customer/bootstrap", token=a1_cust_login["token"])
        self.assertEqual(code, 200)
        self.assertFalse(boot_a1.get("owner_unlocked_all"))
        self.assertEqual([d["doc_uid"] for d in boot_a1["documents"]], [pub_uid])

        # ADMIN-2 impersonation gets owner_unlocked_all=True and full access without folder password
        code, imp_res, _ = self.http.request("POST", "/api/admin/impersonate", token=a2_tok, json_body={"customer_id": cust_lock_id})
        self.assertEqual(code, 200)
        imp_tok = imp_res["token"]
        code, boot_a2, _ = self.http.request("GET", "/api/customer/bootstrap", token=imp_tok)
        self.assertEqual(code, 200)
        self.assertTrue(boot_a2.get("owner_unlocked_all"))
        self.assertEqual({d["doc_uid"] for d in boot_a2["documents"]}, {pub_uid, sec_uid})
        code, _, _ = self.http.request("GET", f"/api/documents/{sec_uid}/download", token=imp_tok)
        self.assertEqual(code, 200)

        # Protected folder delete denied without password for customer, allowed with new password
        code, _, _ = self.http.request(
            "POST",
            "/api/me/categories/delete",
            token=ctok,
            json_body={"name": "SecretFin", "folder_password": "fin1234"},
        )
        self.assertEqual(code, 403)
        code, del_ok, _ = self.http.request(
            "POST",
            "/api/me/categories/delete",
            token=ctok,
            json_body={"name": "SecretFin", "folder_password": "newfin5678"},
        )
        self.assertEqual(code, 200)
        self.assertNotIn("SecretFin", del_ok.get("categories", []))

    def test_07_v42_target_kb_compression_and_profile_order(self) -> None:
        from PIL import Image
        from portal.doc_processor import compress_multipage_pdf_document, render_pdf_page_png

        code, a2_l1, _ = self.http.request("POST", "/api/admin/login", json_body={"admin_id": "ADMIN-2", "password": "Admin2Strong!99"})
        self.assertEqual(code, 200)
        code, a2_l2, _ = self.http.request(
            "POST",
            "/api/admin/verify-p2",
            json_body={"preauth_token": a2_l1["preauth_token"], "password2": "Master2Strong!99"},
        )
        self.assertEqual(code, 200)
        a2_tok = a2_l2["token"]

        code, cc_res, _ = self.http.request(
            "POST",
            "/api/admin/customers",
            token=a2_tok,
            json_body={
                "user_id": "CUST-V42",
                "full_name": "Karan Sharma",
                "phone": "+91-9811122233",
                "email": "karan@example.com",
                "password": "V42UserPass99",
            },
        )
        self.assertEqual(code, 201)
        code, login_res, _ = self.http.request(
            "POST",
            "/api/auth/login",
            json_body={"user_id": "CUST-V42", "password": "V42UserPass99"},
        )
        self.assertEqual(code, 200)
        ctok = login_res["token"]

        desired_order = ["user_id", "full_name", "mother_name", "father_name", "phone", "dob", "email", "address", "blood_group"]
        code, upd_p, _ = self.http.request(
            "PUT",
            "/api/me/profile",
            token=ctok,
            json_body={
                "full_name": "Karan Sharma",
                "father_name": "Rajesh Sharma",
                "mother_name": "Meena Sharma",
                "phone": "+91-9811122233",
                "dob": "1999-04-10",
                "blood_group": "B+",
                "email": "karan@example.com",
                "address": "Sector 14, Gurgaon",
                "profile_order": desired_order,
                "custom_fields": [{"key": "PAN", "value": "ABCDE1234F"}],
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(upd_p["customer"].get("father_name"), "Rajesh Sharma")
        self.assertEqual(upd_p["customer"].get("mother_name"), "Meena Sharma")
        self.assertEqual(upd_p["customer"].get("profile_order"), desired_order)

        code, boot_p, _ = self.http.request("GET", "/api/customer/bootstrap", token=ctok)
        self.assertEqual(code, 200)
        self.assertEqual(boot_p["customer"].get("father_name"), "Rajesh Sharma")
        self.assertEqual(boot_p["customer"].get("mother_name"), "Meena Sharma")
        self.assertEqual(boot_p["customer"].get("profile_order"), desired_order)

        raw_noise = os.urandom(900 * 650 * 3)
        big_im = Image.frombytes("RGB", (900, 650), raw_noise)
        src_buf = io.BytesIO()
        big_im.save(src_buf, format="PNG")
        src_png_bytes = src_buf.getvalue()
        self.assertGreater(len(src_png_bytes), 300 * 1024)

        code, up_res, _ = self.http.request(
            "POST",
            "/api/documents/upload",
            token=ctok,
            json_body={
                "title": "High Entropy Marksheet",
                "category": "Education",
                "filename": "marksheet.png",
                "content_base64": base64.b64encode(src_png_bytes).decode("ascii"),
            },
        )
        self.assertEqual(code, 201)
        src_uid = up_res["document"]["doc_uid"]

        for fmt, tkb in (("jpg", 150), ("png", 150), ("pdf", 150), ("jpg", 50), ("pdf", 50)):
            code, proc_res, _ = self.http.request(
                "POST",
                f"/api/documents/{src_uid}/process",
                token=ctok,
                json_body={
                    "format": fmt,
                    "target_kb": tkb,
                    "save_mode": "new_file",
                    "brightness": 1.05,
                    "contrast": 1.1,
                },
            )
            self.assertEqual(code, 201, f"Failed for fmt={fmt} tkb={tkb}: {proc_res}")
            doc_out = proc_res["document"]
            self.assertLessEqual(int(doc_out["size_bytes"]), tkb * 1024, f"Exceeded {tkb}KB for {fmt}: {doc_out['size_bytes']}")
            self.assertEqual(doc_out["ext"], f".{fmt}")
            if fmt == "pdf":
                req_pdf = urllib.request.Request(
                    f"{self.base_url}/api/documents/{doc_out['doc_uid']}/download",
                    headers={"Authorization": f"Bearer {ctok}"},
                )
                with urllib.request.urlopen(req_pdf, timeout=10) as p_resp:
                    self.assertEqual(p_resp.status, 200)
                    pdf_raw = p_resp.read()
                rendered_png = render_pdf_page_png(pdf_raw, page=1, dpi=90)
                self.assertTrue(rendered_png.startswith(b"\x89PNG"))

        p1 = Image.frombytes("RGB", (600, 800), os.urandom(600 * 800 * 3))
        p2 = Image.frombytes("RGB", (600, 800), os.urandom(600 * 800 * 3))
        mp_buf = io.BytesIO()
        p1.save(mp_buf, format="PDF", save_all=True, append_images=[p2])
        compressed_mp = compress_multipage_pdf_document(mp_buf.getvalue(), target_kb=150)
        self.assertLessEqual(len(compressed_mp), 150 * 1024)
        self.assertTrue(compressed_mp.startswith(b"%PDF-"))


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
        from PIL import Image
        import net_client
        import ui_theme
        from portal import doc_processor

        # DiskCache delete_bytes removes blob immediately (prevents stale Studio cache on Windows)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            dc = net_client.DesktopDiskCache(Path(tmp))
            dc.put_bytes("cust_U1_/api/documents/DOC1/preview-image", b"old-bytes")
            self.assertEqual(dc.get_bytes("cust_U1_/api/documents/DOC1/preview-image"), b"old-bytes")
            dc.delete_bytes("cust_U1_/api/documents/DOC1/preview-image")
            self.assertIsNone(dc.get_bytes("cust_U1_/api/documents/DOC1/preview-image"))

        # apply_app_theme normalizes "light" -> "crystal-mist" internally while keeping "light" return compat
        chosen = ui_theme.apply_app_theme("light", persist=False)
        self.assertEqual(chosen, "light")
        self.assertEqual(ui_theme.get_current_theme_id(), "crystal-mist")
        self.assertEqual(ui_theme.normalize_theme_id("light"), "crystal-mist")
        qss = ui_theme.build_frosted_qss("crystal-mist")
        for selector in ("QScrollArea", "QComboBox QAbstractItemView", "QMenu", "QTabWidget::pane", "QListWidget"):
            self.assertIn(selector, qss)

        # EXIF orientation tag 6 (Rotate 90 CW) + ordered ops crop -> exact upright output
        raw_im = Image.new("RGB", (80, 40), (200, 20, 20))
        for y in range(20, 40):
            for x in range(80):
                raw_im.putpixel((x, y), (20, 60, 220))
        exif = raw_im.getexif()
        exif[274] = 6  # Rotate 90 CW -> transposed size becomes (40, 80)
        ex_buf = io.BytesIO()
        raw_im.save(ex_buf, format="JPEG", exif=exif.tobytes())
        out_bytes, ext = doc_processor.process_image_document(
            ex_buf.getvalue(),
            output_format="png",
            ops=[
                {"op": "quad", "quad_pct": [[0, 0], [100, 0], [100, 100], [0, 100]]},
                {"op": "crop", "crop_pct": [0, 0, 50, 100]},
            ],
        )
        self.assertEqual(ext, ".png")
        res_im = Image.open(io.BytesIO(out_bytes))
        self.assertEqual(res_im.size, (20, 80))

        # Windows filename sanitization & duplicate suffix dedupe
        import ui_customer_window

        used_names: set[str] = set()
        n1 = ui_customer_window._sanitize_download_name("CON:.pdf", "D1", ".pdf", used_names)
        n2 = ui_customer_window._sanitize_download_name("CON:.pdf", "D2", ".pdf", used_names)
        self.assertNotEqual(n1.lower(), n2.lower())
        self.assertNotIn(":", n1)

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
                for w_sz, h_sz in ((1400, 860), (820, 620), (580, 480)):
                    cw.resize(w_sz, h_sz)
                    app.processEvents()
                # Cycle themes including Light ("crystal-mist") cleanly
                cw._toggle_theme()
                app.processEvents()

                aw = ui_admin_window.AdminPortalWindow(
                    base_url=stub_url,
                    token="dummy-token",
                    admin_info={"id": 2, "admin_id": "ADMIN-2", "role": "backup_admin", "is_owner": True},
                )
                self.assertIsNotNone(aw)
                aw._toggle_theme()
                for w_sz, h_sz in ((1300, 800), (760, 560), (580, 480)):
                    aw.resize(w_sz, h_sz)
                    app.processEvents()

                for w in (cw, aw):
                    for th in list(getattr(w, "_bg_workers", [])):
                        th.wait(10000)
                    w.close()

                # Modular v4 widgets: VaultDocGallery (Grid/Tile/List), 3D CR80 Card, Cloud/Hotpatch dialog
                import ui_3d_card
                import ui_cloud_settings
                import ui_doc_views

                sample_docs = [
                    {
                        "doc_uid": "DOC-1",
                        "title": "Sample Aadhaar",
                        "ext": ".pdf",
                        "category": "ID Proof",
                        "sub_category": "Aadhaar",
                        "size_bytes": 42000,
                        "version_num": 1,
                    }
                ]
                gallery = ui_doc_views.VaultDocGallery(on_menu_action=lambda act, d: None)
                gallery.set_docs(sample_docs)
                for mode in ("grid", "tile", "list"):
                    gallery.set_view_mode(mode)
                gallery.close()

                card = ui_3d_card.CR80CardWidget()
                card.canvas.set_customer(
                    {
                        "user_id": "CUST-4",
                        "full_name": "Design Test",
                        "father_name": "Ramesh Kumar",
                        "mother_name": "Sunita Devi",
                        "phone": "+91-9000000000",
                        "profile_order": ["father_name", "mother_name", "phone", "dob"],
                    }
                )
                pm_card = card.canvas.render_card_pixmap(1012, 638)
                self.assertFalse(pm_card.isNull())
                card.close()

                import ui_theme

                ring = ui_theme.CircularProgressBadge(36)
                ring.set_progress(64, "Downloading")
                ring.post_progress(100, "Done")
                app.processEvents()
                pm_ring = ring.grab()
                self.assertFalse(pm_ring.isNull())
                ring.close()

                import qr_wifi_engine

                qr_im = qr_wifi_engine.render_qr_id_card(
                    {
                        "user_id": "CUST-4",
                        "full_name": "Design Test",
                        "father_name": "Ramesh Kumar",
                        "mother_name": "Sunita Devi",
                        "phone": "+91-9000000000",
                        "email": "design@example.com",
                        "address": "123 Cyber Street, New Delhi",
                    }
                )
                self.assertEqual(qr_im.size, (1050, 640))

                cloud_dlg = ui_cloud_settings.CloudAndUpdaterDialog(default_portal_url=stub_url)
                cloud_dlg._dlProgressSig.emit(48, "Downloading 48%...")
                app.processEvents()
                self.assertEqual(cloud_dlg.progress.value(), 48)
                cloud_dlg.reject()
                cloud_dlg.close()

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
