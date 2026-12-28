# Project State: Customer Desk Pro (v4.1.0 Modular Frosted Studio Edition)

Last updated: 2026-12-28 (v4.1.0 Release)
Workspace: `/home/yuvarudransh/Projects/customer-desk`
GitHub Repo: `https://github.com/anmolsaurabh-cloud/customer-desk-pro` (`branch: main`, tags: `v4.0.0`, `v4.1.0`)
Live Portal (Render): `https://customer-desk-pro.onrender.com` (Render Service ID: `srv-dcogglec6qcc73853k6g`)

---

## 1. Completed Milestones (v4.0.0 & v4.1.0)

### A. Security & Cryptographic Hardening (Backend + Desktop + Android)
- **AES-256-GCM (`CDP2`) Vault & DB PII Encryption** across `portal/crypto_vault.py`, `portal/database.py`, `app/net_client.py` (`CDPC2`), and `android-app/.../CryptoVaultAndroid.kt` (backed by AndroidKeyStore).
- **Session Revocation & RBAC**: JTI revocation + `token_version` bump on password change, CSRF origin/Fetch-Site guards, strict `script-src 'self'` CSP, rate limiting on logins, `ADMIN-2` two-step password auth, constant profile fields (`Name`, `DOB`, `Address`, `Mobile`, `Photo`), `ADMIN-2`-only customer `user_id` reassignment.
- **Customer & Admin Sub-Categories**:
  - `ADMIN-2` manages global sub-categories (`/api/admin/subcategories*`).
  - Every customer can add/delete their own personal sub-categories (`/api/me/subcategories`, `/api/me/subcategories/delete`), isolated per customer via `customer_sub_categories` table in `portal/database.py`.
- **Render Environment & Secrets Already Hardened**:
  - `PORTAL_ALLOW_PUBLIC_REGISTER=0`, `PORTAL_TRUST_PROXY=1`, `PORTAL_SECRET_KEY`, and `PORTAL_VAULT_KEY` configured on Render service `srv-dcogglec6qcc73853k6g`.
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
- **Installed locally on Fedora Linux**:
  - `.venv` with `pypdf` & `pypdfium2` inheriting system PySide6/cryptography/Pillow
  - `~/.local/bin/customer-desk-pro` launcher & `~/.local/share/applications/customer-desk-pro.desktop` (`v4.0`) + icon at `~/.local/share/icons/hicolor/scalable/apps/customer-desk-pro.svg`.

### E. Android Application (`android-app/`)
- Upgraded to `versionCode = 11`, `versionName = "4.1.0"`.
- Added JitPack + `BlurView:version-4.0.0`, `recyclerview:1.3.2`, `zxing:core:3.5.3`.
- Created `InAppUpdater.kt` (in-app streaming APK progress bar + `FileProvider` install + `REQUEST_INSTALL_PACKAGES`) and `VaultDocAdapter.kt` (Grid / Tile / List + async LRU thumbnail cache + Long-Press Multi-Select + 3-dots menu).
- Upgraded `UiKit.kt` (`BlurTarget` + `BlurView`, custom frosted dialogs & popup menus with zero stock gray chrome, theme color-mix press feedback on all buttons, interactive 3D swipe-to-flip ID card + full portrait mode with adaptive back address + ZXing QR, 4-corner perspective straightening `CropPreviewView`), `CustomerVaultPresenter.kt` (sync-first folder/file display, 2 tiny sync circles, Category -> Sub-Category -> Files + All-Files view, `+` quick action sheet, Studio fast picker & flexible save modes, encrypted Notes & To-Do inside Billing), `AdminSupportPresenter.kt` (full frosted glass conversion + zero role hints), `PortalApiClient.kt`, `MainActivity.kt` (clean Sign In | Sign Up + unified Forgot Password), and `LocalVaultCache.kt`.
- Workflows `.github/workflows/build-android.yml` & `release-all.yml` support persistent keystore decoding via `ANDROID_KEYSTORE_B64`, `ANDROID_STORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD` (all 4 secrets configured on GitHub).

---

## 2. Verification Status
- `python3 -m py_compile` across `portal/*.py`, `app/*.py`, `tests/*.py`: PASS.
- `QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v`: 22/22 PASS (including `test_05_v41_perspective_replace_notes_todos_and_unified_recover`).
- Static Kotlin audit across all 9 `.kt` files (`ANDROID_STATIC_AUDIT_CLEAN`): 0 missing drawables/fonts/symbols, 0 gray `MaterialAlertDialogBuilder` calls, balanced braces.
- `v4.0.0` GitHub Actions (`5234547...`) verified green across Linux, Windows, and persistently signed Android APK; `v4.1.0` commit/push/release pending final CI verification.

---

## 3. Exact Next Steps / Notes
1. **Verify `v4.1.0` CI & Release**: Commit, push to `main`, tag `v4.1.0`, and verify GitHub Actions `Build Android APK`, `Build Windows EXE`, and `Release Customer Desk Pro` complete with `conclusion: success`.
2. **Verify Live Render Deployment**: Confirm `https://customer-desk-pro.onrender.com/api/auth/config` updates to `version: "4.1.0"` once Render auto-deploys `main`. Note: `PORTAL_ALLOW_PUBLIC_REGISTER` on Render is currently `0` (`public_register_enabled: false`); flip to `1` on Render dashboard/API if public self-signup from the Android Sign Up tab should be open live.
3. **Optional Hot-Patch Signing Helper**: Use `~/.local/share/customer-desk/signing/hotpatch_ed25519.key` to sign modular zip patches served via `PORTAL_PATCH_MANIFEST` for zero-reinstall desktop module updates.
