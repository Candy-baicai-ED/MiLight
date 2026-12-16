import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

# mijiaAPI checks stdout.isatty() at import time. A GUI launcher can omit stdout.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")

from PySide6.QtCore import QLockFile, QTimer, Qt, Signal, QObject, Slot
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QPen
from PySide6.QtWidgets import (
    QApplication,
    QSystemTrayIcon,
    QMenu,
    QWidgetAction,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
)

from controller import Controller
from transport import DEFAULT_NAME, Account, LoginRequired
from mijiaAPI import LoginError


class Bridge(QObject):
    done = Signal(object, object)


class App(QObject):
    def __init__(self, app, name):
        super().__init__()
        self.channel = None
        self.closing = False
        self.controller = Controller(name)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.bridge = Bridge()
        self.bridge.done.connect(self.finished, Qt.ConnectionType.QueuedConnection)
        app.aboutToQuit.connect(self.close)
        self.busy = False
        self.pending = {}
        self.ready = False
        self.on = False
        self.tray = QSystemTrayIcon(self.icon(), app)
        self.tray.setToolTip("MiLight")
        self.menu = QMenu()
        self.panel = QWidget()
        self.panel.setMinimumWidth(290)
        layout = QVBoxLayout(self.panel)
        layout.addWidget(QLabel("<b>MiLight · 米家挂灯 2</b>"))
        self.status = QLabel("正在连接…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.power = QPushButton("开关灯")
        self.power.clicked.connect(lambda: self.queue({"on_2": not self.on}, True))
        layout.addWidget(self.power)
        self.sliders = {}
        self.labels = {}
        for key, title, lo, hi, step in [
            ("brightness", "亮度", 1, 100, 1),
            ("color_temperature", "色温", 2700, 6500, 100),
        ]:
            label = QLabel(title)
            layout.addWidget(label)
            self.labels[key] = label
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(lo, hi)
            slider.setSingleStep(step)
            slider.setTracking(True)
            slider.valueChanged.connect(lambda v, k=key: self.changed(k, v))
            layout.addWidget(slider)
            self.sliders[key] = slider
        row = QHBoxLayout()
        self.scenes = []
        for title, b, t in [
            ("学习", 85, 4500),
            ("办公", 70, 5000),
            ("休闲", 40, 3500),
            ("夜间", 15, 2700),
        ]:
            btn = QPushButton(title)
            btn.clicked.connect(
                lambda _, b=b, t=t: self.queue(
                    {"on_2": True, "brightness": b, "color_temperature": t}, True
                )
            )
            row.addWidget(btn)
            self.scenes.append(btn)
        layout.addLayout(row)
        action = QWidgetAction(self.menu)
        action.setDefaultWidget(self.panel)
        self.menu.addAction(action)
        self.menu.addAction("刷新状态", self.refresh)
        self.menu.addSeparator()
        self.menu.addAction("退出", app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.show()
        self.debounce = QTimer()
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(150)
        self.debounce.timeout.connect(self.flush)
        self.verify = QTimer()
        self.verify.setSingleShot(True)
        self.verify.setInterval(650)
        self.verify.timeout.connect(self.refresh)
        self.menu.aboutToShow.connect(self.refresh)
        self.poll = QTimer()
        self.poll.setInterval(8000)
        self.poll.timeout.connect(self.refresh)
        self.poll.start()
        self.enable()
        self.refresh()

    def icon(self):
        p = QPixmap(32, 32)
        p.fill(Qt.GlobalColor.transparent)
        painter = QPainter(p)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#e5a93f"), 3))
        painter.drawEllipse(8, 3, 16, 17)
        painter.drawLine(12, 23, 20, 23)
        painter.drawLine(13, 28, 19, 28)
        painter.end()
        return QIcon(p)

    def enable(self):
        self.power.setEnabled(self.ready and not self.busy)
        for s in self.sliders.values():
            s.setEnabled(self.ready and self.on)
        for b in self.scenes:
            b.setEnabled(self.ready and not self.busy)

    def changed(self, key, v):
        self.label(key, v)
        self.queue({key: v})

    def label(self, key, v):
        self.labels[key].setText(
            f"亮度  {v}%" if key == "brightness" else f"色温  {v} K"
        )

    def queue(self, changes, immediate=False):
        self.verify.stop()
        self.pending.update(changes)
        if immediate:
            self.debounce.stop()
            self.flush()
        else:
            self.debounce.start()

    def flush(self):
        if self.busy or not self.pending:
            return
        changes = self.pending
        self.pending = {}
        self.submit(self.controller.apply, changes)

    def refresh(self):
        if (
            not self.verify.isActive()
            and not self.busy
            and not self.pending
            and not any(s.isSliderDown() for s in self.sliders.values())
        ):
            self.submit(self.controller.read)

    def submit(self, fn, *args):
        self.busy = True
        self.writing = bool(args)
        self.enable()
        if self.writing or not self.ready:
            self.status.setText(
                (self.channel + " · " if self.channel else "") + "同步中…"
            )
        future = self.pool.submit(fn, *args)

        def done(f):
            try:
                result = f.result()
            except (LoginRequired, LoginError):
                self.bridge.done.emit(None, "请运行 python milight.py --login 后重启")
            except Exception:
                self.bridge.done.emit(None, "通信失败，将自动重试")
            else:
                self.bridge.done.emit(result, None)

        future.add_done_callback(done)

    @Slot(object, object)
    def finished(self, result, error):
        if self.closing:
            return
        self.busy = False
        if error:
            self.channel = None
            self.ready = False
            self.status.setText(error)
            self.tray.setToolTip("MiLight · " + error)
            if self.writing:
                self.verify.start()
        else:
            self.channel = result.channel
            self.tray.setToolTip("MiLight · " + self.channel)
            self.ready = True
            self.on = result.values.get("on_2", self.on)
            self.power.setText("关闭挂灯" if self.on else "打开挂灯")
            for key, v in result.values.items():
                if key not in self.sliders:
                    continue
                s = self.sliders[key]
                if key not in self.pending and not s.isSliderDown():
                    s.blockSignals(True)
                    s.setValue(v)
                    s.blockSignals(False)
                    self.label(key, v)
            if self.writing and not self.pending:
                self.verify.start()
            self.status.setText(
                self.channel + " · " + ("灯光开启" if self.on else "灯光关闭")
            )
        self.enable()
        if not self.debounce.isActive():
            self.flush()

    def close(self):
        self.closing = True
        for timer in (self.poll, self.debounce, self.verify):
            timer.stop()
        self.tray.hide()
        self.pool.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    login_only = sys.argv[1:] == ["--login"]
    check_only = sys.argv[1:] == ["--check"]
    try:
        if login_only or (
            not check_only and sys.stdout.isatty() and not Account().auth_data
        ):
            print("如出现二维码，请用米家 App 扫码登录。")
            Account().login()
    except Exception:
        sys.exit("米家登录失败，请在交互式终端重试。")
    if login_only:
        sys.exit(0)
    if check_only:
        # Packaged read-only diagnostic. Never print credentials or API errors.
        try:
            status = Controller(DEFAULT_NAME).read()
        except Exception:
            sys.exit(1)
        sys.exit(0 if status.channel == "局域网" else 2)
    instance = QLockFile(
        os.path.join(tempfile.gettempdir(), f"MiLight-{os.getuid()}.lock")
    )
    instance.setStaleLockTime(0)
    if not instance.tryLock(0):
        sys.exit(0)
    app = QApplication(sys.argv)
    app.setApplicationName("MiLight")
    app.aboutToQuit.connect(instance.unlock)
    app.setQuitOnLastWindowClosed(False)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        sys.exit("系统菜单栏不可用")
    name = next((arg for arg in sys.argv[1:] if not arg.startswith("-")), DEFAULT_NAME)
    ui = App(app, name)
    sys.exit(app.exec())
