# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Customer Desk Pro (Windows standalone .exe)."""

from pathlib import Path

ROOT = Path(SPECPATH)
APP_DIR = ROOT / "app"
ICO_FILE = ROOT / "installer" / "app_icon.ico"

a = Analysis(
    [str(APP_DIR / "main.py")],
    pathex=[str(APP_DIR)],
    binaries=[],
    datas=[
        (str(APP_DIR / "logo.svg"), "."),
        (str(APP_DIR / "fonts"), "fonts"),
    ],
    hiddenimports=[
        "db",
        "doc_engine",
        "hotpatch",
        "image_lab_engine",
        "pdf_toolkit_engine",
        "qr_wifi_engine",
        "sync_engine",
        "vault_ops_engine",
        "ui_theme",
        "ui_icons",
        "ui_doc_views",
        "ui_widgets",
        "ui_crop_canvas",
        "ui_doc_preview",
        "ui_doc_studio",
        "ui_doc_tools_dialogs",
        "ui_documents_dialog",
        "ui_dashboard_tools",
        "ui_profile_dialog",
        "ui_sync_dialog",
        "ui_portal_login",
        "ui_customer_window",
        "ui_admin_window",
        "ui_3d_card",
        "ui_cloud_settings",
        "local_legacy_migrator",
        "local_sync_queue",
        "net_client",
        "updater",
        "PySide6.QtSvg",
        "PySide6.QtPrintSupport",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "pypdf",
        "pypdfium2",
        "numpy",
        "PIL",
        "cryptography",
        "cryptography.hazmat.primitives.asymmetric.ed25519",
        "cryptography.hazmat.primitives.ciphers.aead",
        "cryptography.hazmat.primitives.kdf.hkdf",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="CustomerDeskPro",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICO_FILE) if ICO_FILE.is_file() else None,
)
