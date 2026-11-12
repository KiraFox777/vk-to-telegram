# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


a = Analysis(
    ['desktop_app.py'],
    pathex=[],
    binaries=[(str(Path(SPECPATH) / "tools" / "thronectl" / "unpacked" / "thronectl-v0.2.0-windows-amd64" / "thronectl.exe"), "tools/thronectl/unpacked/thronectl-v0.2.0-windows-amd64")],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='VKTelegramPanel',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=str(Path(SPECPATH) / 'FomBot.ico'),
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='VKTelegramPanel',
)
