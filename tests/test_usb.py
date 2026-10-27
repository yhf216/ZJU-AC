import os
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
pytest.importorskip("PySide6")

from PySide6.QtCore import QMetaObject, QObject, QPointF, Qt, QUrl, Signal
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from zju_ac.android.controller import Worker
from zju_ac.config import CONFIG_PATH
from zju_ac.desktop.bridge import DesktopBridge
from zju_ac.desktop.ios import IosController
from zju_ac.desktop.storage import ConfigStore
from zju_ac.desktop.usb import UsbController
from zju_ac.ios.device import Device


class FakeAndroid(QObject):
    changed = Signal()
    locationsChanged = Signal()
    exited = Signal(bool)

    def __init__(self):
        super().__init__()
        self.worker = Mock()
        self.worker.isRunning.return_value = False
        self.state = {
            "devices": [{"serial": "PHONE", "name": "Redmi", "state": "device"}],
            "selectedIndex": 0,
            "busy": False,
            "active": False,
        }
        self.locations = []
        self.selectDevice = Mock()
        self.apply = Mock()
        self.restore = Mock()
        self.scan = Mock()

    def shutdown(self):
        self.restore()
        self.exited.emit(True)


@pytest.fixture
def usb(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("zju_ac.desktop.ios.record", lambda *a, **kw: None)
    backend = Mock()
    preset = tmp_path / "preset.md"
    preset.write_text("测试：120,30", "utf-8")
    ios = IosController(tmp_path, backend=backend, template=preset)
    android = FakeAndroid()
    factory = Mock(return_value=android)
    controller = UsbController(tmp_path, ios, android_factory=factory)
    monkeypatch.setattr(controller, "available", lambda: True)
    yield app, controller, ios, backend, android, factory
    android.worker.isRunning.return_value = False
    controller.finalize()
    app.processEvents()


def test_default_is_iphone_without_loading_or_starting_android(usb):
    _, controller, _, backend, android, factory = usb
    assert controller.state["platform"] == 0
    factory.assert_not_called()
    android.worker.start.assert_not_called()
    backend.discover.assert_not_called()


def test_missing_tools_gate_android_without_starting_worker(usb, monkeypatch):
    _, controller, _, _, android, factory = usb
    monkeypatch.setattr(controller, "available", lambda: False)
    controller.selectPlatform(1)
    assert controller.state["platform"] == 1
    assert not controller.state["available"]
    assert "覆盖安装" in controller.state["message"]
    controller.scan()
    factory.assert_not_called()
    android.worker.start.assert_not_called()


def test_android_routes_actions_to_one_embedded_backend_and_shuts_down(usb):
    _, controller, _, backend, android, factory = usb
    controller.selectPlatform(1)
    factory.assert_called_once()
    android.worker.start.assert_called_once()
    controller.applyLocation(0, "120", "30", "wgs84")
    android.apply.assert_called_once_with("120", "30", "wgs84")
    backend.prepare.assert_not_called()
    android.state["active"] = True
    controller.selectPlatform(0)
    assert controller.state["platform"] == 1
    assert "恢复" in controller.state["message"]
    android.worker.isRunning.return_value = True
    finished = Mock()
    controller.shutdownFinished.connect(finished)
    controller.requestShutdown()
    android.restore.assert_called_once()
    finished.assert_called_once()


def test_unified_qml_defaults_to_iphone_and_switches_to_missing_android(usb, tmp_path, monkeypatch):
    app, controller, ios, _, _, _ = usb
    monkeypatch.setattr(controller, "available", lambda: False)
    monkeypatch.setattr("zju_ac.desktop.bridge.setup", lambda *a: None)
    bridge = DesktopBridge(ConfigStore(tmp_path / "main", CONFIG_PATH))
    engine = QQmlApplicationEngine()
    context = engine.rootContext()
    context.setContextProperty("backend", bridge)
    context.setContextProperty("iosBackend", ios)
    context.setContextProperty("usbBackend", controller)
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(x) for x in items))
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parents[1] / "zju_ac/desktop/qml/Main.qml")))
    assert engine.rootObjects(), warnings
    window = engine.rootObjects()[0]
    window.setProperty("page", 3)
    window.setWidth(620)
    window.setHeight(480)
    window.show()
    app.processEvents()
    assert window.findChild(QObject, "usbPlatform").property("currentIndex") == 0
    notice = window.findChild(QObject, "androidSupportNotice")
    assert not notice.property("visible")
    controller.selectPlatform(1)
    app.processEvents()
    assert window.findChild(QObject, "usbPlatform").property("currentIndex") == 1
    assert notice.property("visible")
    assert "尚未完全支持" in notice.property("text")
    assert not window.findChild(QObject, "iosApply").property("enabled")
    assert not warnings
    window.hide()
    bridge.shutdown()
    engine.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("failure", [False, True])
def test_android_exit_restores_before_stopping_its_adb(failure):
    app = QApplication.instance() or QApplication([])
    backend = Mock(session=None, recovery=False, blocked=False)
    if failure:
        backend.restore.side_effect = RuntimeError("offline")
    calls = Mock()
    calls.attach_mock(backend.restore, "restore")
    calls.attach_mock(backend.adb.stop, "stop")
    worker = Worker(backend, {}, Mock())
    outcomes = []
    worker.done.connect(outcomes.append)
    worker.commands.put(("close", ()))
    worker.run()
    assert [call[0] for call in calls.mock_calls] == ["restore", "stop"]
    assert outcomes == [not failure]
    app.processEvents()


@pytest.mark.parametrize("name", ["usbPlatform", "iosDevice", "iosPreset", "iosCoordinateSystem"])
@pytest.mark.parametrize("selection", ["mouse", "keyboard"])
def test_usb_dropdown_stays_open_across_background_device_scans(
    usb, tmp_path, monkeypatch, name, selection
):
    app, controller, ios, _, _, _ = usb
    ios._devices = [Device("00008110-0000000000000001", "Test phone", "16.7")]
    ios._selected_index = 0
    controller._update()
    monkeypatch.setattr("zju_ac.desktop.bridge.setup", lambda *a: None)
    bridge = DesktopBridge(ConfigStore(tmp_path / "main", CONFIG_PATH))
    engine = QQmlApplicationEngine()
    context = engine.rootContext()
    context.setContextProperty("backend", bridge)
    context.setContextProperty("iosBackend", ios)
    context.setContextProperty("usbBackend", controller)
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(x) for x in items))
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parents[1] / "zju_ac/desktop/qml/Main.qml")))
    window = engine.rootObjects()[0]
    window.setProperty("page", 3)
    window.setHeight(1400)
    window.show()
    QTest.qWait(20)
    combo = window.findChild(QQuickItem, name)
    popup = None
    try:
        combo.forceActiveFocus()
        QTest.keyClick(window, Qt.Key_Space)
        QTest.qWait(20)
        popup = combo.findChild(QObject, "comboPopup")
        assert popup is not None
        closed = QSignalSpy(popup.closed)
        activated = QSignalSpy(combo.activated)
        assert popup.property("visible")
        for _ in range(3):
            ios._job = Mock(
                automatic=True,
                operation="scan",
                error="",
                cancelled=False,
                modified=None,
                value=list(ios._devices),
            )
            ios.changed.emit()
            QTest.qWait(10)
            assert combo.property("enabled")
            assert popup.property("visible")
            ios._finished()
            QTest.qWait(10)
            assert popup.property("visible")
        assert closed.count() == 0
        if selection == "mouse":
            view = popup.property("contentItem")
            option = next(
                item
                for item in view.property("contentItem").childItems()
                if item.property("text") is not None
            )
            position = option.mapToScene(QPointF(option.width() / 2, option.height() / 2))
            QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, position.toPoint())
        else:
            QTest.keyClick(window, Qt.Key_Down)
            QTest.keyClick(window, Qt.Key_Return)
        QTest.qWait(20)
        assert not popup.property("visible")
        assert closed.count() == 1
        assert activated.count() == 1
        assert not warnings
    finally:
        ios._job = None
        if popup is not None:
            QMetaObject.invokeMethod(popup, "close")
        window.hide()
        bridge.shutdown()
        engine.deleteLater()
        app.processEvents()


def test_device_selection_during_discovery_is_kept_without_allowing_concurrent_writes(usb):
    _, controller, ios, backend, _, _ = usb
    ios._devices = [Device("00008110-0000000000000001", "Test phone", "16.7")]
    ios._selected_index = -1
    ios._job = Mock(
        automatic=True,
        operation="scan",
        error="",
        cancelled=False,
        modified=None,
        value=list(ios._devices),
    )
    try:
        controller.selectDevice(0)
        assert ios.state["selectedIndex"] == 0
        controller.applyLocation(0, "120", "30", "wgs84")
        backend.prepare.assert_not_called()
        ios._finished()
        assert ios.state["selectedIndex"] == 0
        ios._job = Mock(automatic=False)
        controller.selectDevice(-1)
        assert ios.state["selectedIndex"] == 0
        controller.selectPlatform(1)
        assert controller.state["platform"] == 0
    finally:
        ios._job = None
