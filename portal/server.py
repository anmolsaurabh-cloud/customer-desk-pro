"""Customer Desk Pro — Hardened Cloud Customer Portal Server (v3.0.0).

Security Highlights:
- AES-256-GCM (CDP2) encrypted document vault + encrypted customer PII columns
- PBKDF2-HMAC-SHA256 (260k) password & recovery code hashing
- Session token revocation (per-user/admin token_version + JTI logout blacklist)
- Multi-key (IP + Account) rate limiting across login, P2, recovery, forgot, and signup
- Strict CSP (`script-src 'self'`), CSRF origin verification, anti-SVG XSS, magic-byte validation
- Per-customer Categories (add/delete) & Editable Profile w/ Custom Fields & Locked Core Fields
"""

from __future__ import annotations

import base64
import gzip
import hmac
import io
import json
import os
import sys
import urllib.parse
import zipfile
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portal.crypto_vault import encryption_backend_info
from portal.database import PortalDatabase
from portal.doc_processor import (
    compress_multipage_pdf_document,
    normalize_image_exif,
    process_image_document,
    render_pdf_page_png,
)
from portal.security import (
    CONTENT_TYPES,
    MAX_UPLOAD_BYTES,
    LoginRateLimiter,
    SessionRevocationStore,
    create_session_token,
    load_or_create_secret,
    sanitize_plain_text,
    validate_file_magic,
    validate_password_strength,
    validate_raster_data_url,
    validate_upload_extension,
    verify_session_token,
)
from portal.telegram_storage import HybridVaultStorage

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.environ.get("PORTAL_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "portal.db"
STORAGE_DIR = DATA_DIR / "vault"

SESSION_COOKIE = "cdp_session"
ADMIN_SESSION_COOKIE = "cdp_admin_session"
IS_SECURE_COOKIE = os.environ.get("PORTAL_SECURE_COOKIE", "0").strip().lower() in ("1", "true", "yes")
ALLOW_PUBLIC_REGISTER = os.environ.get("PORTAL_ALLOW_PUBLIC_REGISTER", "0").strip().lower() in ("1", "true", "yes")
TRUST_PROXY = os.environ.get("PORTAL_TRUST_PROXY", "0").strip().lower() in ("1", "true", "yes")

# Keep env-provided keys out of portal_settings so a DB leak alone cannot expose them.
_ENV_VAULT_KEY = os.environ.get("PORTAL_VAULT_KEY", "").strip()
_ENV_SECRET_KEY = os.environ.get("PORTAL_SECRET_KEY", "").strip()

VAULT_KEY = _ENV_VAULT_KEY or load_or_create_secret("PORTAL_VAULT_KEY", DATA_DIR / ".vault_key")
PORTAL_DB = PortalDatabase(DB_PATH, STORAGE_DIR, pii_key=VAULT_KEY)
SESSION_SECRET = _ENV_SECRET_KEY or PORTAL_DB.get_or_create_setting(
    "session_secret", lambda: load_or_create_secret("PORTAL_SECRET_KEY", DATA_DIR / ".session_secret")
)
ADMIN_API_KEY = load_or_create_secret("PORTAL_ADMIN_KEY", DATA_DIR / ".admin_key")
HYBRID_STORAGE = HybridVaultStorage(STORAGE_DIR, vault_key=VAULT_KEY)
RATE_LIMITER = LoginRateLimiter(max_attempts=8, window_seconds=300)
RECOVERY_LIMITER = LoginRateLimiter(max_attempts=5, window_seconds=600)
REVOCATION_STORE = SessionRevocationStore()


class PortalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    server_version = "CustomerDeskPortal/3.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("PORTAL_QUIET", "0") != "1":
            super().log_message(fmt, *args)

    # ── Helpers ─────────────────────────────────────────────────────────────

    def _client_ip(self) -> str:
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "").strip()
            if fwd:
                # Take the rightmost hop added by the trusted edge proxy, not client-spoofable leftmost value.
                parts = [p.strip() for p in fwd.split(",") if p.strip()]
                if parts:
                    return parts[-1]
        return self.client_address[0] if self.client_address else "unknown"

    def _is_https_request(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").lower().strip()
        return IS_SECURE_COOKIE or proto == "https"

    def _send_security_headers(self, *, sandbox_doc: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if sandbox_doc:
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'")
        else:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'",
            )
        if self._is_https_request():
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    def _check_csrf(self) -> bool:
        """Enforce same-origin check on cookie-authenticated mutations (Bearer/API-key clients exempt)."""
        auth = self.headers.get("Authorization", "").strip()
        adm_key = self.headers.get("X-Admin-Key", "").strip()
        if auth.lower().startswith("bearer ") or adm_key:
            return True
        if not self.headers.get("Cookie", ""):
            return True
        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sfs == "cross-site":
            self._send_json(403, {"ok": False, "error": "Blocked cross-site request (CSRF protection)."})
            return False
        host = (self.headers.get("Host") or "").strip().lower()
        origin = (self.headers.get("Origin") or "").strip()
        if origin and host:
            parsed_o = urllib.parse.urlparse(origin)
            if parsed_o.netloc.lower() != host:
                self._send_json(403, {"ok": False, "error": "Origin mismatch (CSRF protection)."})
                return False
        return True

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
        sandbox_doc: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        if disposition:
            self.send_header("Content-Disposition", disposition)
        self._send_security_headers(sandbox_doc=sandbox_doc)
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self, max_bytes: int = MAX_UPLOAD_BYTES * 2) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > max_bytes:
            raise ValueError(f"Request body exceeds {max_bytes // (1024 * 1024)} MB limit")
        raw = self.rfile.read(length)
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict):
            raise ValueError("JSON body must be an object.")
        return obj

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
        if not payload or REVOCATION_STORE.is_revoked(str(payload.get("jti", ""))):
            return None
        cid = payload.get("cid")
        if cid is None:
            return None
        cust = PORTAL_DB.get_customer_public(int(cid))
        if not cust or not cust.get("is_active"):
            return None
        if int(payload.get("tv", 1)) != int(cust.get("token_version", 1)):
            return None
        is_owner_imp = False
        if payload.get("is_owner_imp") and payload.get("imp_aid") is not None:
            adm = PORTAL_DB.get_admin_public(int(payload["imp_aid"]))
            if adm and adm.get("is_owner") and int(payload.get("imp_tv", 1)) == int(adm.get("token_version", 1)):
                is_owner_imp = True
        cust = dict(cust)
        cust["_is_owner_impersonation"] = is_owner_imp
        return cust

    @staticmethod
    def _clean_customer(cust: dict[str, Any]) -> dict[str, Any]:
        out = dict(cust)
        out.pop("_is_owner_impersonation", None)
        return out

    def _unlocked_scopes_for_customer(self, cust: dict[str, Any], parsed_query: str = "") -> tuple[bool, set[tuple[str, str]]]:
        if cust.get("_is_owner_impersonation"):
            return True, set()
        raw_tokens: list[str] = []
        single_hdr = self.headers.get("X-Folder-Token", "").strip()
        if single_hdr:
            raw_tokens.append(single_hdr)
        multi_hdr = self.headers.get("X-Folder-Tokens", "").strip()
        if multi_hdr:
            if multi_hdr.startswith("["):
                try:
                    arr = json.loads(multi_hdr)
                    if isinstance(arr, list):
                        raw_tokens.extend(str(x).strip() for x in arr if str(x).strip())
                except Exception:
                    pass
            else:
                raw_tokens.extend(t.strip() for t in multi_hdr.split(",") if t.strip())
        if parsed_query:
            qs = urllib.parse.parse_qs(parsed_query)
            for t in qs.get("ftok", []):
                if str(t).strip():
                    raw_tokens.append(str(t).strip())

        scopes: set[tuple[str, str]] = set()
        for tok in raw_tokens:
            p = verify_session_token(tok, SESSION_SECRET)
            if not p or p.get("ft") != 1:
                continue
            if int(p.get("cid", -1)) != int(cust["id"]):
                continue
            if REVOCATION_STORE.is_revoked(str(p.get("jti", ""))):
                continue
            scopes.add((str(p.get("cat", "")).strip().lower(), str(p.get("sub", "")).strip().lower()))
        return False, scopes

    def _doc_is_accessible(
        self,
        cust: dict[str, Any],
        doc: dict[str, Any],
        owner_all: bool,
        scopes: set[tuple[str, str]],
    ) -> bool:
        if owner_all:
            return True
        locks = PORTAL_DB.get_customer_folder_locks(cust["id"])
        cat_low = str(doc.get("category") or "General").strip().lower()
        sub_low = str(doc.get("sub_category") or "").strip().lower()
        locked_cats = {c.lower() for c in locks.get("categories", [])}
        if cat_low in locked_cats and (cat_low, "") not in scopes:
            return False
        if sub_low:
            for k, subs in (locks.get("sub_categories") or {}).items():
                if k.lower() == cat_low and sub_low in {s.lower() for s in subs}:
                    if (cat_low, sub_low) not in scopes:
                        return False
        return True

    def _filter_docs_and_counts(
        self,
        cust: dict[str, Any],
        docs: list[dict[str, Any]],
        owner_all: bool,
        scopes: set[tuple[str, str]],
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        if owner_all:
            return docs, {}
        visible: list[dict[str, Any]] = []
        locked_counts: dict[str, int] = {}
        for d in docs:
            if self._doc_is_accessible(cust, d, owner_all, scopes):
                visible.append(d)
            else:
                cat = str(d.get("category") or "General")
                locked_counts[cat] = locked_counts.get(cat, 0) + 1
        return visible, locked_counts

    def _require_customer(self) -> dict[str, Any] | None:
        cust = self._current_customer()
        if not cust:
            self._send_json(401, {"ok": False, "error": "Authentication required. Please sign in."})
            return None
        return cust

    def _current_admin(self) -> dict[str, Any] | None:
        provided = self.headers.get("X-Admin-Key", "").strip()
        if provided and hmac.compare_digest(provided, ADMIN_API_KEY):
            return {"id": 0, "admin_id": "API-KEY", "display_name": "API Key", "role": "backup_admin", "is_owner": True, "token_version": 1}
        token = self._extract_token(ADMIN_SESSION_COOKIE)
        payload = verify_session_token(token, SESSION_SECRET)
        if not payload or payload.get("aid") is None or payload.get("stage") == "p2_pending":
            return None
        if REVOCATION_STORE.is_revoked(str(payload.get("jti", ""))):
            return None
        adm = PORTAL_DB.get_admin_public(int(payload["aid"]))
        if not adm or int(payload.get("tv", 1)) != int(adm.get("token_version", 1)):
            return None
        return adm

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
            self._send_json(403, {"ok": False, "error": "Owner permission is required for this action."})
            return None
        return adm

    def _session_cookie_header(self, token: str, clear: bool = False, cookie_name: str = SESSION_COOKIE, max_age: int = 604800) -> tuple[str, str]:
        if clear:
            val = f"{cookie_name}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        else:
            val = f"{cookie_name}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={int(max_age)}"
        if self._is_https_request():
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
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": "customer-desk-portal",
                    "version": "4.2.3",
                    "encryption": encryption_backend_info(),
                },
            )
            return

        if path == "/api/auth/config":
            self._send_json(
                200,
                {
                    "ok": True,
                    "public_register_enabled": ALLOW_PUBLIC_REGISTER,
                    "version": "4.2.3",
                    "encryption": encryption_backend_info(),
                },
            )
            return

        if path == "/api/app/runtime-config":
            self._send_json(
                200,
                {
                    "ok": True,
                    "version": "4.2.3",
                    "themes": [
                        {"id": "frost-obsidian", "name": "Frost Obsidian", "dark": True},
                        {"id": "crystal-mist", "name": "Crystal Mist", "dark": False},
                        {"id": "aurora-velvet", "name": "Aurora Velvet", "dark": True},
                        {"id": "emerald-glass", "name": "Emerald Glass", "dark": True},
                    ],
                    "default_theme": os.environ.get("PORTAL_DEFAULT_THEME", "frost-obsidian"),
                    "max_upload_mb": 20,
                    "min_password_length": 8,
                    "features": {
                        "user_categories": True,
                        "user_subcategories": True,
                        "view_modes": ["grid", "tile", "list"],
                        "multi_select": True,
                        "in_app_updater": True,
                    },
                    "announcement": os.environ.get("PORTAL_ANNOUNCEMENT", ""),
                },
            )
            return

        if path == "/api/desktop/patch-manifest":
            manifest_path = DATA_DIR / "hotpatch_manifest.json"
            if manifest_path.is_file():
                try:
                    raw_m = json.loads(manifest_path.read_text(encoding="utf-8"))
                    self._send_json(200, {"ok": True, "manifest": raw_m})
                    return
                except Exception:
                    pass
            self._send_json(
                200,
                {
                    "ok": True,
                    "manifest": {
                        "app_version": "4.2.3",
                        "patches": [],
                    },
                },
            )
            return

        if path == "/api/customer/bootstrap":
            cust = self._require_customer()
            if not cust:
                return
            boot = PORTAL_DB.get_customer_bootstrap(cust["id"])
            if not boot:
                self._send_json(404, {"ok": False, "error": "Customer not found"})
                return
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            vis_docs, locked_counts = self._filter_docs_and_counts(cust, list(boot.get("documents") or []), owner_all, scopes)
            boot["customer"] = self._clean_customer(cust)
            boot["documents"] = vis_docs
            boot["locked_doc_counts"] = locked_counts
            boot["owner_unlocked_all"] = owner_all
            boot["folder_locks"] = boot.get("folder_locks") or PORTAL_DB.get_customer_folder_locks(cust["id"])
            boot["ok"] = True
            boot["version"] = "4.2.3"
            boot["encryption"] = encryption_backend_info()
            self._send_json(200, boot)
            return

        if path == "/api/me/workspace-items":
            cust = self._require_customer()
            if not cust:
                return
            self._send_json(200, {"ok": True, "items": PORTAL_DB.list_workspace_items(cust["id"])})
            return

        if path == "/api/me":
            cust = self._require_customer()
            if not cust:
                return
            docs = PORTAL_DB.list_documents_for_customer(cust["id"])
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            vis_docs, locked_counts = self._filter_docs_and_counts(cust, docs, owner_all, scopes)
            logs = PORTAL_DB.list_audit_for_customer(cust["id"], limit=20)
            cats = PORTAL_DB.list_customer_categories(cust["id"])
            sub_cats = PORTAL_DB.list_customer_sub_categories_map(cust["id"])
            self._send_json(
                200,
                {
                    "ok": True,
                    "customer": self._clean_customer(cust),
                    "categories": cats,
                    "sub_categories": sub_cats,
                    "folder_locks": PORTAL_DB.get_customer_folder_locks(cust["id"]),
                    "owner_unlocked_all": owner_all,
                    "locked_doc_counts": locked_counts,
                    "doc_count": len(docs),
                    "total_bytes": sum(d["size_bytes"] for d in docs),
                    "recent_activity": logs,
                },
            )
            return

        if path == "/api/me/categories":
            cust = self._require_customer()
            if not cust:
                return
            self._send_json(
                200,
                {
                    "ok": True,
                    "categories": PORTAL_DB.list_customer_categories(cust["id"]),
                    "sub_categories": PORTAL_DB.list_customer_sub_categories_map(cust["id"]),
                    "folder_locks": PORTAL_DB.get_customer_folder_locks(cust["id"]),
                },
            )
            return

        if path == "/api/documents":
            cust = self._require_customer()
            if not cust:
                return
            docs = PORTAL_DB.list_documents_for_customer(cust["id"])
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            vis_docs, locked_counts = self._filter_docs_and_counts(cust, docs, owner_all, scopes)
            self._send_json(
                200,
                {
                    "ok": True,
                    "documents": vis_docs,
                    "locked_doc_counts": locked_counts,
                    "folder_locks": PORTAL_DB.get_customer_folder_locks(cust["id"]),
                    "owner_unlocked_all": owner_all,
                },
            )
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
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            if not self._doc_is_accessible(cust, doc, owner_all, scopes):
                self._send_json(423, {"ok": False, "locked": True, "error": "Protected folder is locked. Enter folder password to open."})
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
                self._send_bytes(200, png_bytes, "image/png", cache="no-store")
                return
            norm_raw = normalize_image_exif(raw, doc["ext"])
            ctype = CONTENT_TYPES.get(doc["ext"].lower(), "application/octet-stream")
            self._send_bytes(200, norm_raw, ctype, cache="no-store", sandbox_doc=True)
            return

        if path.startswith("/api/documents/") and (path.endswith("/view") or path.endswith("/download") or path.endswith("/file")):
            cust = self._require_customer()
            if not cust:
                return
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            doc_uid, mode = parts[2], parts[3]
            if mode == "file":
                qs = urllib.parse.parse_qs(parsed.query)
                mode = "download" if (qs.get("download") or ["0"])[0] == "1" else "view"
            doc = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not doc:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            if not self._doc_is_accessible(cust, doc, owner_all, scopes):
                self._send_json(423, {"ok": False, "locked": True, "error": "Protected folder is locked. Enter folder password to access."})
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
            safe_name = doc["original_name"].replace('"', "").replace("\r", "").replace("\n", "")
            disp = f'inline; filename="{safe_name}"' if mode == "view" else f'attachment; filename="{safe_name}"'
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="view" if mode == "view" else "download",
                detail=f"{doc['doc_uid']} ({doc['original_name']})",
                ip_addr=self._client_ip(),
            )
            self._send_bytes(200, raw, ctype, disposition=disp, sandbox_doc=(mode == "view" and doc["ext"].lower() == ".txt"))
            return

        if path == "/api/admin/me":
            adm = self._current_admin()
            if not adm:
                self._send_json(403, {"ok": False, "error": "Admin authentication required."})
                return
            self._send_json(200, {"ok": True, "admin": adm})
            return

        if path == "/api/admin/security-status":
            if not self._require_admin():
                return
            self._send_json(
                200,
                {
                    "ok": True,
                    "warnings": PORTAL_DB.get_admin_security_warnings(),
                    "encryption": encryption_backend_info(),
                    "public_register_enabled": ALLOW_PUBLIC_REGISTER,
                    "vault_key_env": bool(_ENV_VAULT_KEY),
                    "secret_key_env": bool(_ENV_SECRET_KEY),
                },
            )
            return

        if path == "/api/categories":
            cust = self._current_customer()
            if cust:
                cats = PORTAL_DB.list_customer_categories(cust["id"])
            else:
                cats = PORTAL_DB.list_categories()
            self._send_json(200, {"ok": True, "categories": cats, "sub_categories": PORTAL_DB.list_sub_categories_map()})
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
            boot["security_warnings"] = PORTAL_DB.get_admin_security_warnings()
            self._send_json(200, boot)
            return

        if path == "/api/admin/customers":
            if not self._require_admin():
                return
            self._send_json(
                200,
                {
                    "ok": True,
                    "customers": PORTAL_DB.list_customers(),
                    "storage": HYBRID_STORAGE.status(),
                    "categories": PORTAL_DB.list_all_categories_union(),
                    "sub_categories": PORTAL_DB.list_sub_categories_map(),
                    "security_warnings": PORTAL_DB.get_admin_security_warnings(),
                },
            )
            return

        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path in ("/admin", "/admin/"):
            self._serve_static("admin.html")
            return
        if path in ("/styles.css", "/app.js", "/admin.js", "/logo.svg"):
            self._serve_static(path.lstrip("/"))
            return
        if path.startswith("/modules/") and path.endswith(".js"):
            self._serve_static(path.lstrip("/"))
            return
        if path.startswith("/fonts/") and (path.endswith(".ttf") or path.endswith(".woff2")):
            self._serve_static(path.lstrip("/"))
            return

        self._send_json(404, {"ok": False, "error": "Endpoint not found"})

    def do_POST(self) -> None:
        if not self._check_csrf():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/auth/register":
            if not ALLOW_PUBLIC_REGISTER:
                self._send_json(403, {"ok": False, "error": "Self-registration is currently disabled. Please contact support for account creation."})
                return
            ip = self._client_ip()
            if not RECOVERY_LIMITER.is_allowed(f"reg:{ip}"):
                self._send_json(429, {"ok": False, "error": "Too many registration attempts. Please try again later."})
                return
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
                    father_name=str(body.get("father_name", "")),
                    mother_name=str(body.get("mother_name", "")),
                )
            except ValueError as exc:
                RECOVERY_LIMITER.record_failure(f"reg:{ip}")
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                RECOVERY_LIMITER.record_failure(f"reg:{ip}")
                self._send_json(409, {"ok": False, "error": f"Account already exists or invalid: {exc}"})
                return
            token = create_session_token({"cid": cust["id"], "uid": cust["user_id"], "tv": cust["token_version"]}, SESSION_SECRET)
            self._send_json(
                201,
                {"ok": True, "token": token, "customer": cust},
                extra_headers=[self._session_cookie_header(token)],
            )
            return

        if path == "/api/auth/forgot":
            ip = self._client_ip()
            if not RECOVERY_LIMITER.is_allowed(f"fg:{ip}"):
                self._send_json(429, {"ok": False, "error": "Too many reset requests. Please try again later."})
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                uid = sanitize_plain_text(body.get("user_id", ""), max_len=40)
                phone = sanitize_plain_text(body.get("phone", ""), max_len=40)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON"})
                return
            RECOVERY_LIMITER.record_failure(f"fg:{ip}")
            PORTAL_DB.log_audit(
                customer_id=None,
                user_id=uid or "unknown",
                action="password_reset_request",
                detail=f"Phone: {phone or 'N/A'}",
                ip_addr=ip,
            )
            self._send_json(200, {"ok": True, "message": "Password reset request submitted. Support will assist you shortly."})
            return

        if path == "/api/auth/unified-recover":
            ip = self._client_ip()
            try:
                body = self._read_json_body(max_bytes=16_384)
                acc_id = sanitize_plain_text(body.get("account_id", ""), max_len=40)
                proof = str(body.get("proof", "")).strip()
                new_pw = str(body.get("new_password", "") or "")
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            ip_key = f"rec_ip:{ip}"
            acct_key = f"rec_u:{acc_id.upper()}" if acc_id else ""
            if not RECOVERY_LIMITER.is_allowed(ip_key, acct_key):
                self._send_json(429, {"ok": False, "error": "Too many recovery attempts. Please wait a few minutes."})
                return
            if not acc_id:
                self._send_json(400, {"ok": False, "error": "Account ID is required."})
                return
            if new_pw and proof:
                try:
                    validate_password_strength(new_pw)
                    if PORTAL_DB.recover_admin_password(acc_id, proof, new_pw):
                        RECOVERY_LIMITER.reset(ip_key, acct_key)
                        self._send_json(200, {"ok": True, "reset": True, "message": "Password updated successfully. You may now sign in."})
                        return
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return
            RECOVERY_LIMITER.record_failure(ip_key, acct_key)
            PORTAL_DB.log_audit(
                customer_id=None,
                user_id=acc_id,
                action="password_reset_request",
                detail=f"Contact/Proof provided ({len(proof)} chars)",
                ip_addr=ip,
            )
            self._send_json(200, {"ok": True, "reset": False, "message": "Recovery request received. If your backup key was valid or after verification, access will be restored."})
            return

        if path == "/api/auth/login":
            ip = self._client_ip()
            try:
                body = self._read_json_body(max_bytes=16_384)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            user_id = sanitize_plain_text(body.get("user_id", ""), max_len=40)
            password = str(body.get("password", ""))
            acct_key = f"cust:{user_id.upper()}" if user_id else ""
            ip_key = f"ip:{ip}"
            if not RATE_LIMITER.is_allowed(ip_key, acct_key):
                self._send_json(429, {"ok": False, "error": "Too many failed login attempts. Try again in 5 minutes."})
                return
            cust = PORTAL_DB.authenticate(user_id, password)
            if not cust:
                RATE_LIMITER.record_failure(ip_key, acct_key)
                PORTAL_DB.log_audit(
                    customer_id=None,
                    user_id=user_id or "unknown",
                    action="login_failed",
                    detail="Invalid credentials",
                    ip_addr=ip,
                )
                self._send_json(401, {"ok": False, "error": "Invalid User ID or Password."})
                return
            RATE_LIMITER.reset(ip_key, acct_key)
            token = create_session_token({"cid": cust["id"], "uid": cust["user_id"], "tv": cust["token_version"]}, SESSION_SECRET)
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
            tok = self._extract_token(SESSION_COOKIE)
            payload = verify_session_token(tok, SESSION_SECRET)
            if payload:
                REVOCATION_STORE.revoke(str(payload.get("jti", "")), payload.get("exp", 0))
            self._send_json(200, {"ok": True}, extra_headers=[self._session_cookie_header("", clear=True)])
            return

        if path == "/api/me/categories":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                cat_name = str(body.get("name", ""))
                cats = PORTAL_DB.add_customer_category(cust["id"], cat_name)
                folder_pw = str(body.get("folder_password", "") or "")
                folder_tok = ""
                if folder_pw:
                    PORTAL_DB.set_folder_lock(cust["id"], cat_name, action="set", new_password=folder_pw, bypass_current=bool(cust.get("_is_owner_impersonation")))
                    folder_tok = create_session_token(
                        {"ft": 1, "cid": cust["id"], "cat": cat_name.strip().lower(), "sub": ""},
                        SESSION_SECRET,
                        ttl_seconds=3600,
                    )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="category_add",
                detail=sanitize_plain_text(body.get("name", ""), max_len=40),
                ip_addr=self._client_ip(),
            )
            self._send_json(
                201,
                {
                    "ok": True,
                    "categories": cats,
                    "sub_categories": PORTAL_DB.list_customer_sub_categories_map(cust["id"]),
                    "folder_locks": PORTAL_DB.get_customer_folder_locks(cust["id"]),
                    "folder_token": folder_tok,
                },
            )
            return

        if path == "/api/me/categories/delete":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                folder_pw = str(body.get("folder_password", "") or self.headers.get("X-Folder-Password", ""))
                res = PORTAL_DB.delete_customer_category(
                    cust["id"],
                    str(body.get("name", "")),
                    folder_password=folder_pw,
                    bypass_lock=bool(cust.get("_is_owner_impersonation")),
                )
            except PermissionError as exc:
                self._send_json(403, {"ok": False, "locked": True, "error": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="category_delete",
                detail=f"{sanitize_plain_text(body.get('name', ''), max_len=40)} (moved {res['moved_docs']} docs to General)",
                ip_addr=self._client_ip(),
            )
            self._send_json(
                200,
                {"ok": True, "sub_categories": PORTAL_DB.list_customer_sub_categories_map(cust["id"]), **res},
            )
            return

        if path == "/api/me/subcategories":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
                cat_name = str(body.get("category", "")).strip()
                raw_names = body.get("names")
                sub_map: dict[str, list[str]] = {}
                added_subs: list[str] = []
                if isinstance(raw_names, list) and raw_names:
                    for item in raw_names:
                        s_item = str(item).strip()
                        if s_item:
                            sub_map = PORTAL_DB.add_customer_sub_category(cust["id"], cat_name, s_item)
                            added_subs.append(s_item)
                else:
                    s_one = str(body.get("name", "")).strip()
                    sub_map = PORTAL_DB.add_customer_sub_category(cust["id"], cat_name, s_one)
                    if s_one:
                        added_subs.append(s_one)
                folder_pw = str(body.get("folder_password", "") or "")
                if folder_pw and added_subs:
                    for added_sub in added_subs:
                        PORTAL_DB.set_folder_lock(
                            cust["id"],
                            cat_name,
                            sub_category_name=added_sub,
                            action="set",
                            new_password=folder_pw,
                            bypass_current=bool(cust.get("_is_owner_impersonation")),
                        )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="subcategory_add",
                detail=sanitize_plain_text(f"{cat_name}/{body.get('name', '') or ','.join(str(x) for x in (raw_names or []))}", max_len=80),
                ip_addr=self._client_ip(),
            )
            self._send_json(
                201,
                {
                    "ok": True,
                    "categories": PORTAL_DB.list_customer_categories(cust["id"]),
                    "sub_categories": sub_map,
                    "folder_locks": PORTAL_DB.get_customer_folder_locks(cust["id"]),
                },
            )
            return

        if path == "/api/me/subcategories/delete":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                folder_pw = str(body.get("folder_password", "") or self.headers.get("X-Folder-Password", ""))
                res = PORTAL_DB.delete_customer_sub_category(
                    cust["id"],
                    str(body.get("category", "")),
                    str(body.get("name", "")),
                    folder_password=folder_pw,
                    bypass_lock=bool(cust.get("_is_owner_impersonation")),
                )
            except PermissionError as exc:
                self._send_json(403, {"ok": False, "locked": True, "error": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="subcategory_delete",
                detail=sanitize_plain_text(f"{body.get('category', '')}/{body.get('name', '')}", max_len=80),
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, **res})
            return

        if path == "/api/me/folders/lock":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                cat_in = str(body.get("category", "") or "").strip()
                sub_in = str(body.get("sub_category", "") or "").strip()
                if not cat_in and body.get("scope_key"):
                    stype = str(body.get("scope_type", "category") or "category").strip().lower()
                    skey = str(body.get("scope_key", "") or "").strip()
                    if stype == "subcategory" and "|" in skey:
                        cat_in, sub_in = [x.strip() for x in skey.split("|", 1)]
                    else:
                        cat_in = skey
                locks = PORTAL_DB.set_folder_lock(
                    cust["id"],
                    cat_in,
                    sub_category_name=sub_in,
                    action=str(body.get("action", "set") or "set"),
                    current_password=str(body.get("current_password", "") or ""),
                    new_password=str(body.get("new_password", "") or ""),
                    bypass_current=bool(cust.get("_is_owner_impersonation")),
                )
            except PermissionError as exc:
                self._send_json(403, {"ok": False, "locked": True, "error": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="folder_lock_update",
                detail=sanitize_plain_text(f"{body.get('action', 'set')} {cat_in}/{sub_in}", max_len=80),
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, "folder_locks": locks})
            return

        if path == "/api/me/folders/unlock":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                raw_cat = str(body.get("category", "") or "").strip()
                raw_sub = str(body.get("sub_category", "") or "").strip()
                if not raw_cat and body.get("scope_key"):
                    stype = str(body.get("scope_type", "category") or "category").strip().lower()
                    skey = str(body.get("scope_key", "") or "").strip()
                    if stype == "subcategory" and "|" in skey:
                        raw_cat, raw_sub = [x.strip() for x in skey.split("|", 1)]
                    else:
                        raw_cat = skey
                cat = sanitize_plain_text(raw_cat, max_len=40)
                sub = sanitize_plain_text(raw_sub, max_len=40)
                pw = str(body.get("password", "") or "")
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            if not cat:
                self._send_json(400, {"ok": False, "error": "Category name is required."})
                return
            owner_all = bool(cust.get("_is_owner_impersonation"))
            if not owner_all and PORTAL_DB.is_folder_locked(cust["id"], cat, sub):
                if not PORTAL_DB.verify_folder_password(cust["id"], cat, pw, sub_category_name=sub):
                    self._send_json(403, {"ok": False, "locked": True, "error": "Incorrect folder password."})
                    return
            ftok = create_session_token(
                {"ft": 1, "cid": cust["id"], "cat": cat.lower(), "sub": sub.lower()},
                SESSION_SECRET,
                ttl_seconds=3600,
            )
            _, existing_scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            merged_scopes = set(existing_scopes)
            merged_scopes.add((cat.lower(), sub.lower()))
            all_docs = PORTAL_DB.list_documents_for_customer(cust["id"])
            folder_docs = [
                d for d in all_docs
                if str(d.get("category") or "General").lower() == cat.lower()
                and (not sub or str(d.get("sub_category") or "").lower() == sub.lower())
                and self._doc_is_accessible(cust, d, owner_all, merged_scopes)
            ]
            self._send_json(200, {"ok": True, "folder_token": ftok, "documents": folder_docs})
            return

        if path == "/api/me/folders/relock":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
            except Exception:
                body = {}
            toks: list[str] = []
            if body.get("folder_token"):
                toks.append(str(body["folder_token"]))
            if isinstance(body.get("folder_tokens"), list):
                toks.extend(str(t) for t in body["folder_tokens"] if t)
            if isinstance(body.get("tokens"), list):
                toks.extend(str(t) for t in body["tokens"] if t)
            for t in toks:
                p = verify_session_token(t, SESSION_SECRET)
                if p and p.get("ft") == 1 and int(p.get("cid", -1)) == int(cust["id"]):
                    REVOCATION_STORE.revoke(str(p.get("jti", "")), p.get("exp", 0))
            self._send_json(200, {"ok": True})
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
            new_tv = PORTAL_DB.update_password(cust["id"], new_pw)
            new_tok = create_session_token({"cid": cust["id"], "uid": cust["user_id"], "tv": new_tv}, SESSION_SECRET)
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="password_change",
                detail="Customer updated portal password (old sessions revoked)",
                ip_addr=self._client_ip(),
            )
            self._send_json(
                200,
                {"ok": True, "token": new_tok, "message": "Password updated successfully. Old sessions signed out."},
                extra_headers=[self._session_cookie_header(new_tok)],
            )
            return

        if path == "/api/me/workspace-items":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=32_768)
                item = PORTAL_DB.upsert_workspace_item(
                    cust["id"],
                    item_uid=str(body.get("item_uid", "")),
                    kind=str(body.get("kind", "note")),
                    title=str(body.get("title", "")),
                    body=str(body.get("body", "")),
                    is_done=bool(body.get("is_done", False)),
                    due_date=str(body.get("due_date", "")),
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "item": item, "items": PORTAL_DB.list_workspace_items(cust["id"])})
            return

        if path == "/api/me/photo":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=4 * 1024 * 1024)
                photo_b64 = validate_raster_data_url(str(body.get("photo_base64", "")))
                PORTAL_DB.set_customer_photo(cust["id"], photo_b64)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="photo_update",
                detail="Updated ID Card photo",
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, "photo_base64": photo_b64})
            return

        if path == "/api/documents/download-zip":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=65_536)
                doc_uids = [str(u).strip().upper() for u in (body.get("doc_uids") or []) if str(u).strip()]
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            if not doc_uids:
                self._send_json(400, {"ok": False, "error": "No documents selected."})
                return
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            buf = io.BytesIO()
            used_names: dict[str, int] = {}
            added = 0
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for uid in doc_uids:
                    doc = PORTAL_DB.get_document_for_customer(cust["id"], uid)
                    if not doc:
                        continue
                    if not self._doc_is_accessible(cust, doc, owner_all, scopes):
                        self._send_json(423, {"ok": False, "locked": True, "error": f"Folder '{doc.get('category')}' is locked. Unlock it first."})
                        return
                    raw = HYBRID_STORAGE.retrieve(
                        customer_id=cust["id"],
                        stored_name=doc["stored_name"],
                        tg_primary_file_id=doc.get("tg_primary_file_id", ""),
                        tg_backup_file_id=doc.get("tg_backup_file_id", ""),
                    )
                    if raw is None:
                        continue
                    base_name = Path(doc.get("original_name") or f"{uid}{doc.get('ext', '')}").name
                    clean_name = "".join("_" if ch in '<>:"/\\|?*\r\n' else ch for ch in base_name).strip() or f"{uid}{doc.get('ext', '')}"
                    stem = Path(clean_name).stem
                    sfx = Path(clean_name).suffix or str(doc.get("ext") or "")
                    low_key = clean_name.lower()
                    if low_key in used_names:
                        used_names[low_key] += 1
                        arc_name = f"{stem} ({used_names[low_key]}){sfx}"
                    else:
                        used_names[low_key] = 0
                        arc_name = clean_name
                    zf.writestr(arc_name, raw)
                    added += 1
            if added == 0:
                self._send_json(404, {"ok": False, "error": "No downloadable files found."})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="download_zip",
                detail=f"Exported {added} document(s)",
                ip_addr=self._client_ip(),
            )
            zbytes = buf.getvalue()
            zip_fn = f"{cust['user_id']}_documents.zip"
            self._send_bytes(200, zbytes, "application/zip", disposition=f'attachment; filename="{zip_fn}"')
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
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            if not self._doc_is_accessible(cust, doc, owner_all, scopes):
                self._send_json(423, {"ok": False, "locked": True, "error": "Protected folder is locked."})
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
                quad_raw = body.get("quad_pct")
                quad_pct = None
                if isinstance(quad_raw, list) and len(quad_raw) == 4:
                    quad_pct = [(float(pt[0]), float(pt[1])) for pt in quad_raw]
                ops_raw = body.get("ops")
                ops_list = ops_raw if isinstance(ops_raw, list) else None
                save_mode = str(body.get("save_mode", "new_version")).strip().lower()
                if save_mode not in ("replace", "new_version", "new_file"):
                    save_mode = "new_version"
                custom_title = str(body.get("new_title", "") or "").strip()
                dest_cat = str(body.get("category", doc["category"]) or doc["category"]).strip() or doc["category"]
                dest_sub = str(body.get("sub_category", doc.get("sub_category", "")) or "").strip()
                src_bytes = HYBRID_STORAGE.retrieve(
                    customer_id=cust["id"],
                    stored_name=doc["stored_name"],
                    tg_primary_file_id=doc.get("tg_primary_file_id", ""),
                    tg_backup_file_id=doc.get("tg_backup_file_id", ""),
                )
                if src_bytes is None:
                    raise ValueError("Stored file missing.")
                has_geom_ops = bool(
                    crop_pct
                    or quad_pct
                    or (rotate_deg % 360 != 0)
                    or any(
                        isinstance(op, dict)
                        and not (str(op.get("op", "")) == "rotate" and int(op.get("deg", 0) or 0) % 360 == 0)
                        for op in (ops_list or [])
                    )
                )
                if doc["ext"].lower() == ".pdf" and out_fmt.lower().strip(".") == "pdf" and not has_geom_ops:
                    out_bytes = compress_multipage_pdf_document(
                        src_bytes,
                        target_kb=target_kb,
                        brightness=brightness,
                        contrast=contrast,
                        saturation=saturation,
                        sharpness=sharpness,
                        smooth=smooth,
                        grayscale=grayscale,
                    )
                    new_ext = ".pdf"
                else:
                    if doc["ext"].lower() == ".pdf":
                        src_bytes = render_pdf_page_png(src_bytes, page=1, dpi=180)
                    out_bytes, new_ext = process_image_document(
                        src_bytes,
                        output_format=out_fmt,
                        rotate_deg=rotate_deg,
                        target_kb=target_kb,
                        crop_pct=crop_pct,
                        quad_pct=quad_pct,
                        ops=ops_list,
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
                if save_mode == "replace":
                    old_path = PORTAL_DB.get_document_path(cust["id"], doc)
                    target_title = custom_title or doc["title"]
                    new_doc = PORTAL_DB.replace_document_content(
                        cust["id"],
                        doc_uid,
                        ext=new_ext,
                        original_name=new_filename,
                        size_bytes=len(out_bytes),
                        title=target_title,
                        category=dest_cat,
                        sub_category=dest_sub,
                    ) or doc
                    if old_path and old_path.name != new_doc["stored_name"]:
                        try:
                            old_path.unlink()
                        except OSError:
                            pass
                else:
                    target_title = custom_title or (doc["title"] if save_mode == "new_version" else f"{doc['title']} Copy")
                    new_doc = PORTAL_DB.add_document(
                        customer_id=cust["id"],
                        title=target_title,
                        category=dest_cat,
                        original_name=new_filename,
                        ext=new_ext,
                        data=out_bytes,
                        uploaded_by="customer_studio",
                        sub_category=dest_sub,
                        issue_date=doc.get("issue_date", ""),
                        expiry_date=doc.get("expiry_date", ""),
                    )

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
                detail=f"{doc_uid} -> {new_doc['doc_uid']} ({save_mode}, {out_fmt})",
                ip_addr=self._client_ip(),
            )
            self._send_json(
                200 if save_mode == "replace" else 201,
                {
                    "ok": True,
                    "document": new_doc,
                    "output_bytes": len(out_bytes),
                    "output_kb": round(len(out_bytes) / 1024.0, 1),
                },
            )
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
                sub_category = str(body.get("sub_category", "") or "").strip()
                owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
                if not owner_all and PORTAL_DB.is_folder_locked(cust["id"], category, sub_category):
                    cat_low, sub_low = category.lower(), sub_category.lower()
                    in_scopes = (cat_low, "") in scopes or (sub_low and (cat_low, sub_low) in scopes)
                    fpw = str(body.get("folder_password", "") or self.headers.get("X-Folder-Password", ""))
                    if not in_scopes and not (fpw and PORTAL_DB.verify_folder_password(cust["id"], category, fpw, sub_category_name=sub_category)):
                        self._send_json(423, {"ok": False, "locked": True, "error": f"Folder '{category}' is locked. Unlock it first to upload."})
                        return
                content_b64 = str(body.get("content_base64", "")).strip()
                if "," in content_b64 and content_b64.startswith("data:"):
                    content_b64 = content_b64.split(",", 1)[1]
                ext = validate_upload_extension(filename)
                raw = base64.b64decode(content_b64, validate=True)
                if len(raw) > MAX_UPLOAD_BYTES:
                    raise ValueError(f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
                validate_file_magic(ext, raw)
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
            tok = self._extract_token(ADMIN_SESSION_COOKIE)
            payload = verify_session_token(tok, SESSION_SECRET)
            if payload:
                REVOCATION_STORE.revoke(str(payload.get("jti", "")), payload.get("exp", 0))
            self._send_json(200, {"ok": True}, extra_headers=[self._session_cookie_header("", clear=True, cookie_name=ADMIN_SESSION_COOKIE)])
            return

        if path == "/api/admin/login":
            ip = self._client_ip()
            try:
                body = self._read_json_body(max_bytes=16_384)
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            aid_raw = sanitize_plain_text(body.get("admin_id", ""), max_len=40)
            ip_key = f"ip:{ip}"
            adm_key = f"adm:{aid_raw.upper()}" if aid_raw else ""
            if not RATE_LIMITER.is_allowed(ip_key, adm_key):
                self._send_json(429, {"ok": False, "error": "Too many failed attempts. Try again later."})
                return
            admin = PORTAL_DB.authenticate_admin(aid_raw, str(body.get("password", "")))
            if not admin:
                RATE_LIMITER.record_failure(ip_key, adm_key)
                self._send_json(401, {"ok": False, "error": "Invalid Admin ID or Password."})
                return
            if admin.get("is_owner"):
                p2 = body.get("password2")
                if p2 is not None and str(p2) != "":
                    if not PORTAL_DB.verify_admin_password2(admin["id"], str(p2)):
                        RATE_LIMITER.record_failure(ip_key, adm_key)
                        self._send_json(401, {"ok": False, "error": "Invalid 2nd Master Password."})
                        return
                else:
                    RATE_LIMITER.reset(ip_key, adm_key)
                    preauth = create_session_token(
                        {
                            "aid": admin["id"],
                            "admin_id": admin["admin_id"],
                            "role": admin["role"],
                            "is_owner": True,
                            "stage": "p2_pending",
                            "tv": admin["token_version"],
                        },
                        SESSION_SECRET,
                        ttl_seconds=300,
                    )
                    self._send_json(200, {"ok": True, "requires_password2": True, "preauth_token": preauth, "admin": admin})
                    return
            RATE_LIMITER.reset(ip_key, adm_key)
            token = create_session_token(
                {
                    "aid": admin["id"],
                    "admin_id": admin["admin_id"],
                    "role": admin["role"],
                    "is_owner": bool(admin.get("is_owner")),
                    "tv": admin["token_version"],
                },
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
            ip_key = f"ip:{ip}"
            adm_key = f"adm_p2:{payload['aid']}"
            if not RATE_LIMITER.is_allowed(ip_key, adm_key):
                self._send_json(429, {"ok": False, "error": "Too many failed attempts. Try again later."})
                return
            admin = PORTAL_DB.get_admin_public(int(payload["aid"]))
            if not admin or int(payload.get("tv", 1)) != int(admin.get("token_version", 1)):
                self._send_json(401, {"ok": False, "error": "Session invalidated. Sign in again."})
                return
            pw2 = str(body.get("password2", ""))
            if not PORTAL_DB.verify_admin_password2(int(payload["aid"]), pw2):
                RATE_LIMITER.record_failure(ip_key, adm_key)
                self._send_json(401, {"ok": False, "error": "Invalid 2nd Master Password."})
                return
            RATE_LIMITER.reset(ip_key, adm_key)
            token = create_session_token(
                {
                    "aid": admin["id"],
                    "admin_id": admin["admin_id"],
                    "role": admin["role"],
                    "is_owner": bool(admin.get("is_owner")),
                    "tv": admin["token_version"],
                },
                SESSION_SECRET,
            )
            self._send_json(
                200,
                {"ok": True, "token": token, "admin": admin},
                extra_headers=[self._session_cookie_header(token, cookie_name=ADMIN_SESSION_COOKIE)],
            )
            return

        if path == "/api/admin/recover":
            ip = self._client_ip()
            try:
                body = self._read_json_body(max_bytes=16_384)
                aid_in = sanitize_plain_text(body.get("admin_id", ""), max_len=40)
                ip_key = f"rec_ip:{ip}"
                acct_key = f"rec_adm:{aid_in.upper()}" if aid_in else ""
                if not RECOVERY_LIMITER.is_allowed(ip_key, acct_key):
                    self._send_json(429, {"ok": False, "error": "Too many recovery attempts. Try again in 10 minutes."})
                    return
                new_pw = str(body.get("new_password", ""))
                validate_password_strength(new_pw)
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return
            ok = PORTAL_DB.recover_admin_password(
                aid_in,
                str(body.get("recovery_code", "")),
                new_pw,
            )
            if not ok:
                RECOVERY_LIMITER.record_failure(ip_key, acct_key)
                self._send_json(401, {"ok": False, "error": "Invalid Admin ID or recovery code."})
                return
            RECOVERY_LIMITER.reset(ip_key, acct_key)
            self._send_json(200, {"ok": True, "message": "Admin password reset successfully. All old sessions revoked."})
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
                nrec = str(body.get("new_recovery_code", "") or "")
                if npw:
                    validate_password_strength(npw)
                if npw2:
                    validate_password_strength(npw2)
                updated = PORTAL_DB.update_admin_credentials(
                    str(body.get("target_admin_id", "")),
                    new_admin_id=body.get("new_admin_id"),
                    new_password=npw or None,
                    new_password2=npw2 or None,
                    new_recovery_code=nrec or None,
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
            # Short-lived 1-hour scoped token for owner admin impersonation (ADMIN-2)
            ctok = create_session_token(
                {
                    "cid": cust["id"],
                    "uid": cust["user_id"],
                    "tv": cust["token_version"],
                    "imp": owner["admin_id"],
                    "imp_aid": owner["id"],
                    "imp_tv": owner["token_version"],
                    "is_owner_imp": True,
                },
                SESSION_SECRET,
                ttl_seconds=3600,
            )
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="admin_impersonate",
                detail=f"Vault opened by {owner['admin_id']}",
                ip_addr=self._client_ip(),
            )
            self._send_json(
                200,
                {"ok": True, "token": ctok, "customer": cust},
                extra_headers=[self._session_cookie_header(ctok, cookie_name=SESSION_COOKIE, max_age=3600)],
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
            self._send_json(201, {"ok": True, "category": cat, "categories": PORTAL_DB.list_all_categories_union(), "sub_categories": PORTAL_DB.list_sub_categories_map()})
            return

        if path == "/api/admin/categories/delete":
            if not self._require_owner():
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                PORTAL_DB.delete_category(str(body.get("name", "")))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "categories": PORTAL_DB.list_all_categories_union(), "sub_categories": PORTAL_DB.list_sub_categories_map()})
            return

        if path == "/api/admin/subcategories":
            if not self._require_owner():
                return
            try:
                body = self._read_json_body(max_bytes=16_384)
                cat_name = str(body.get("category", "")).strip()
                raw_names = body.get("names")
                sub_map: dict[str, list[str]] = {}
                if isinstance(raw_names, list) and raw_names:
                    for item in raw_names:
                        sub_map = PORTAL_DB.add_sub_category(cat_name, str(item))
                else:
                    sub_map = PORTAL_DB.add_sub_category(cat_name, str(body.get("name", "")))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(201, {"ok": True, "sub_categories": sub_map, "categories": PORTAL_DB.list_all_categories_union()})
            return

        if path == "/api/admin/subcategories/delete":
            if not self._require_owner():
                return
            try:
                body = self._read_json_body(max_bytes=8192)
                sub_map = PORTAL_DB.delete_sub_category(str(body.get("category", "")), str(body.get("name", "")))
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            self._send_json(200, {"ok": True, "sub_categories": sub_map, "categories": PORTAL_DB.list_all_categories_union()})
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
                photo_b64 = validate_raster_data_url(str(body.get("photo_base64", "")))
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
                if len(raw) > MAX_UPLOAD_BYTES:
                    raise ValueError(f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
                validate_file_magic(ext, raw)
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
            boot["security_warnings"] = PORTAL_DB.get_admin_security_warnings()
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
                    father_name=str(body.get("father_name", "")),
                    mother_name=str(body.get("mother_name", "")),
                    tier=str(body.get("tier", "VERIFIED MEMBER")),
                    custom_fields=body.get("custom_fields") if isinstance(body.get("custom_fields"), list) else None,
                    profile_order=body.get("profile_order") if isinstance(body.get("profile_order"), list) else None,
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
        if not self._check_csrf():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/me/profile":
            cust = self._require_customer()
            if not cust:
                return
            try:
                body = self._read_json_body(max_bytes=32_768)
                if "user_id" in body and str(body.get("user_id", "")).strip().upper() != cust["user_id"].upper():
                    self._send_json(403, {"ok": False, "error": "User ID cannot be changed from profile settings. Contact support for assistance."})
                    return
                if "username" in body and str(body.get("username", "")).strip().upper() != cust["user_id"].upper():
                    self._send_json(403, {"ok": False, "error": "User ID cannot be changed from profile settings. Contact support for assistance."})
                    return
                updated = PORTAL_DB.update_customer_profile_self(
                    cust["id"],
                    full_name=body.get("full_name"),
                    phone=body.get("phone"),
                    email=body.get("email"),
                    address=body.get("address"),
                    dob=body.get("dob"),
                    blood_group=body.get("blood_group"),
                    father_name=body.get("father_name"),
                    mother_name=body.get("mother_name"),
                    custom_fields=body.get("custom_fields") if "custom_fields" in body else None,
                    profile_order=body.get("profile_order") if "profile_order" in body else None,
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Profile update failed: {exc}"})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="profile_update",
                detail="Updated profile details & custom fields",
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, "customer": updated})
            return

        if path.startswith("/api/documents/"):
            cust = self._require_customer()
            if not cust:
                return
            doc_uid = path.strip("/").split("/")[-1]
            existing = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not existing:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            if not self._doc_is_accessible(cust, existing, owner_all, scopes):
                self._send_json(423, {"ok": False, "locked": True, "error": "Protected folder is locked."})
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
                    father_name=body.get("father_name"),
                    mother_name=body.get("mother_name"),
                    tier=body.get("tier"),
                    custom_fields=body.get("custom_fields") if "custom_fields" in body else None,
                    profile_order=body.get("profile_order") if "profile_order" in body else None,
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
        if not self._check_csrf():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/me/workspace-items/"):
            cust = self._require_customer()
            if not cust:
                return
            item_uid = urllib.parse.unquote(path[len("/api/me/workspace-items/") :]).strip("/")
            ok = PORTAL_DB.delete_workspace_item(cust["id"], item_uid)
            if not ok:
                self._send_json(404, {"ok": False, "error": "Item not found"})
                return
            self._send_json(200, {"ok": True, "items": PORTAL_DB.list_workspace_items(cust["id"])})
            return

        if path.startswith("/api/me/categories/"):
            cust = self._require_customer()
            if not cust:
                return
            raw_name = urllib.parse.unquote(path[len("/api/me/categories/") :])
            try:
                body = self._read_json_body(max_bytes=4096)
            except Exception:
                body = {}
            folder_pw = str(body.get("folder_password", "") or self.headers.get("X-Folder-Password", ""))
            try:
                res = PORTAL_DB.delete_customer_category(
                    cust["id"],
                    raw_name,
                    folder_password=folder_pw,
                    bypass_lock=bool(cust.get("_is_owner_impersonation")),
                )
            except PermissionError as exc:
                self._send_json(403, {"ok": False, "locked": True, "error": str(exc)})
                return
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
            PORTAL_DB.log_audit(
                customer_id=cust["id"],
                user_id=cust["user_id"],
                action="category_delete",
                detail=f"{sanitize_plain_text(raw_name, max_len=40)} (moved {res['moved_docs']} docs to General)",
                ip_addr=self._client_ip(),
            )
            self._send_json(200, {"ok": True, **res})
            return

        if path.startswith("/api/documents/"):
            cust = self._require_customer()
            if not cust:
                return
            doc_uid = path.strip("/").split("/")[-1]
            existing = PORTAL_DB.get_document_for_customer(cust["id"], doc_uid)
            if not existing:
                self._send_json(404, {"ok": False, "error": "Document not found"})
                return
            owner_all, scopes = self._unlocked_scopes_for_customer(cust, parsed.query)
            if not self._doc_is_accessible(cust, existing, owner_all, scopes):
                self._send_json(423, {"ok": False, "locked": True, "error": "Protected folder is locked."})
                return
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
        base = STATIC_DIR.resolve()
        fpath = (base / filename).resolve()
        if (fpath != base and base not in fpath.parents) or not fpath.is_file():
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
    import threading

    threading.Thread(target=lambda: HYBRID_STORAGE.backup_database_file(DB_PATH), daemon=True).start()


def main() -> None:
    admins = PORTAL_DB.ensure_default_admins()
    enc = encryption_backend_info()
    print(f"[portal] Dual Admin IDs ready: {', '.join(a['admin_id'] for a in admins)}", flush=True)
    print(f"[portal] Vault Crypto: {enc['cipher']} ({enc['key_bits']}-bit, {enc['format']})", flush=True)
    print(f"[portal] Storage status: {HYBRID_STORAGE.status()}", flush=True)
    if os.environ.get("PORTAL_SEED_DEMO", "0") == "1":
        demo = PORTAL_DB.ensure_demo_customer()
        if demo:
            print(f"[portal] Demo account ready -> User ID: {demo['user_id']}")
    host = os.environ.get("PORTAL_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", os.environ.get("PORTAL_PORT", "8080")))
    print(f"[portal] Serving Customer Desk Pro Cloud Portal v3.0 on http://{host}:{port}")
    server = ThreadingHTTPServer((host, port), PortalHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[portal] Shutting down cleanly...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
