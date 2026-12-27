# Customer Desk Pro v2 — Master Plan & Architecture

## 1. Core Ecosystem (Single Unified Backend)

All clients sync seamlessly through the **Customer Desk Pro Cloud Portal (`portal/`)**:

| Component | Path | Tech | Purpose |
| --- | --- | --- | --- |
| **Cloud API & Web Portal** | `portal/` | Python 3 stdlib + SQLite + Glassmorphic Web UI | Login, 3D CR80 ID Card, Upload/View/Download, Admin API |
| **Hybrid Storage Engine** | `portal/telegram_storage.py` | Dual Telegram Bot API + Offline Local Vault | Primary TG + Backup TG + Local mirror (100% hidden from users) |
| **Desktop App (Linux + Win)** | `app/` | Native `PySide6` | Full staff/admin dashboard, scanner, PDF studio, 3D ID Card, auto-updater |
| **Android App** | `android-app/` | Kotlin / Android | Customer mobile login, upload, preview, download via `Bearer` token |
| **Auto-Updater + Rollback** | `app/updater.py` | Python stdlib + GitHub Releases API | In-app updates with SHA256 check, backup, and automatic rollback |

## 2. Security Model

- **Customer Auth:** Unique `CUST-XXXXXX` User ID + PBKDF2-HMAC-SHA256 password (260,000 iterations).
- **Dual Admin Auth:** `ADMIN-1` (Owner) & `ADMIN-2` (Backup Admin), each with independent password + hashed **Recovery Code** (`/api/admin/recover`).
- **Strict Isolation:** Every document query enforces `WHERE customer_id = ?` on the server; customers can never access another customer's files.
- **Hidden Storage:** Backend proxies every Telegram upload/download; no bot token, chat ID, or `api.telegram.org` URL is ever sent to any client.
- **Brute-Force Protection:** Sliding-window per-IP rate limiter on login endpoints.

## 3. GitHub Distribution & Automatic Rollback

- Tagging a release (`git tag v2.0.0 && git push --tags`) triggers `.github/workflows/release-all.yml`, building & attaching:
  - **Linux:** `CustomerDeskPro-Linux-x64.tar.gz`
  - **Windows:** `CustomerDeskPro-Windows-x64.zip`
  - **Android:** `CustomerDeskPro-Android.apk` (when Android build job is enabled)
  - **`SHA256SUMS.txt`:** Integrity checksums verified before every update.
- **Auto-Updater (`app/updater.py`) Flow:**
  1. Checks `https://api.github.com/repos/<owner>/<repo>/releases/latest`.
  2. Downloads asset + verifies **SHA256** checksum.
  3. Snapshots current version into `.update_backup/<old_version>/`.
  4. Applies update atomically and runs a health check (`verify_fn`).
  5. If extraction, checksum, or startup health check **fails**, automatically **rolls back** to `.update_backup/<old_version>/` with zero data loss.

## 4. Roadmap

- [x] **Phase 1:** Secure Cloud Portal + Dual Telegram + Offline Backup + Dual Admin w/ Recovery (`portal/`)
- [x] **Phase 2:** In-App Auto-Updater w/ Automatic Rollback (`app/updater.py`) + GitHub Releases CI/CD (`.github/workflows/release-all.yml`)
- [ ] **Phase 3:** Native Desktop UI Polish + Brand Logo + Interactive 3D ID Card + Updater Settings Dialog
- [ ] **Phase 4:** Connect Android App (`android-app/`) to Cloud Portal Bearer Auth API
- [ ] **Phase 5:** First public GitHub Release (`v2.0.0`) + Render/Railway Cloud Deploy
