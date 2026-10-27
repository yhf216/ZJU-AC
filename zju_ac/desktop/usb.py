"""One USB page with isolated iPhone and Android backends and coordinated exit."""

import os
import shutil
from pathlib import Path

from PySide6.QtCore import Property, QObject, QProcess, Signal, Slot

from ..android.controller import Controller as AndroidController
from ..android.runtime import resources, settings


class UsbController(QObject):
    changed = Signal()
    devicesChanged = Signal()
    locationsChanged = Signal()
    shutdownFinished = Signal()
    restoreFailed = Signal()

    def __init__(self, directory: Path, ios, parent=None, android_factory=None):
        super().__init__(parent)
        self.directory, self.ios = directory, ios
        self.android = None
        self.factory = android_factory or AndroidController
        self.platform = 0
        self.closing = False
        self.message = ""
        self.pending = set()
        self._last_devices, self._last_locations = [], []
        ios.changed.connect(self._update)
        ios.devicesChanged.connect(self._update)
        ios.locationsChanged.connect(self._update)
        ios.shutdownFinished.connect(lambda: self._finished("ios"))
        ios.restoreFailed.connect(self.restoreFailed)

    def available(self):
        return all(
            (resources() / name).is_file()
            for name in (
                "manifest.json",
                "adb.exe",
                "AdbWinApi.dll",
                "AdbWinUsbApi.dll",
                "libwinpthread-1.dll",
            )
        )

    @Property("QVariantMap", notify=changed)
    def state(self):
        if self.platform == 0:
            state = {**self.ios.state, "available": True}
        else:
            raw = self.android.state if self.android is not None else {}
            available = self.available()
            state = {
                **raw,
                "available": available,
                "busy": raw.get("busy", False),
                "active": raw.get("active", False),
                "driverInstalling": False,
                "closing": raw.get("closing", False),
                "selectedIndex": raw.get("selectedIndex", -1),
                "status": "待恢复"
                if raw.get("recovery")
                else "系统已核验"
                if raw.get("active") and raw.get("health", {}).get("verified")
                else "待核验"
                if raw.get("active")
                else "已就绪"
                if raw.get("devices")
                else "等待连接"
                if available
                else "未安装支持工具",
                "message": raw.get(
                    "message",
                    "请开启 USB 调试并连接 Android 手机。"
                    if available
                    else "请覆盖安装 ZJU-AC 并勾选 Android USB 支持工具，"
                    "然后安装手机厂商的 ADB 驱动。",
                ),
            }
        return {
            **state,
            "platform": self.platform,
            "closing": self.closing or state.get("closing", False),
            "message": self.message or state["message"],
        }

    @Property("QVariantList", notify=devicesChanged)
    def devices(self):
        if self.platform == 0:
            return self.ios.devices
        raw = self.android.state.get("devices", []) if self.android is not None else []
        labels = {"device": "已连接", "unauthorized": "等待授权", "offline": "离线"}
        return [
            {
                "name": f"{item['name']} · …{item['serial'][-6:]} · "
                f"{labels.get(item['state'], '待连接')}"
            }
            for item in raw
        ]

    @Property("QVariantList", notify=locationsChanged)
    def locations(self):
        return (
            self.ios.locations
            if self.platform == 0
            else self.android.locations
            if self.android is not None
            else []
        )

    def _update(self):
        devices, locations = self.devices, self.locations
        if devices != self._last_devices:
            self._last_devices = devices
            self.devicesChanged.emit()
        if locations != self._last_locations:
            self._last_locations = locations
            self.locationsChanged.emit()
        self.changed.emit()

    def _ensure_android(self):
        if self.android is not None:
            return True
        if not self.available():
            return False
        try:
            directory = self.directory / "android"
            config = settings(directory)
            seed = resources() / "location.md"
            if not (directory / "location.md").exists() and seed.is_file():
                shutil.copy2(seed, directory / "location.md")
            self.android = self.factory(directory, config)
            self.android.changed.connect(self._update)
            self.android.locationsChanged.connect(self._update)
            self.android.exited.connect(self._android_finished)
            return True
        except Exception:
            self.message = "Android 配置或数据目录无法读取，请检查 data/android/config.toml。"
            return False

    @Slot(int)
    def selectPlatform(self, index):
        if index not in (0, 1) or index == self.platform or self.closing:
            return
        state = self.state
        if (state["busy"] and not state.get("backgroundScanning")) or state["active"]:
            self.message = "请先恢复当前手机的定位，再切换平台。"
            self.changed.emit()
            return
        self.platform, self.message = index, ""
        if index == 1 and self._ensure_android() and not self.android.worker.isRunning():
            self.android.worker.start()
        self.devicesChanged.emit()
        self.locationsChanged.emit()
        self._update()

    @Slot(int)
    def selectDevice(self, index):
        if self.platform == 0:
            self.ios.selectDevice(index)
        elif self.android is not None:
            self.android.selectDevice(index)

    @Slot()
    def scan(self):
        self.message = ""
        if self.platform == 0:
            self.ios.scan()
        elif self._ensure_android():
            if not self.android.worker.isRunning():
                self.android.worker.start()
            self.android.scan()
        self._update()

    @Slot(int, str, str, str)
    def applyLocation(self, index, longitude, latitude, system):
        self.message = ""
        if self.platform == 0:
            self.ios.applyLocation(index, longitude, latitude, system)
        elif self.android is not None:
            self.android.selectDevice(index)
            self.android.apply(longitude, latitude, system)

    @Slot()
    def resetLocation(self):
        self.message = ""
        if self.platform == 0:
            self.ios.resetLocation()
        elif self.android is not None:
            self.android.restore()

    @Slot()
    def reloadLocations(self):
        if self.platform == 0:
            self.ios.reloadLocations()
        elif self.android is not None:
            self.android.reloadLocations()

    @Slot()
    def installDrivers(self):
        if self.platform == 0:
            self.ios.installDrivers()
        else:
            self.scan()

    @Slot()
    def openDeviceManager(self):
        if os.name == "nt":
            QProcess.startDetached("mmc.exe", ["devmgmt.msc"])

    @Slot()
    def exportDiagnostics(self):
        if self.android is not None:
            self.android.exportDiagnostics()

    @Slot()
    def requestShutdown(self):
        if self.closing:
            return
        self.closing = True
        self.pending = {"ios"}
        if self.android is not None and self.android.worker.isRunning():
            self.pending.add("android")
            self.android.shutdown()
        self.ios.requestShutdown()
        self.changed.emit()

    def _android_finished(self, restored):
        self.android.worker.wait(2000)
        if not restored:
            self.restoreFailed.emit()
        self._finished("android")

    def _finished(self, platform):
        if self.closing:
            self.pending.discard(platform)
            if not self.pending:
                self.shutdownFinished.emit()

    def finalize(self):
        if self.android is not None and self.android.worker.isRunning():
            self.android.shutdown()
            if not self.android.worker.wait(45000):
                self.android.worker.backend.adb.cancel.set()
                self.android.worker.wait(5000)
        self.ios.finalize()
