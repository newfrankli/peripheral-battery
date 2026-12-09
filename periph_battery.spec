# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for 外设电量 (Peripheral Battery).

Single-file, windowed (no console) build.  Nothing but the source modules is
bundled -- fonts are read from C:\\Windows\\Fonts and the HID/desktop APIs come
straight from ctypes, so there is no data payload to carry.

Build with:  python -m PyInstaller --noconfirm --clean periph_battery.spec
"""
import os

# PyInstaller runs the spec with the project directory as cwd.
HERE = os.getcwd()

a = Analysis(
    ["app.pyw"],
    pathex=[HERE],
    binaries=[],
    # app.ico rides along so the tray icon can be loaded from the multi-size
    # file (sharp at 16px) instead of letting the shell shrink a 32px resource
    datas=[(os.path.join(HERE, "app.ico"), ".")],
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.font"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # nothing here is used; keeping them out cuts the exe roughly in half
        "numpy", "scipy", "pandas", "matplotlib", "PIL.ImageQt",
        "PIL.ImageTk", "pytest", "setuptools", "pip", "unittest",
        "pydoc", "doctest", "email", "html", "http", "xmlrpc", "sqlite3",
        "multiprocessing", "asyncio", "concurrent", "curses", "decimal",
        "lib2to3", "distutils",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="外设电量",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(HERE, "app.ico"),
    version=os.path.join(HERE, "version_info.txt"),
)
