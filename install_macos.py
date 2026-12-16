"""Install the local menu bar build for the current macOS user."""

import os
import plistlib
import subprocess
from pathlib import Path

LABEL = "local.milight.menubar"
SOURCE = Path(__file__).resolve().parent / "dist/MiLight.app"
BUNDLE = Path.home() / "Library/Application Support/MiLight/MiLight.app"
AGENT = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"
DOMAIN = f"gui/{os.getuid()}"


def verify(bundle):
    with (bundle / "Contents/Info.plist").open("rb") as file:
        info = plistlib.load(file)
    if info.get("CFBundleIdentifier") != LABEL or not info.get("LSUIElement"):
        raise SystemExit("安装包标识或菜单栏设置不匹配")
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", bundle], check=True
    )


def install():
    verify(SOURCE)
    if BUNDLE.exists() or AGENT.exists():
        raise SystemExit("已安装 MiLight，未覆盖已有文件。")
    BUNDLE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    subprocess.run(["/usr/bin/ditto", SOURCE, BUNDLE], check=True)
    verify(BUNDLE)
    program = str(BUNDLE / "Contents/MacOS/MiLight")
    AGENT.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with AGENT.open("xb") as file:
        plistlib.dump(
            {
                "Label": LABEL,
                "ProgramArguments": [program],
                "LimitLoadToSessionType": "Aqua",
                "RunAtLoad": True,
                "KeepAlive": False,
            },
            file,
        )
    subprocess.run(["/usr/bin/plutil", "-lint", AGENT], check=True)
    subprocess.run(["/bin/launchctl", "bootstrap", DOMAIN, AGENT], check=True)


if __name__ == "__main__":
    install()
