# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_submodules

datas = [('assets', 'assets')]
hiddenimports = ['google.genai', 'google.genai.types', 'PIL', 'PIL._tkinter_finder', 'PIL.ImageTk', 'pyperclip', 'keyboard', 'speech_recognition', 'sounddevice', '_sounddevice', '_sounddevice_data', 'numpy', 'pyautogui', 'psutil', 'mouseinfo', 'pygetwindow', 'pyrect', 'pyscreeze', 'pytweening']
datas += collect_data_files('_sounddevice_data')
datas += collect_data_files('speech_recognition')
datas += collect_data_files('google.genai')
hiddenimports += collect_submodules('google.genai')
hiddenimports += collect_submodules('speech_recognition')


a = Analysis(
    ['code.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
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
    a.binaries,
    a.datas,
    [],
    name='MeoAssist',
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
)
