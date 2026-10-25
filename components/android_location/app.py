"""Separate Qt application; no imports or control of the attendance/iPhone client."""

import os
import queue
import shutil
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .backend import Adb, Backend, DeviceError
from .presets import load, point
from .runtime import Diagnostics, base_directory, resources, settings


class Worker(QThread):
    snapshot = Signal(dict)
    done = Signal(bool)

    def __init__(self, backend, config, diagnostics):
        super().__init__()
        self.backend, self.config, self.diagnostics = backend, config, diagnostics
        self.commands = queue.Queue()
        self.devices = []
        self.last_scan_error = ""

    def publish(self, message, busy=False):
        self.snapshot.emit(
            {
                "devices": self.devices,
                "active": self.backend.session is not None,
                "recovery": self.backend.recovery,
                "blocked": self.backend.blocked,
                "busy": busy,
                "message": message,
            }
        )

    def finish(self, restored):
        try:
            self.backend.adb.stop()
        except Exception as exc:
            self.diagnostics.record("adb_shutdown_error", exc)
        self.done.emit(restored)

    def run(self):
        next_scan = next_update = 0.0
        message = "等待手机连接，请开启 USB 调试并确认授权。"
        if self.backend.recovery:
            message = "发现未完成的恢复记录，请连接原手机后点击恢复定位。"
        if self.backend.blocked:
            message = "恢复记录损坏，已暂停写入；请导出诊断并检查本组件的数据目录。"
        self.publish(message)
        while True:
            try:
                command = self.commands.get(timeout=0.1)
            except queue.Empty:
                command = None
            if command is not None:
                operation, arguments = command
                self.diagnostics.record(operation + "_started")
                self.publish("正在处理，请保持手机连接并解锁。", True)
                try:
                    if operation == "apply":
                        self.backend.apply(*arguments)
                        message = "正在持续更新测试位置。退出或拔线前，请先恢复定位。"
                        next_update = time.monotonic() + self.config["update_interval"]
                    elif operation == "restore":
                        self.backend.restore()
                        message = "已移除测试定位源并恢复原权限，等待系统重新取得真实位置。"
                    elif operation == "scan":
                        next_scan = 0
                    elif operation == "close":
                        self.backend.restore()
                    self.diagnostics.record(operation + "_success")
                except Exception as exc:
                    self.diagnostics.record(operation + "_error", exc)
                    message = (
                        str(exc)
                        if isinstance(exc, (DeviceError, ValueError))
                        else "操作异常，请导出本组件诊断。"
                    )
                    if operation == "close":
                        self.finish(False)
                        return
                if operation == "close":
                    self.finish(True)
                    return
                self.publish(message)
            now = time.monotonic()
            if now >= next_update and self.backend.session and not self.backend.recovery:
                next_update = now + self.config["update_interval"]
                try:
                    self.backend.tick()
                except Exception as exc:
                    self.diagnostics.record("update_error", exc)
                    message = "位置更新中断。请连接原手机，点击恢复定位后再应用。"
                    self.publish(message)
            if now >= next_scan:
                next_scan = now + self.config["scan_interval"]
                try:
                    self.devices = self.backend.adb.devices()
                    if (
                        self.last_scan_error
                        and not self.backend.session
                        and not self.backend.blocked
                    ):
                        message = "设备检测已恢复，请手动选择地点并应用。"
                    self.last_scan_error = ""
                except Exception as exc:
                    error_type = type(exc).__name__
                    if error_type != self.last_scan_error:
                        self.diagnostics.record("scan_error", exc)
                    self.last_scan_error = error_type
                    self.devices = []
                    if not self.backend.session:
                        message = (
                            str(exc)
                            if isinstance(exc, DeviceError)
                            else "设备检测异常，请导出诊断。"
                        )
                self.publish(message)


class Controller(QObject):
    changed = Signal()
    locationsChanged = Signal()
    exited = Signal(bool)

    def __init__(self, directory, config, backend=None, presets_path=None):
        super().__init__()
        self.directory, self.config = directory, config
        self.diagnostics = Diagnostics(directory)
        self.worker = Worker(
            backend or Backend(Adb(resources(), directory, config), directory),
            config,
            self.diagnostics,
        )
        self.worker.snapshot.connect(self.receive)
        self.worker.done.connect(self.exited)
        self.closing = False
        self._state = {
            "devices": [],
            "active": False,
            "busy": False,
            "recovery": False,
            "blocked": False,
            "message": "准备就绪",
            "selectedIndex": -1,
        }
        self.presets_path = presets_path or directory / "location.md"
        self._locations = []
        self.reloadLocations()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return {**self._state, "closing": self.closing, "version": __version__}

    @Property("QVariantList", notify=locationsChanged)
    def locations(self):
        return self._locations

    @Slot(dict)
    def receive(self, state):
        previous = self._state["devices"]
        index = self._state["selectedIndex"]
        selected = previous[index]["serial"] if 0 <= index < len(previous) else None
        devices = state["devices"]
        index = next(
            (i for i, d in enumerate(devices) if d["serial"] == selected),
            0 if not previous and len(devices) == 1 else -1,
        )
        self._state.update(state, selectedIndex=index)
        self.changed.emit()

    @Slot(int)
    def selectDevice(self, index):
        if not self._state["busy"]:
            self._state["selectedIndex"] = index if 0 <= index < len(self._state["devices"]) else -1
            self.changed.emit()

    @Slot()
    def reloadLocations(self):
        try:
            self._locations = load(self.presets_path)
        except (OSError, ValueError) as exc:
            self.diagnostics.record("presets_error", exc)
            self._state["message"] = "地点清单无法读取，请检查本组件 data/location.md。"
        self.locationsChanged.emit()
        self.changed.emit()

    def enqueue(self, operation, arguments=()):
        if self._state["busy"] or self.closing:
            return
        self._state["busy"] = True
        self.worker.commands.put((operation, arguments))
        self.changed.emit()

    @Slot(str, str, str)
    def apply(self, longitude, latitude, system):
        try:
            position = point(longitude, latitude, system)
            index = self._state["selectedIndex"]
            if index < 0 or index >= len(self._state["devices"]):
                raise DeviceError("请先连接并选择一台 USB 手机。")
            device = self._state["devices"][index]
            if device["state"] != "device":
                raise DeviceError("请解锁手机，允许 USB 调试，并等待设备状态变为已连接。")
            self.enqueue("apply", (device["serial"], *position))
        except (ValueError, DeviceError) as exc:
            self._state["message"] = str(exc)
            self.changed.emit()

    @Slot()
    def restore(self):
        self.enqueue("restore")

    @Slot()
    def scan(self):
        self.enqueue("scan")

    @Slot()
    def exportDiagnostics(self):
        try:
            self.diagnostics.record("export")
            path = self.diagnostics.export()
            self._state["message"] = f"诊断已导出：{path.name}（不含设备标识或坐标）"
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        except OSError:
            self._state["message"] = "诊断导出失败，请检查数据目录写入权限。"
        self.changed.emit()

    @Slot()
    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        self.worker.commands.put(("close", ()))
        self.changed.emit()


def main():
    if "--tools-smoke-test" in sys.argv:
        import json

        directory = Path(os.environ["ZJU_ANDROID_SMOKE_DIR"])
        try:
            adb = Adb(resources(), directory, settings(directory))
            output = adb.run("version")  # Host executable check; no device/service commands.
            success = "Android Debug Bridge version" in output
        except Exception:
            success = False
        (directory / "tools-smoke.json").write_text(
            json.dumps({"version_ok": success}), encoding="utf-8"
        )
        return 0 if success else 1
    smoke = "--smoke-test" in sys.argv
    directory = Path(os.environ["ZJU_ANDROID_SMOKE_DIR"]) if smoke else base_directory() / "data"
    os.environ["QML_DISK_CACHE_PATH"] = str(directory / "cache/qml")
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Android USB 定位")
    if os.name == "nt" and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf"):
            QFontDatabase.addApplicationFont(str(fonts / name))
    app.setFont(QFont("Microsoft YaHei UI", 10))
    QQuickStyle.setStyle("Basic")
    try:
        config = settings(directory)
        seed = resources() / "location.md"
        if not (directory / "location.md").exists() and seed.is_file():
            shutil.copy2(seed, directory / "location.md")
        controller = Controller(directory, config)
    except Exception:
        QMessageBox.critical(
            None, "Android USB 定位", "组件初始化失败，请检查安装目录与 data/config.toml。"
        )
        return 1
    server = None
    if not smoke:
        import hashlib

        name = "zju-android-" + hashlib.sha256(str(directory).encode()).hexdigest()[:16]
        socket = QLocalSocket()
        socket.connectToServer(name)
        if socket.waitForConnected(300):
            socket.write(b"show")
            socket.waitForBytesWritten(500)
            return 0
        server = QLocalServer(app)
        if not server.listen(name):
            return 1
    root = (
        Path(sys._MEIPASS) / "android_location/qml"
        if getattr(sys, "frozen", False)
        else Path(__file__).with_name("qml")
    )
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("android", controller)
    engine.load(QUrl.fromLocalFile(str(root / "Main.qml")))
    if not engine.rootObjects():
        return 1
    window = engine.rootObjects()[0]
    if server:

        def show_window():
            client = server.nextPendingConnection()
            if client:
                client.close()
                client.deleteLater()
            window.showNormal()
            window.raise_()
            window.requestActivate()

        server.newConnection.connect(show_window)

    def finished(restored):
        controller.worker.wait(2000)
        if not restored:
            QMessageBox.warning(
                None,
                "定位恢复未完成",
                "请重新连接原手机并重新打开本组件，点击恢复定位。恢复记录已保留。",
            )
        app.quit()

    controller.exited.connect(finished)
    window.show()
    if smoke:

        def capture():
            window.grabWindow().save(str(directory / "android.png"))
            app.quit()

        QTimer.singleShot(1000, capture)
    else:
        controller.worker.start()
    result = app.exec()
    if controller.worker.isRunning():
        controller.shutdown()
        if not controller.worker.wait(45000):
            controller.worker.backend.adb.cancel.set()
            controller.worker.wait(5000)
    return result
