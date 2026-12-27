"""Customer Desk Pro — Secure Cloud Customer Portal Server.

Zero external dependencies: runs directly with Python 3.10+ on Linux, Windows,
Docker, Render, Railway, or any VPS.

Supports:
- Web Portal (HttpOnly cookie session)
- Android App / API clients (Authorization: Bearer <token>)
- Strict per-customer document isolation
- PBKDF2-HMAC-SHA256 password hashing, HMAC-signed tokens, login rate limiting
- Audit logging and Admin provisioning API (X-Admin-Key)
"""

from __future__ import annotations

import base64
import gzip
import hmac
import json
import os
import sys
import urllib.parse
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# Allow running both as `python3 -m portal.server` and `python3 portal/server.py`
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portal.database import PortalDatabase
from portal.doc_processor import process_image_document, render_pdf_page_png
from portal.telegram_storage import HybridVaultStorage
from portal.security import (
    CONTENT_TYPES,
    MAX_UPLOAD_BYTES,
    LoginRateLimiter,
    create_session_token,
    load_or_create_secret,
    validate_password_strength,
    validate_upload_extension,
    verify_password,
    verify_session_token,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.environ.get("PORTAL_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "portal.db"
STORAGE_DIR = DATA_DIR / "vault"

SESSION_COOKIE = "cdp_session"
ADMIN_SESSION_COOKIE = "cdp_admin_session"
IS_SECURE_COOKIE = os.environ.get("PORTAL_SECURE_COOKIE", "0").strip() in ("1", "true", "yes")

PORTAL_DB = PortalDatabase(DB_PATH, STORAGE_DIR)
SESSION_SECRET = (
    os.environ.get("PORTAL_SECRET_KEY", "").strip()
    or PORTAL_DB.get_or_create_setting("session_secret", lambda: load_or_create_secret("PORTAL_SECRET_KEY", DATA_DIR / ".session_secret"))
)
ADMIN_API_KEY = load_or_create_secret("PORTAL_ADMIN_KEY", DATA_DIR / ".admin_key")
VAULT_KEY = (
    os.environ.get("PORTAL_VAULT_KEY", "").strip()
    or PORTAL_DB.get_or_create_setting("vault_key", lambda: load_or_create_secret("PORTAL_VAULT_KEY", DATA_DIR / ".vault_key"))
)
HYBRID_STORAGE = HybridVaultStorage(STORAGE_DIR, vault_key=VAULT_KEY)
RATE_LIMITER = LoginRateLimiter(max_attempts=8, window_seconds=300)


class PortalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    server_version = "CustomerDeskPortal/2.7"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("PORTAL_QUIET", "0") != "1":
            super().log_message(fmt, *args)

    # ── Helpers ─────────────────────────────────────────────────────────────

    def _client_ip(self) -> str:
        fwd = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        if fwd:
            return fwd
        return self.client_address[0] if self.client_address else "unknown"

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: list[tuple[str, str]] | None = None,
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        use_gzip = len(raw) >= 512 and "gzip" in self.headers.get("Accept-Encoding", "").lower()
        if use_gzip:
            raw = gzip.compress(raw, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(
        self,
        status: int,
        data: bytes,
        content_type: str,
        *,
        disposition: str | None = None,
        cache: str = "no-store",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        if disposition:
            self.send_header("Content-Disposition", disposition)
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self, max_bytes: int = MAX_UPLOAD_BYTES * 2) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > max_bytes:
            raise ValueError(f"Request body exceeds {max_bytes // (1024 * 1024)} MB limit")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _extract_token(self, cookie_name: str = SESSION_COOKIE) -> str:
        auth = self.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            jar = cookies.SimpleCookie()
            jar.load(cookie_hdr)
            morsel = jar.get(cookie_name)
            if morsel and morsel.value:
                return morsel.value
        return ""

    def _current_customer(self) -> dict[str, Any] | None:
        token = self._extract_token(SESSION_COOKIE)
        payload = verify_session_token(token, SESSION_SECRET)
        if not payload:
            return None
        cid = payload.get("cid")
        if cid is None:
            return None
        cust = PORTAL_DB.get_customer_public(int(cid))
        if not cust or not cust.get("is_active"):
            return None
        return cust

    def _require_customer(self) -> dict[str, Any] | None:
        cust = self._current_customer()
        if not cust:
            self._send_json(401, {"ok": False, "error": "Authentication required. Please sign in."})
            return None
        return cust

    def _current_admin(self) -> dict[str, Any] | None:
        provided = self.headers.get("X-Admin-Key", "").strip()
        if provided and hmac.compare_digest(provided, ADMIN_API_KEY):
            return {"id": 0, "admin_id": "API-KEY", "display_name": "API Key", "role": "backup_admin", "is_owner": True}
        token = self._extract_token(ADMIN_SESSION_COOKIE)
        payload = verify_session_token(token, SESSION_SECRET)
        if not payload or payload.get("aid") is None or payload.get("stage") == "p2_pending":
            return None
        return PORTAL_DB.get_admin_public(int(payload["aid"]))

    def _require_admin(self) -> bool:
        if self._current_admin():
            return True
        self._send_json(403, {"ok": False, "error": "Admin authentication required."})
        return False

    def _require_owner(self) -> dict[str, Any] | None:
        adm = self._current_admin()
        if not adm:
            self._send_json(403, {"ok": False, "error": "Admin authentication required."})
            return None
        if not adm.get("is_owner"):
            self._send_json(403, {"ok": False, "error": "Only Owner (ADMIN-2) has permission for this action."})
            return None
        return adm

    def _session_cookie_header(self, token: str, clear: bool = False, cookie_name: str = SESSION_COOKIE) -> tuple[str, str]:
        if clear:
            val = f"{cookie_name}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        else:
            val = f"{cookie_name}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800"
        if IS_SECURE_COOKIE:
            val += "; Secure"
        return ("Set-Cookie", val)

    # ── Routing ─────────────────────────────────────────────────────────────

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self._send_security_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(200, {"ok": True, "service": "customer-desk-portal", "version": "2.7.0"})
            return

        if path == "/api/customer/bootstrap":
            cust = self._require_customer()
            if not cust:
                return
            boot = PORTAL_DB.get_customer_bootstrap(cust["id"])
            if not boot:
                self._send_json(404, {"ok": False, "error": "Customer not found"})
                return
            boot["ok"] = True
            boot["version"] = "2.7.0"
            self._send_json(200, boot)
            return

        if path == "/api/me":
            cust = self._require_customer()
            if not cust:
                return
            docs = PORTAL_DB.list_documents_for_customer(cust["id"])
            logs = PORTAL_DB.list_audit_for_customer(cust["id"], limit=15)
            self._send_json(
                200,
                {
                    "ok": True,
                    "customer": cust,
                    "doc_count": len(docs),
                    "total_bytes": sum(d["size_bytes"] for d in docs),
                    "recent_activity": logs,
                },
            )
            return

        if path == "/api/documents":
            cust = self._require_customer()
            if not cust:
                return
            docs = PORTAL_DB.list_documents_for_customer(cust["id"])
            self._send_json(200, {"ok": True, "documents": docs})
            return

        if path.startswith("/api/documents/") and path.endswith("/preview-image"):
            cust = self._require_customer()
            if not cust:
                return
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            doc_uid = parts[2]
            doc = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not doc:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            raw = HYBRID_STORAGE.retrieve(
                customer_id=cust["id"],
                stored_name=doc["stored_name"],
                tg_primary_file_id=doc.get("tg_primary_file_id", ""),
                tg_backup_file_id=doc.get("tg_backup_file_id", ""),
            )
            if raw is None:
                self._send_json(404, {"ok": False, "error": "Stored file missing"})
                return
            if doc["ext"].lower() == ".pdf":
                qs = urllib.parse.parse_qs(parsed.query)
                page = max(1, int((qs.get("page") or ["1"])[0]))
                dpi = max(72, min(180, int((qs.get("dpi") or ["110"])[0])))
                try:
                    png_bytes = render_pdf_page_png(raw, page=page, dpi=dpi)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": f"PDF preview failed: {exc}"})
                    return
                self._send_bytes(200, png_bytes, "image/png", cache="private, max-age=3600")
                return
            ctype = CONTENT_TYPES.get(doc["ext"].lower(), "application/octet-stream")
            self._send_bytes(200, raw, ctype, cache="private, max-age=3600")
            return

        if path.startswith("/api/documents/") and (path.endswith("/view") or path.endswith("/download")):
            cust = self._require_customer()
            if not cust:
                return
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            doc_uid, mode = parts[2], parts[3]
            doc = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not doc:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            raw = HYBRID_STORAGE.retrieve(
                customer_id=cust["id"],
                stored_name=doc["stored_name"],
                tg_primary_file_id=doc.get("tg_primary_file_id", ""),
                tg_backup_file_id=doc.get("tg_backup_file_id", ""),
            )
            if raw is None:
                self._send_json(404, {"ok": False, "error": "Stored file missing"})
                return
            ctype = CONTENT_TYPES.get(doc["ext"].lower(), "application/octet-stream")
            safe_name = doc["original_name"].replace('"', "")
            disp = f'inline; filename="{safe_name}"' if mode == "view" else f'attachment; filename="{safe_name}"'
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="view" if mode == "view" else "download",
                detail=f"{doc['doc_uid']} ({doc['original_name']})",
                ip_addr=self._client_ip(),
            )
            self._send_bytes(200, raw, ctype, disposition=disp)
            return

        if path == "/api/admin/me":
            adm = self._current_admin()
            if not adm:
                self._send_json(403, {"ok": False, "error": "Admin authentication required."})
                return
            self._send_json(200, {"ok": True, "admin": adm})
            return

        if path == "/api/categories":
            self._send_json(200, {"ok": True, "categories": PORTAL_DB.list_categories()})
            return

        if path == "/api/me/ledger":
            cust = self._require_customer()
            if not cust:
                return
            self._send_json(200, {"ok": True, "ledger": PORTAL_DB.get_customer_ledger(cust["id"])})
            return

        if path.startswith("/api/admin/customers/") and path.endswith("/ledger"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            if len(parts) != 5 or not parts[3].isdigit():
                self._send_json(400, {"ok": False, "error": "Invalid customer ID"})
                return
            self._send_json(200, {"ok": True, "ledger": PORTAL_DB.get_customer_ledger(int(parts[3]))})
            return

        if path == "/api/admin/tasks":
            if not self._require_admin():
                return
            self._send_json(200, {"ok": True, "tasks": PORTAL_DB.list_tasks()})
            return

        if path == "/api/admin/payments":
            if not self._require_admin():
                return
            pays = PORTAL_DB.list_payments()
            total = sum(float(p["amount"]) for p in pays)
            self._send_json(200, {"ok": True, "payments": pays, "total_amount": total})
            return

        if path == "/api/admin/customers/trash":
            if not self._require_admin():
                return
            self._send_json(200, {"ok": True, "customers": PORTAL_DB.list_deleted_customers()})
            return

        if path == "/api/admin/bootstrap":
            if not self._require_admin():
                return
            boot = PORTAL_DB.get_admin_bootstrap()
            boot["ok"] = True
            boot["storage"] = HYBRID_STORAGE.status()
            self._send_json(200, boot)
            return

        if path == "/api/admin/customers":
            if not self._require_admin():
                return
            self._send_json(200, {"ok": True, "customers": PORTAL_DB.list_customers(), "storage": HYBRID_STORAGE.status(), "categories": PORTAL_DB.list_categories()})
            return

        # Static web portal assets
        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path in ("/admin", "/admin/"):
            self._serve_static("admin.html")
            return
        if path in ("/styles.css", "/app.js", "/logo.svg"):
            self._serve_static(path.lstrip("/"))
            return

        self._send_json(404, {"ok": False, "error": "Endpoint not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/auth/register":
            try:
                body = self._read_json_body(max_bytes=16_384)
                pw = str(body.get("password", ""))
                validate_password_strength(pw)
                cust = PORTAL_DB.create_customer(
                    user_id=str(body.get("user_id", "")),
                    full_name=str(body.get("full_name", "")),
                    password=pw,
                    phone=str(body.get("phone", "")),
                    email=str(body.get("email", "")),
                    address=str(body.get("address", "")),
                    dob=str(body.get("dob", "")),
                    blood_group=str(body.get("blood_group", "")),
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(409, {"ok": False, "error": f"Account already exists or invalid: {exc}"})
                return
            token = create_session_token({"cid": cust["id"], "uid": cust["user_id"]}, SESSION_SECRET)
            self._send_json(
                201,
                {"ok": True, "token": token, "customer": cust},
                extra_headers=[self._session_cookie_header(token)],
            )
            return

        if path == "/api/auth/forgot":
            try:
                body = self._read_json_body(max_bytes=8192)
                uid = str(body.get("user_id", "")).strip()
                phone = str(body.get("phone", "")).strip()
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON"})
                return
            PORTAL_DB.log_audit(
                customer_id=None,
                user_id=uid or "unknown",
                action="password_reset_request",
                detail=f"Phone: {phone or 'N/A'}",
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, "message": "Reset request sent to Admin. Contact support to receive your new password."})
            return

        if path == "/api/auth/login":
            ip = self._client_ip()
            if not RATE_LIMITER.is_allowed(ip):
                self._send_json(429, {"ok": False, "error": "Too many failed login attempts. Try again in 5 minutes."})
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            user_id = str(body.get("user_id", "")).strip()
            password = str(body.get("password", ""))
            cust = PORTAL_DB.authenticate(user_id, password)
            if not cust:
                RATE_LIMITER.record_failure(ip)
                PORTAL_DB.log_audit(
                    customer_id=None,
                    user_id=user_id or "unknown",
                    action="login_failed",
                    detail="Invalid credentials",
                    ip_addr=ip,
                )
                self._send_json(401, {"ok": False, "error": "Invalid User ID or Password."})
                return
            RATE_LIMITER.reset(ip)
            token = create_session_token({"cid": cust["id"], "uid": cust["user_id"]}, SESSION_SECRET)
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="login_ok",
                detail="Signed in to Customer Portal",
                ip_addr=ip,
            )
            self._send_json(
                200,
                {"ok": True, "token": token, "customer": cust},
                extra_headers=[self._session_cookie_header(token)],
            )
            return

        if path == "/api/auth/logout":
            self._send_json(200, {"ok": True}, extra_headers=[self._session_cookie_header("", clear=True)])
            return

        if path == "/api/me/password":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
                current_pw = str(body.get("current_password", ""))
                new_pw = str(body.get("new_password", ""))
                validate_password_strength(new_pw)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid request"})
                return
            if not PORTAL_DB.authenticate(cust["user_id"], current_pw):
                self._send_json(401, {"ok": False, "error": "Current password is incorrect."})
                return
            PORTAL_DB.update_password(cust["id"], new_pw)
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="password_change",
                detail="Customer updated portal password",
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, "message": "Password updated successfully."})
            return

        if path == "/api/me/photo":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=4 * 1024 * 1024)
                photo_b64 = str(body.get("photo_base64", "")).strip()
                if not photo_b64.startswith("data:image/"):
                    raise ValueError("Invalid image data URL.")
                PORTAL_DB.set_customer_photo(cust["id"], photo_b64)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "photo_base64": photo_b64})
            return

        if path.startswith("/api/documents/") and path.endswith("/process"):
            cust = self._require_customer()
            if not cust:
                return
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                self._send_json(400, {"ok": False, "error": "Invalid document path"})
                return
            doc_uid = parts[2]
            doc = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not doc:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
                out_fmt = str(body.get("format", "jpg"))
                rotate_deg = int(body.get("rotate_deg", 0) or 0)
                target_kb_raw = body.get("target_kb")
                target_kb = int(target_kb_raw) if target_kb_raw not in (None, "", 0, "0") else None
                brightness = float(body.get("brightness", 1.0) or 1.0)
                contrast = float(body.get("contrast", 1.0) or 1.0)
                saturation = float(body.get("saturation", 1.0) or 1.0)
                sharpness = float(body.get("sharpness", 1.0) or 1.0)
                smooth = float(body.get("smooth", 0.0) or 0.0)
                grayscale = bool(body.get("grayscale", False))
                crop_raw = body.get("crop_pct")
                crop_pct = None
                if isinstance(crop_raw, list) and len(crop_raw) == 4:
                    crop_pct = (float(crop_raw[0]), float(crop_raw[1]), float(crop_raw[2]), float(crop_raw[3]))
                src_bytes = HYBRID_STORAGE.retrieve(
                    customer_id=cust["id"],
                    stored_name=doc["stored_name"],
                    tg_primary_file_id=doc.get("tg_primary_file_id", ""),
                    tg_backup_file_id=doc.get("tg_backup_file_id", ""),
                )
                if src_bytes is None:
                    raise ValueError("Stored file missing.")
                if doc["ext"].lower() == ".pdf":
                    src_bytes = render_pdf_page_png(src_bytes, page=1, dpi=180)
                out_bytes, new_ext = process_image_document(
                    src_bytes,
                    output_format=out_fmt,
                    rotate_deg=rotate_deg,
                    target_kb=target_kb,
                    crop_pct=crop_pct,
                    brightness=brightness,
                    contrast=contrast,
                    saturation=saturation,
                    sharpness=sharpness,
                    smooth=smooth,
                    grayscale=grayscale,
                )
                base_stem = Path(doc["original_name"]).stem
                new_ver_num = int(doc.get("version_num", 1)) + 1
                new_filename = f"{base_stem}_v{new_ver_num}{new_ext}"
                new_doc = PORTAL_DB.add_document(
                    customer_id=cust["id"],
                    title=f"{doc['title']} (v{new_ver_num})",
                    category=doc["category"],
                    original_name=new_filename,
                    ext=new_ext,
                    data=out_bytes,
                    uploaded_by="customer_studio",
                )
                new_doc = PORTAL_DB.update_document_meta(
                    new_doc["doc_uid"],
                    sub_category=doc.get("sub_category", ""),
                    issue_date=doc.get("issue_date", ""),
                    expiry_date=doc.get("expiry_date", ""),
                ) or new_doc

                def _on_proc_tg(f1: str, f2: str, duid: str = new_doc["doc_uid"]) -> None:
                    PORTAL_DB.set_document_cloud_refs(duid, f1, f2)
                    _async_backup_db()

                HYBRID_STORAGE.store_async(
                    customer_id=cust["id"],
                    doc_uid=new_doc["doc_uid"],
                    ext=new_ext,
                    filename=new_filename,
                    data=out_bytes,
                    on_synced=_on_proc_tg,
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Processing failed: {exc}"})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="studio_process",
                detail=f"{doc_uid} -> {new_doc['doc_uid']} ({out_fmt}, rot={rotate_deg}, kb={target_kb})",
                ip_addr=self._client_ip(),
            )
            self._send_json(201, {"ok": True, "document": new_doc})
            return

        if path == "/api/documents/upload":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=MAX_UPLOAD_BYTES * 2)
                filename = str(body.get("filename", "")).strip()
                title = str(body.get("title", "")).strip() or filename
                category = str(body.get("category", "General")).strip() or "General"
                content_b64 = str(body.get("content_base64", "")).strip()
                if "," in content_b64 and content_b64.startswith("data:"):
                    content_b64 = content_b64.split(",", 1)[1]
                ext = validate_upload_extension(filename)
                raw = base64.b64decode(content_b64, validate=True)
                if not raw:
                    raise ValueError("Uploaded file is empty.")
                if len(raw) > MAX_UPLOAD_BYTES:
                    raise ValueError(f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
                doc = PORTAL_DB.add_document(
                    customer_id=cust["id"],
                    title=title,
                    category=category,
                    original_name=filename,
                    ext=ext,
                    data=raw,
                    uploaded_by="customer",
                    sub_category=str(body.get("sub_category", "")),
                    issue_date=str(body.get("issue_date", "")),
                    expiry_date=str(body.get("expiry_date", "")),
                )
                def _on_tg_done(f1: str, f2: str, duid: str = doc["doc_uid"]) -> None:
                    PORTAL_DB.set_document_cloud_refs(duid, f1, f2)
                    _async_backup_db()

                HYBRID_STORAGE.store_async(
                    customer_id=cust["id"],
                    doc_uid=doc["doc_uid"],
                    ext=ext,
                    filename=filename,
                    data=raw,
                    on_synced=_on_tg_done,
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Upload failed: {exc}"})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="upload",
                detail=f"{doc['doc_uid']} ({doc['original_name']}, {doc['size_bytes']} B)",
                ip_addr=self._client_ip(),
            )
            _async_backup_db()
            self._send_json(201, {"ok": True, "document": doc})
            return

        if path == "/api/admin/logout":
            self._send_json(200, {"ok": True}, extra_headers=[self._session_cookie_header("", clear=True, cookie_name=ADMIN_SESSION_COOKIE)])
            return

        if path == "/api/admin/login":
            ip = self._client_ip()
            if not RATE_LIMITER.is_allowed(ip):
                self._send_json(429, {"ok": False, "error": "Too many failed attempts. Try again later."})
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            admin = PORTAL_DB.authenticate_admin(str(body.get("admin_id", "")), str(body.get("password", "")))
            if not admin:
                RATE_LIMITER.record_failure(ip)
                self._send_json(401, {"ok": False, "error": "Invalid Admin ID or Password."})
                return
            if admin.get("is_owner"):
                p2 = body.get("password2")
                if p2 is not None and str(p2) != "":
                    if not PORTAL_DB.verify_admin_password2(admin["id"], str(p2)):
                        RATE_LIMITER.record_failure(ip)
                        self._send_json(401, {"ok": False, "error": "Invalid 2nd Master Password."})
                        return
                else:
                    RATE_LIMITER.reset(ip)
                    preauth = create_session_token(
                        {"aid": admin["id"], "admin_id": admin["admin_id"], "role": admin["role"], "is_owner": True, "stage": "p2_pending"},
                        SESSION_SECRET,
                        ttl_seconds=300,
                    )
                    self._send_json(200, {"ok": True, "requires_password2": True, "preauth_token": preauth, "admin": admin})
                    return
            RATE_LIMITER.reset(ip)
            token = create_session_token(
                {"aid": admin["id"], "admin_id": admin["admin_id"], "role": admin["role"], "is_owner": bool(admin.get("is_owner"))},
                SESSION_SECRET,
            )
            self._send_json(
                200,
                {"ok": True, "requires_password2": False, "token": token, "admin": admin},
                extra_headers=[self._session_cookie_header(token, cookie_name=ADMIN_SESSION_COOKIE)],
            )
            return

        if path == "/api/admin/verify-p2":
            ip = self._client_ip()
            if not RATE_LIMITER.is_allowed(ip):
                self._send_json(429, {"ok": False, "error": "Too many failed attempts. Try again later."})
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            preauth_tok = str(body.get("preauth_token", "")).strip() or self._extract_token(ADMIN_SESSION_COOKIE)
            payload = verify_session_token(preauth_tok, SESSION_SECRET)
            if not payload or payload.get("aid") is None or payload.get("stage") != "p2_pending":
                self._send_json(401, {"ok": False, "error": "Session expired. Please sign in again."})
                return
            pw2 = str(body.get("password2", ""))
            if not PORTAL_DB.verify_admin_password2(int(payload["aid"]), pw2):
                RATE_LIMITER.record_failure(ip)
                self._send_json(401, {"ok": False, "error": "Invalid 2nd Master Password."})
                return
            RATE_LIMITER.reset(ip)
            admin = PORTAL_DB.get_admin_public(int(payload["aid"]))
            if not admin:
                self._send_json(404, {"ok": False, "error": "Admin account not found."})
                return
            token = create_session_token(
                {"aid": admin["id"], "admin_id": admin["admin_id"], "role": admin["role"], "is_owner": bool(admin.get("is_owner"))},
                SESSION_SECRET,
            )
            self._send_json(
                200,
                {"ok": True, "token": token, "admin": admin},
                extra_headers=[self._session_cookie_header(token, cookie_name=ADMIN_SESSION_COOKIE)],
            )
            return

        if path == "/api/admin/recover":
            try:
                body = self._read_json_body(max_bytes=16_384)
                new_pw = str(body.get("new_password", ""))
                validate_password_strength(new_pw)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            ok = PORTAL_DB.recover_admin_password(
                str(body.get("admin_id", "")),
                str(body.get("recovery_code", "")),
                new_pw,
            )
            if not ok:
                self._send_json(401, {"ok": False, "error": "Invalid Admin ID or recovery code."})
                return
            self._send_json(200, {"ok": True, "message": "Admin password reset successfully."})
            return

        if path == "/api/admin/backup-db":
            if not self._require_admin():
                return
            res = HYBRID_STORAGE.backup_database_file(DB_PATH)
            self._send_json(200, {"ok": True, "backup": res})
            return

        if path == "/api/admin/manage-admins":
            owner = self._require_owner()
            if not owner:
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
                npw = str(body.get("new_password", "") or "")
                npw2 = str(body.get("new_password2", "") or "")
                if npw:
                    validate_password_strength(npw)
                if npw2:
                    validate_password_strength(npw2)
                updated = PORTAL_DB.update_admin_credentials(
                    str(body.get("target_admin_id", "")),
                    new_admin_id=body.get("new_admin_id"),
                    new_password=npw or None,
                    new_password2=npw2 or None,
                )
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            if not updated:
                self._send_json(404, {"ok": False, "error": "Target admin not found."})
                return
            self._send_json(200, {"ok": True, "admin": updated})
            return

        if path == "/api/admin/impersonate":
            owner = self._require_owner()
            if not owner:
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                cid = int(body.get("customer_id", 0))
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid customer_id"})
                return
            cust = PORTAL_DB.get_customer_public(cid)
            if not cust or not cust.get("is_active"):
                self._send_json(404, {"ok": False, "error": "Active customer not found"})
                return
            ctok = create_session_token({"cid": cust["id"], "uid": cust["user_id"]}, SESSION_SECRET)
            self._send_json(
                200,
                {"ok": True, "token": ctok, "customer": cust},
                extra_headers=[self._session_cookie_header(ctok, cookie_name=SESSION_COOKIE)],
            )
            return

        if path.startswith("/api/admin/tasks/") and path.endswith("/complete"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            if len(parts) != 5 or not parts[3].isdigit():
                self._send_json(400, {"ok": False, "error": "Invalid task ID"})
                return
            ok = PORTAL_DB.complete_task(int(parts[3]), "completed")
            self._send_json(200, {"ok": ok})
            return

        if path == "/api/admin/tasks":
            if not self._require_admin():
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                cid_raw = body.get("customer_id")
                t = PORTAL_DB.add_task(
                    title=str(body.get("title", "")),
                    due_date=str(body.get("due_date", "")),
                    amount=float(body.get("amount", 0) or 0),
                    discount=float(body.get("discount", 0) or 0),
                    gst_pct=float(body.get("gst_pct", 0) or 0),
                    customer_id=int(cid_raw) if cid_raw not in (None, "", 0, "0") else None,
                )
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(201, {"ok": True, "task": t})
            return

        if path == "/api/admin/payments":
            if not self._require_admin():
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                cid_raw = body.get("customer_id")
                p = PORTAL_DB.add_payment(
                    amount=float(body.get("amount", 0) or 0),
                    note=str(body.get("note", "")),
                    paid_date=str(body.get("paid_date", "")),
                    customer_id=int(cid_raw) if cid_raw not in (None, "", 0, "0") else None,
                )
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(201, {"ok": True, "payment": p})
            return

        if path == "/api/admin/categories":
            if not self._require_owner():
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                cat = PORTAL_DB.add_category(str(body.get("name", "")))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(201, {"ok": True, "category": cat, "categories": PORTAL_DB.list_categories()})
            return

        if path.startswith("/api/admin/customers/") and path.endswith("/photo"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            if len(parts) != 5 or not parts[3].isdigit():
                self._send_json(400, {"ok": False, "error": "Invalid customer ID"})
                return
            cid = int(parts[3])
            cust = PORTAL_DB.get_customer_public(cid)
            if not cust:
                self._send_json(404, {"ok": False, "error": "Customer not found"})
                return
            try:
                body = self._read_json_body(max_bytes=4 * 1024 * 1024)
                photo_b64 = str(body.get("photo_base64", "")).strip()
                if not photo_b64.startswith("data:image/"):
                    raise ValueError("Invalid image data URL.")
                PORTAL_DB.set_customer_photo(cid, photo_b64)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "photo_base64": photo_b64})
            return

        if path.startswith("/api/admin/customers/") and path.endswith("/upload"):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            if len(parts) != 5 or not parts[3].isdigit():
                self._send_json(400, {"ok": False, "error": "Invalid customer ID"})
                return
            cid = int(parts[3])
            cust = PORTAL_DB.get_customer_public(cid)
            if not cust:
                self._send_json(404, {"ok": False, "error": "Customer not found"})
                return
            try:
                body = self._read_json_body(max_bytes=MAX_UPLOAD_BYTES * 2)
                filename = str(body.get("filename", "")).strip()
                title = str(body.get("title", "")).strip() or filename
                category = str(body.get("category", "General")).strip() or "General"
                content_b64 = str(body.get("content_base64", "")).strip()
                if "," in content_b64 and content_b64.startswith("data:"):
                    content_b64 = content_b64.split(",", 1)[1]
                ext = validate_upload_extension(filename)
                raw = base64.b64decode(content_b64, validate=True)
                if not raw:
                    raise ValueError("Uploaded file is empty.")
                if len(raw) > MAX_UPLOAD_BYTES:
                    raise ValueError(f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
                doc = PORTAL_DB.add_document(
                    customer_id=cid,
                    title=title,
                    category=category,
                    original_name=filename,
                    ext=ext,
                    data=raw,
                    uploaded_by="admin",
                    sub_category=str(body.get("sub_category", "")),
                    issue_date=str(body.get("issue_date", "")),
                    expiry_date=str(body.get("expiry_date", "")),
                )
                def _on_tg_done(f1: str, f2: str, duid: str = doc["doc_uid"]) -> None:
                    PORTAL_DB.set_document_cloud_refs(duid, f1, f2)
                    _async_backup_db()

                HYBRID_STORAGE.store_async(
                    customer_id=cid,
                    doc_uid=doc["doc_uid"],
                    ext=ext,
                    filename=filename,
                    data=raw,
                    on_synced=_on_tg_done,
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Upload failed: {exc}"})
                return
            PORTAL_DB.log_audit(
                customer_id=cid,
                user_id=cust["user_id"],
                action="admin_upload",
                detail=f"{doc['doc_uid']} ({doc['original_name']})",
                ip_addr=self._client_ip(),
            )
            self._send_json(201, {"ok": True, "document": doc})
            return

        if path.startswith("/api/admin/customers/") and (path.endswith("/delete") or path.endswith("/restore")):
            if not self._require_admin():
                return
            parts = path.strip("/").split("/")
            if len(parts) != 5 or not parts[3].isdigit():
                self._send_json(400, {"ok": False, "error": "Invalid customer ID"})
                return
            cid = int(parts[3])
            ok = PORTAL_DB.soft_delete_customer(cid) if parts[4] == "delete" else PORTAL_DB.restore_customer(cid)
            self._send_json(200, {"ok": ok})
            return

        if path == "/api/admin/bootstrap":
            if not self._require_admin():
                return
            boot = PORTAL_DB.get_admin_bootstrap()
            boot["ok"] = True
            boot["storage"] = HYBRID_STORAGE.status()
            self._send_json(200, boot)
            return

        if path == "/api/admin/customers":
            if not self._require_admin():
                return
            try:
                body = self._read_json_body(max_bytes=32_768)
                pw = str(body.get("password", ""))
                validate_password_strength(pw)
                cust = PORTAL_DB.create_customer(
                    user_id=str(body.get("user_id", "")),
                    full_name=str(body.get("full_name", "")),
                    password=pw,
                    phone=str(body.get("phone", "")),
                    email=str(body.get("email", "")),
                    address=str(body.get("address", "")),
                    dob=str(body.get("dob", "")),
                    blood_group=str(body.get("blood_group", "")),
                    tier=str(body.get("tier", "VERIFIED MEMBER")),
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(409, {"ok": False, "error": f"Could not create customer: {exc}"})
                return
            self._send_json(201, {"ok": True, "customer": cust})
            return

        self._send_json(404, {"ok": False, "error": "Endpoint not found"})

    def do_PUT(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/documents/"):
            cust = self._require_customer()
            if not cust:
                return
            doc_uid = path.strip("/").split("/")[-1]
            existing = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not existing:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
                updated = PORTAL_DB.update_document_meta(
                    doc_uid,
                    title=body.get("title"),
                    category=body.get("category"),
                    sub_category=body.get("sub_category"),
                    issue_date=body.get("issue_date"),
                    expiry_date=body.get("expiry_date"),
                )
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "document": updated})
            return
        if path.startswith("/api/admin/customers/"):
            if not self._require_owner():
                return
            parts = path.strip("/").split("/")
            if len(parts) != 4 or not parts[3].isdigit():
                self._send_json(400, {"ok": False, "error": "Invalid customer ID"})
                return
            cid = int(parts[3])
            try:
                body = self._read_json_body(max_bytes=32_768)
                new_pw = str(body.get("new_password", "") or "")
                if new_pw:
                    validate_password_strength(new_pw)
                updated = PORTAL_DB.update_customer_by_admin(
                    cid,
                    user_id=body.get("user_id"),
                    full_name=body.get("full_name"),
                    phone=body.get("phone"),
                    email=body.get("email"),
                    address=body.get("address"),
                    dob=body.get("dob"),
                    blood_group=body.get("blood_group"),
                    tier=body.get("tier"),
                    new_password=new_pw or None,
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(409, {"ok": False, "error": f"Update failed: {exc}"})
                return
            if not updated:
                self._send_json(404, {"ok": False, "error": "Customer not found"})
                return
            self._send_json(200, {"ok": True, "customer": updated})
            return
        self._send_json(404, {"ok": False, "error": "Endpoint not found"})

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/documents/"):
            cust = self._require_customer()
            if not cust:
                return
            doc_uid = path.strip("/").split("/")[-1]
            ok = PORTAL_DB.delete_document_for_customer(cust["id"], doc_uid)
            if not ok:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="delete",
                detail=doc_uid,
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, "deleted": doc_uid})
            return
        self._send_json(404, {"ok": False, "error": "Endpoint not found"})

    def _serve_static(self, filename: str) -> None:
        fpath = (STATIC_DIR / filename).resolve()
        if fpath.parent != STATIC_DIR.resolve() or not fpath.is_file():
            self._send_json(404, {"ok": False, "error": "Asset not found"})
            return
        ctype = CONTENT_TYPES.get(fpath.suffix.lower(), "application/octet-stream")
        raw = fpath.read_bytes()
        use_gzip = len(raw) >= 512 and "gzip" in self.headers.get("Accept-Encoding", "").lower()
        if use_gzip:
            raw = gzip.compress(raw, compresslevel=5)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "public, max-age=30, must-revalidate")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(raw)


def _async_backup_db() -> None:
    """Best-effort encrypted portal.db snapshot upload to both Telegram channels."""
    import threading
    threading.Thread(target=lambda: HYBRID_STORAGE.backup_database_file(DB_PATH), daemon=True).start()


def main() -> None:
    admins = PORTAL_DB.ensure_default_admins()
    print(f"[portal] Dual Admin IDs ready: {', '.join(a['admin_id'] for a in admins)}", flush=True)
    print(f"[portal] Storage status: {HYBRID_STORAGE.status()}", flush=True)
    if os.environ.get("PORTAL_SEED_DEMO", "1") == "1":
        demo = PORTAL_DB.ensure_demo_customer()
        if demo:
            print(f"[portal] Demo account ready -> User ID: {demo['user_id']} | Password: demo1234")
    host = os.environ.get("PORTAL_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", os.environ.get("PORTAL_PORT", "8080")))
    print(f"[portal] Admin API Key stored in {DATA_DIR / '.admin_key'}")
    print(f"[portal] Serving Customer Desk Pro Cloud Portal on http://{host}:{port}")
    server = ThreadingHTTPServer((host, port), PortalHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[portal] Shutting down cleanly...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
