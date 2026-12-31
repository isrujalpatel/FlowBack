# PyInstaller spec for FlowBack local service (Windows build)
# Run on Windows: pyinstaller --distpath installer/dist --workpath installer/build installer/flowback_agent.spec

import os
from PyInstaller.utils.hooks import collect_submodules

REPO_ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))

hidden_imports = [
    'uvicorn.logging',
    'uvicorn.loops.auto',
    'uvicorn.protocols.http.auto',
    'uvicorn.protocols.websockets.auto',
    'uvicorn.lifespan.on',
    'win32gui',
    'win32process',
    'win32api',
]
hidden_imports += collect_submodules('agent')
hidden_imports += collect_submodules('backend')
hidden_imports += collect_submodules('intelligence')
hidden_imports += collect_submodules('sklearn')

a = Analysis(
    [os.path.join(SPECPATH, 'flowback_launcher.py')],
    pathex=[REPO_ROOT],
    binaries=[],
    datas=[],
    hiddenimports=hidden_imports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='flowback-service',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
