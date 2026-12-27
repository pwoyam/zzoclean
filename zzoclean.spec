# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for zzoClean — builds a standalone app on macOS and Windows.

Usage (from the repository root):

    pyinstaller zzoclean.spec --noconfirm

macOS  -> dist/zzoclean/zzoclean + dist/zzoClean.app
Windows -> dist\\zzoclean\\zzoclean.exe
"""
import sys

block_cipher = None

a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('zzoclean/web/templates', 'zzoclean/web/templates'),
        ('zzoclean/web/static', 'zzoclean/web/static'),
    ],
    hiddenimports=[
        'flask',
        'jinja2',
        'werkzeug',
        'waitress',
        'psutil',
        'send2trash',
        'zzoclean.platform_mac',
        'zzoclean.platform_win',
        'zzoclean.platform_linux',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', 'matplotlib', 'numpy', 'scipy', 'pandas',
        'PyQt5', 'PyQt6', 'PySide2', 'PySide6',
        'IPython', 'jupyter', 'notebook', 'pytest',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='zzoclean',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='zzoclean',
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='zzoClean.app',
        icon=None,
        bundle_identifier='com.pwoyam.zzoclean',
        info_plist={
            'CFBundleName': 'zzoClean',
            'CFBundleDisplayName': 'zzoClean',
            'CFBundleShortVersionString': '1.0.0',
            'CFBundleVersion': '1.0.0',
            'NSHighResolutionCapable': True,
            'LSMinimumSystemVersion': '10.15',
            'NSRequiresAquaSystemAppearance': False,
        },
    )
