# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_submodules

mutagen_hiddenimports = collect_submodules('mutagen')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('local_music.ico', '.'), ('local_music_moon.ico', '.'), ('image.png', '.'), ('assets/local_music_moon.png', 'assets')],
    hiddenimports=['vlc'] + mutagen_hiddenimports,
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
    name='YandexMusicLocal',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['local_music.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='YandexMusicLocal',
)
