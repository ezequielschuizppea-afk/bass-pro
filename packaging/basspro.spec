# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / 'frontend' / 'dist'), 'frontend/dist'),
]
# Include music21 metadata/corpus-free essential files if needed (skip huge corpus!)
try:
    for src, dst in collect_data_files('guitarpro'):
        datas.append((src, dst))
except Exception:
    pass

hiddenimports = [
    'flask_cors',
    'guitarpro',
    'guitarpro.gp3',
    'guitarpro.gp4',
    'guitarpro.gp5',
    'guitarpro.io',
    'guitarpro.models',
    'fitz',
    'pymupdf',
    'fontTools',
    'fontTools.ttLib',
    'fontTools.cffLib',
    'fontTools.pens',
    'fontTools.pens.boundsPen',
    'fontTools.pens.recordingPen',
    'backend.audio_store',
    'backend.gpif',
    'backend.gtp_io',
    'backend.jianpu',
    'backend.score_model',
    'backend.server',
] + collect_submodules('backend.pdf_engine')

excludes = [
    'cv2',
    'rapidocr_onnxruntime',
    'onnxruntime',
    'torch',
    'torchvision',
    'torchaudio',
    'tensorflow',
    'scipy',
    'matplotlib',
    'pandas',
    'tkinter',
    'playwright',
    'IPython',
    'jupyter',
    'notebook',
    'pytest',
    'PyQt5',
    'PyQt6',
    'PySide2',
    'PySide6',
    'wx',
    'sklearn',
    'music21.corpus',
    'music21.test',
    'music21.alpha',
    'music21.demos',
    'music21.graph',
    'music21.lily',
    'music21.omr',
]

a = Analysis(
    [str(ROOT / 'run.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='BassPro',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    icon=str(ROOT / 'packaging' / 'basspro.ico'),
)
