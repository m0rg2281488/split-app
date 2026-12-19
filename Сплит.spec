# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all

datas = [('index.html', '.'), ('easter_egg.jpg', '.')]
binaries = []
hiddenimports = ['julius', 'einops', 'lameenc', 'yaml', 'tqdm', 'demucs.separate', 'demucs.pretrained', 'demucs.hdemucs', 'demucs.apply', 'demucs.transformer', 'torch', 'bsdiff4']
datas += collect_data_files('demucs')
hiddenimports += collect_submodules('demucs')
tmp_ret = collect_all('imageio_ffmpeg')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


import os

_EXCLUDED_TORCH_DLLS = {
    "cudnn_adv64_9.dll",
    "cudnn_ops64_9.dll",
    "cudnn_heuristic64_9.dll",
    "cudnn_engines_runtime_compiled64_9.dll",
    "cudnn_cnn64_9.dll",
    "cudnn_engines_precompiled64_9.dll",
    "curand64_10.dll",
    "cusolverMg64_11.dll",
    "nvrtc64_120_0.dll",
    "nvrtc64_120_0.alt.dll",
    "nvrtc-builtins64_128.dll",
    "nvperf_host.dll",
    "nvperf_target.dll",
    "caffe2_nvrtc.dll",
    "cusolver64_11.dll",
    "cusparse64_12.dll",
    "nvJitLink_120_0.dll",
}

a = Analysis(
    ['server.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
a.binaries = [
    b for b in a.binaries
    if os.path.basename(b[0]) not in _EXCLUDED_TORCH_DLLS
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Сплит',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
