# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

import shutil
import sys

hiddenimports = []
hiddenimports += collect_submodules('yt_dlp')


a = Analysis(
    ['app.py'],
    pathex=[],
    # en Mac van dentro (PyInstaller arrastra sus librerías): quien usa la app no tiene por qué saber instalarlos
    binaries=[(shutil.which(n), '.') for n in ('ffmpeg', 'ffprobe')] if sys.platform == 'darwin' else [],
    datas=[('assets', 'assets')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # herramientas de desarrollo que arrastra collect_submodules y la app nunca usa
    excludes=['setuptools', 'pkg_resources', 'PyInstaller', 'pefile', 'altgraph', '_pyrepl', 'pydoc_data'],
    noarchive=False,
    optimize=0,
)

# Fuera lo que se descomprime en cada arranque sin usarse: el OpenGL por software de Qt (la app no usa OpenGL; VLC pinta
# en su propia ventana) y las traducciones de Qt salvo la española, que es la única que se carga.
a.binaries = [b for b in a.binaries if not b[0].replace('\\', '/').endswith('/opengl32sw.dll')]
a.datas = [d for d in a.datas if '/translations/' not in d[0].replace('\\', '/') or d[0].endswith('qtbase_es.qm')]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='AnimeR',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # los binarios comprimidos con UPX disparan antivirus en descargas sin firmar
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icon.png'],
)

if sys.platform == 'darwin':
    app = BUNDLE(exe, name='AnimeR.app', icon='assets/icon.png', bundle_identifier='com.artoch07.animer')

