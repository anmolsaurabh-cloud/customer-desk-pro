# Project State: Customer Desk Pro (v4.2.3 Resilient In-App Updater Release)

Last updated: 2026-12-29 (v4.2.3 Crash-Proof Desktop & Android In-App Updater)
Workspace: `/home/yuvarudransh/Projects/customer-desk`
GitHub Repo: `https://github.com/anmolsaurabh-cloud/customer-desk-pro` (`branch: main`, tags: `v4.0.0`, `v4.1.0`, `v4.2.0`, `v4.2.1`, `v4.2.3`)
Live Portal (Render): `https://customer-desk-pro.onrender.com` (Render Service ID: `srv-dcogglec6qcc73853k6g`)

---

## 1. Completed Milestones (v4.0.0 & v4.1.0)

### A. Security & Cryptographic Hardening (Backend + Desktop + Android)
- **AES-256-GCM (`CDP2`) Vault & DB PII Encryption** across `portal/crypto_vault.py`, `portal/database.py`, `app/net_client.py` (`CDPC2`), `app/local_sync_queue.py` (`CDPSQ2`), and `android-app/.../CryptoVaultAndroid.kt` (backed by AndroidKeyStore).
- **Zero-Compromise Desktop Key Protection & Offline Sync**: Windows DPAPI key wrapping (`CDP_DPAPI1:` via `CryptProtectData`/`CryptUnprotectData`), fail-closed `AESGCM` disk cache & HKDF-SHA256 subkeys, remote HTTPS + TLSv1.2+ enforcement, updater `SHA256SUMS` verification prior to launching `.exe` setup, and encrypted FIFO `LocalSyncQueue` wired across Customer & Admin Portal windows with 15s auto-flush + startup sync.
- **Session Revocation & RBAC**: JTI revocation + `token_version` bump on password change, CSRF origin/Fetch-Site guards, strict `script-src 'self'` CSP, rate limiting on logins, `ADMIN-2` two-step password auth, constant profile fields (`Name`, `DOB`, `Address`, `Mobile`, `Photo`), `ADMIN-2`-only customer `user_id` reassignment.
- **Customer & Admin Sub-Categories**:
  - `ADMIN-2` manages global sub-categories (`/api/admin/subcategories*`).
  - Every customer can add/delete their own personal sub-categories (`/api/me/subcategories`, `/api/me/subcategories/delete`), isolated per customer via `customer_sub_categories` table in `portal/database.py`.
- **Render Environment & Secrets Already Hardened**:
  - `PORTAL_ALLOW_PUBLIC_REGISTER=1`, `PORTAL_TRUST_PROXY=1`, `PORTAL_SECRET_KEY`, and `PORTAL_VAULT_KEY` configured on Render service `srv-dcogglec6qcc73853k6g`.
  - Default `ADMIN-1` & `ADMIN-2` credentials rotated cleanly.

### B. Modular Ed25519 Hot-Patch Architecture & Offline Signing Keys
- Offline signing artifacts live outside the repository at:
  `~/.local/share/customer-desk/signing/` (`0600` permissions — NEVER commit to git):
  - `cdp-release.jks` (4096-bit RSA Android Release Keystore, alias in `keystore_meta.txt`)
  - `keystore.b64` (Base64 encoded keystore ready for GitHub secret `ANDROID_KEYSTORE_B64`)
  - `hotpatch_ed25519.key` / `hotpatch_ed25519.pub`
- Pinned Ed25519 public key in `app/hotpatch.py`:
  `c04fe15b2446f344150821bf57f11cb67a1918d6a5bf9161caf5be2fd54e102c`
- `app/hotpatch.py` enforces Ed25519 signature verification, Zip-Slip protection, extension allowlist, atomic staging, and rollback (`rollback_hotpatch`) on boot (`activate_verified_hotpatches()` in `app/main.py`).
- Backend endpoints in `portal/server.py`: `/api/app/runtime-config` (`version: "4.0.0"`), `/api/desktop/patch-manifest`, path-safe `/modules/*.js` and `/fonts/*`.

### C. Web Portal Frosted Studio UI (`portal/static/`)
- 4 Frosted Glass themes (`Frost Obsidian`, `Crystal Mist`, `Aurora Velvet`, `Emerald Glass`) + bundled `Plus Jakarta Sans` & `JetBrains Mono` fonts (`portal/static/fonts/`).
- ES modules in `portal/static/modules/`: `icons.js` (Lucide SVG), `toast.js`, `card3d.js` (CR80 3D ID Card with guilloche art + flip + PNG export), `vault_views.js` (Grid / Tile / List modes + Long-Press Multi-Select + 3-dots menu), `subcats.js`.

### D. Desktop PySide6 Application (`app/` & `CustomerDeskPro.spec`)
- Modular UI components: `app/ui_icons.py`, `app/ui_doc_views.py` (`VaultDocGallery` Grid/Tile/List + Multi-Select + 3-Dots menu), `app/ui_theme.py` (4 frosted palettes + `GlowCard` + Aurora backdrop + Windows Acrylic helper + toasts), `app/ui_3d_card.py` (`CR80CardWidget` with guilloche waves & back-side QR via `qr_wifi_engine`), `app/ui_cloud_settings.py` (progress bar + Ed25519 hot-patch trigger), `app/updater.py` (`download_file_with_progress`).
- Bundled fonts in `app/fonts/` and packaged inside `CustomerDeskPro.spec` & `dist/CustomerDeskPro-Linux-x64.tar.gz`.
- **Responsive Desktop UI & Proper Windows Installer (`v4.1.0`)**: `FlowLayout` wrapping toolbars, adaptive `VaultDocGallery`, aspect-ratio `CR80CardCanvas`, auto-stacking splitters, Inno Setup 6 installer (`installer/CustomerDeskPro.iss` producing `CustomerDeskPro-Windows-Setup.exe`) with Start Menu/Desktop shortcuts, multi-size icon (`installer/make_ico.py`), and uninstaller.
- **PostgreSQL `ADMIN-1`/`ADMIN-2` 502 Fix**: Fixed `list_all_categories_union()` in `portal/database.py` (`dep-dcpb8ujbc2fs739hmueg` live on Render).
- **Installed locally on Fedora Linux** (`e55d3d6` + latest):
  - `~/.local/bin/customer-desk-pro` launcher & `~/.local/share/applications/customer-desk-pro.desktop` (`v4.0`) + icon at `~/.local/share/icons/hicolor/scalable/apps/customer-desk-pro.svg`.

### E. Android Application (`android-app/`)
- Upgraded to `versionCode = 11`, `versionName = "4.1.0"`.
- Added JitPack + `BlurView:version-4.0.0`, `recyclerview:1.3.2`, `zxing:core:3.5.3`.
- Created `InAppUpdater.kt` (in-app streaming APK progress bar + `FileProvider` install + `REQUEST_INSTALL_PACKAGES`) and `VaultDocAdapter.kt` (Grid / Tile / List + async LRU thumbnail cache + Long-Press Multi-Select + 3-dots menu).
- Upgraded `UiKit.kt` (`BlurTarget` + `BlurView`, custom frosted dialogs & popup menus with zero stock gray chrome, theme color-mix press feedback on all buttons, interactive 3D swipe-to-flip ID card + full portrait mode with adaptive back address + ZXing QR, 4-corner perspective straightening `CropPreviewView`), `CustomerVaultPresenter.kt` (sync-first folder/file display, 2 tiny sync circles, Category -> Sub-Category -> Files + All-Files view, `+` quick action sheet, Studio fast picker & flexible save modes, encrypted Notes & To-Do inside Billing), `AdminSupportPresenter.kt` (full frosted glass conversion + zero role hints), `PortalApiClient.kt`, `MainActivity.kt` (clean Sign In | Sign Up + unified Forgot Password), and `LocalVaultCache.kt`.
- Workflows `.github/workflows/build-android.yml` & `release-all.yml` support persistent keystore decoding via `ANDROID_KEYSTORE_B64`, `ANDROID_STORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` (all 4 secrets configured on GitHub).

---

## 2. v4.2.0 Enhancements & Bugfixes
- **Digital ID Card & Parent Details (`father_name`, `mother_name`)**: Added AES-256-GCM encrypted `father_name_enc`, `mother_name_enc`, and `profile_order_json` across SQLite/PostgreSQL (`portal/database.py`, `portal/server.py`); displayed Father's Name & Mother's Name on Digital CR80 ID cards & printable QR passes across Desktop (`ui_3d_card.py`, `qr_wifi_engine.py`), Web (`card3d.js` + PNG download), and Android (`UiKit.Cr80IdCardView`) with graceful `custom_fields` fallback.
- **Profile Field Display Arrangement (`▲` / `▼`)**: Users can reorder core profile fields & custom fields up/down in Edit Profile across Desktop (`ui_customer_window.py`), Web (`index.html`/`app.js`), and Android (`CustomerVaultPresenter.kt`), synced via `/api/me/profile` (`profile_order`).
- **Exact Cyber Cafe Target-KB Studio Compression (`<= target_kb`)**: Upgraded `portal/doc_processor.py` & `app/doc_engine.py` with `ImageFile.MAXBLOCK` expansion, binary quality search + Lanczos progressive downscaling for JPG/PNG, and compact `/DCTDecode` stream encoding for single & multi-page PDF (`compress_multipage_pdf_document`). Fixed Web Studio payload keys (`format`, filter tone params, `save_mode`, output KB feedback).
- **Circular `%` Upload/Download Progress Rings**: Added live radial donut progress rings across Desktop (`CircularProgressBadge` + chunked `KeepAliveHttpClient`), Web (SVG `.ring-svg` + `XMLHttpRequest` upload + `ReadableStream` download), and Android (`CircularProgressRingView` + streaming `PortalApiClient`).

## 3. Verification Status
- `python3 -m py_compile` across `portal/*.py`, `app/*.py`, `tests/*.py`: PASS.
- `QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v`: 25/25 PASS (including `test_07_v42_target_kb_compression_and_profile_order`).
- Static JS (`node --check`) & Kotlin brace/paren audit across all 9 `.kt` files: PASS.
- **Crash-Proof In-App Updater (`v4.2.3`)**: Fixed `run_bg()` QThread lifetime cleanup (`w.finished` vs `done`/`fail` so `QThread: Destroyed while thread is still running` never aborts Desktop), wired live `CloudAndUpdaterDialog` progress & `closeEvent`/`reject` waits, fixed `apply_update_with_rollback()` to merge safely without overwriting `portal/data` or `.venv`, and hardened Android `InAppUpdater.kt` (`unwrapActivity`, `AtomicBoolean` cancel, explicit redirect loop, `Handler` UI updates, APK verification, `Throwable` catch, and `"Open in Browser"` fallback).
- Linux tarball `dist/CustomerDeskPro-Linux-x64.tar.gz` + GitHub Actions release `v4.2.3` across Linux, Windows (`Setup.exe` & portable `.zip`), and Android (`CustomerDeskPro.apk`).

---

## 4. Live Deployment Notes
1. **Live Render Deployment Verified (`dep-dcpaujnb9u1s73am3ev0`)**: `https://customer-desk-pro.onrender.com/api/auth/config` reports `version: "4.1.0"` and `public_register_enabled: true`.
2. **Optional Hot-Patch Signing Helper**: Use `~/.local/share/customer-desk/signing/hotpatch_ed25519.key` to sign modular zip patches served via `PORTAL_PATCH_MANIFEST` for zero-reinstall desktop module updates.
