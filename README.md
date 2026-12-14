# Customer Desk Pro

Offline Cross-Platform (`Linux` + `Windows`) `PySide6` + `SQLite` Customer Dashboard, Compact ID Card Profiles, 4-Tab Document Studio, Multi-File PDF Maker & Compressor, Wi-Fi QR Upload, Tasks & Multi-Date Payments Manager.

## Features (1–34)

- **Privacy-Safe Dashboard:** 5 KPI cards (with Today's Collection & 3-Day alert), custom-painted Calendar with pending badges, Date-wise Pending Tasks, **3-Day Urgent Expiring Menu**, Instant Clickable Search, Udhaar List, Reports & Bar Charts, Hot-Folder Auto-Watcher, Backup/Restore `.zip`, CSV Export, PIN Lock (`Ctrl+L`), and Dark/Light Theme toggle.
- **Compact ID Card Profile:** Glowing Circle Photo, Randomized Unique ID (`CUST-XXXXXX`), Contact & Stats, Printable QR ID Card, Family Links, 1-Click Copy Chips, and 4 dedicated popups (**Documents**, **Tasks** w/ Service Presets + Portal/Ref Tracker, **History**, **Payment History** w/ WhatsApp & PDF Receipt).
- **Documents Hub & PDF Toolkit:** Multi-file upload + Drag & Drop, Checklist Profiles (`General`, `Student`, `Job / Exam`, `Farmer`, `Business`), Built-in Document Preview (`Zoom`, `Rotate`, `PDF Pages`), **Multi-File PDF Maker & Target-KB Compressor**, **PDF Split / Extract / Lock / Unlock**, **Batch Multi-Page Scanner**, **Local Wi-Fi QR Phone Upload**, ZIP Bundle Export, and Trash / Restore.
- **4-Tab Document Studio:** Crop/Rotate/Flip, **4-Corner Perspective Straighten**, **CamScanner Enhance** (`Magic Color`, `B&W Scan`, Shadow Removal), **Smart 85.6×54mm ISO ID Stick**, **Passport Photo Sheet**, **Paper-Saver 2-in-1 / 4-in-1**, **Watermark & Signature Stamp**, and **Rename + Save New Version** (`v1`, `v2`, ...).

## Run on Linux

```bash
/home/yuvarudransh/Projects/customer-desk/launch.sh
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s /home/yuvarudransh/Projects/customer-desk/tests -v
```

## Run & Build `.exe` on Windows 10/11

1. **Direct Run (with Python 3.11+):**
   ```powershell
   pip install -r requirements.txt
   .\launch.bat
   ```
2. **Build Standalone `.exe` Locally on Windows:**
   - Double-click `build_windows.bat` -> creates `dist\CustomerDeskPro.exe`.
3. **Automatic Cloud Build via GitHub Actions:**
   - Push this repository to GitHub; `.github/workflows/build-windows.yml` runs the test suite on `windows-latest` and produces `CustomerDeskPro.exe` + `CustomerDeskPro-Windows-x64.zip` in the Actions **Artifacts** tab.
