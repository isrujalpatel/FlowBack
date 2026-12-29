# PyInstaller spec for FlowBack local service (Windows build)
# Run on Windows: pyinstaller installer/flowback_agent.spec

a = Analysis(
    ['flowback_launcher.py'],
    pathex=['..'],
    binaries=[],
    datas=[],
    hiddenimports=[
        'uvicorn.logging',
        'uvicorn.loops.auto',
        'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets.auto',
        'uvicorn.lifespan.on',
        'agent.monitors.windows_monitor',
        'sklearn.ensemble',
        'win32gui',
        'win32process',
        'win32api',
    ],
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
