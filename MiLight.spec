# macOS menu bar agent, with its own Python and Qt runtime.
from PyInstaller.utils.hooks import copy_metadata

a = Analysis(
    ["milight.py"],
    datas=copy_metadata("python-miio"),
    hiddenimports=["keyring.backends.macOS", "keyring.backends.macOS.api"],
    excludes=["tkinter", "pytest", "unittest.mock", "PySide6.QtWebEngineCore"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="MiLight", console=False, argv_emulation=False, target_arch="arm64",
)
coll = COLLECT(exe, a.binaries, a.datas, name="MiLight")
app = BUNDLE(
    coll,
    name="MiLight.app",
    bundle_identifier="local.milight.menubar",
    version="1.0.0",
    info_plist={
        "LSUIElement": True,
        "LSMultipleInstancesProhibited": True,
        "NSHighResolutionCapable": True,
        "NSLocalNetworkUsageDescription": "MiLight 通过局域网读取和控制你的米家显示器挂灯。",
    },
)
