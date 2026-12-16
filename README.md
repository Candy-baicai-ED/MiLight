# MiLight

在 macOS 菜单栏直接控制米家显示器挂灯 2（`xiaomi.light.bar2`）。点击小灯即可开关灯、调节亮度和色温，或切换学习、办公、休闲、夜间四个场景。优先通过局域网控制，连接失败时切换到米家云端，恢复后自动切回。

## 快速开始

已在 Apple Silicon Mac 和 Python 3.12 上测试。请先用米家 App 配对挂灯，将 Mac 和挂灯接入可互通的局域网。仓库提供源码和打包脚本，每位用户需使用自己的米家账号登录。

```sh
git clone https://github.com/Candy-baicai-ED/MiLight.git
cd MiLight
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python milight.py
```

首次运行时在终端扫码登录。默认设备名为 `米家显示器挂灯2`，如已改名，可运行 `.venv/bin/python milight.py "书房挂灯"`。确认小灯菜单能正常控制后，如需登录 Mac 时自动启动，请先从菜单退出源码版，再按下文构建和安装。常驻版默认按原设备名查找，使用其他名称时请在构建前修改 `transport.py` 中的 `DEFAULT_NAME`。

## 菜单栏常驻版

登录当前 macOS 账号时，系统自动在右上角显示小灯。点击小灯展开控制面板。没有主窗口、Dock 图标或终端窗口。点菜单中的“退出”会停止本次运行，下次登录时再次启动。

后台程序装在 `~/Library/Application Support/MiLight/MiLight.app`，登录项为 `~/Library/LaunchAgents/local.milight.menubar.plist`。程序自带 Python 运行环境，不依赖项目目录或虚拟环境。

- 本次登录中退出后立即恢复可运行 `launchctl kickstart "gui/$(id -u)/local.milight.menubar"`。
- 若要停用自动启动，运行 `launchctl bootout "gui/$(id -u)/local.milight.menubar"`，再把上述 plist 移出 LaunchAgents 目录。
- 只读检查可运行 `"$HOME/Library/Application Support/MiLight/MiLight.app/Contents/MacOS/MiLight" --check`。退出码 0 表示局域网可用，2 表示通过云端读取，1 表示读取失败。

## 登录与隐私

- 首次在交互式终端启动且没有米家登录记录时，使用米家 App 扫码。登录过期时运行 `.venv/bin/python milight.py --login`，然后重启程序。
- 第一次获取连接信息需要访问米家云端。局域网凭据保存在 macOS 钥匙串的 `MiLight LAN` 项，按账号和灯名区分。保留本机登录文件即可使用缓存离线启动。钥匙串不可用时仅在内存中使用连接信息，下次启动重新查询。更换同名挂灯时可删除对应钥匙串项后重启。
- 米家登录信息沿用 `~/.config/mijia-api/auth.json`。请勿分享该文件、二维码或钥匙串内容。

## 控制与同步

菜单和图标提示显示最近一次成功通信的通道。开关、亮度、色温、快捷场景共用一个后台线程。滑块停止变化 150 ms 后发送，连续操作只保留每个属性的最新目标。写入确认后约 650 ms 再回读。打开菜单、手动刷新和每 8 秒轮询会同步外部更改，拖动时避免覆盖当前输入。

局域网握手和单次请求各限时 650 ms。失败后使用米家云端实时读取，云端单次连接和读取超时分别为 2 秒和 3 秒。写入回包丢失时先核对实际值，再补写缺少的属性。恢复探测只读，失败后最短间隔依次为 8、16、32、60 秒。在持续失败时也会重新查询同一设备的 IP 和 Token。

如果持续显示云端，检查 Mac 和挂灯是否能在局域网内互通，以及 macOS 是否允许启动程序的终端访问本地网络。无需重置挂灯或重新配对遥控器。

## 测试

`.venv/bin/python -m unittest -v` 使用模拟设备和离屏 Qt 面板，不读写真实设备。单独运行原有的 `test_light.py` 会实际开灯、多次改变亮度和色温，结束时设置为 60% 和 4000 K。

升级依赖后需复核 python-miio 的握手超时以及 mijiaAPI 的实时读取接口。当前版本中默认云端查询曾在局域网写入后返回旧值，因此使用 `datasource=2`。

## 在 Apple Silicon 上构建

```sh
.venv/bin/python -m pip install -r requirements.txt -r requirements-build.txt
.venv/bin/python -m PyInstaller MiLight.spec
```

首次安装可运行 `.venv/bin/python install_macos.py`，它会检查本地签名、复制程序并注册当前用户的登录项。安装脚本不会覆盖已有安装。
