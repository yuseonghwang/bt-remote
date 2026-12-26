# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for BT Remote Server (one-file, windowed EXE).
# Build:  python -m PyInstaller --noconfirm --clean bt_remote_server.spec
# Output: dist/BT-Remote-Server.exe

from pathlib import Path

spec_dir = Path(SPECPATH).resolve()
icon_file = spec_dir / "assets" / "bt_remote.ico"

a = Analysis(
    [str(spec_dir / "main.py")],
    pathex=[str(spec_dir)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "pystray._win32",
        "PIL._tkinter_finder",
        "mss.windows",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["numpy", "matplotlib", "pandas", "scipy", "cv2", "PyQt5", "PyQt6"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="BT-Remote-Server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=str(icon_file) if icon_file.exists() else None,
)
