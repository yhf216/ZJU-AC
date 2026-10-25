import os
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtWidgets import QApplication

from components.android_location.app import Controller, Worker


def test_ui_requires_explicit_apply_and_keeps_workflows_separate(tmp_path):
    app = QApplication.instance() or QApplication([])
    backend = Mock(session=None, recovery=False, blocked=False)
    path = tmp_path / "location.md"
    path.write_text("校区：\n教学楼：120.1,30.2", "utf-8")
    controller = Controller(tmp_path, {}, backend, path)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("android", controller)
    warnings = []
    engine.warnings.connect(lambda items: warnings.extend(str(x) for x in items))
    qml = Path(__file__).parents[1] / "qml/Main.qml"
    engine.load(QUrl.fromLocalFile(str(qml)))
    assert engine.rootObjects()
    window = engine.rootObjects()[0]
    window.setWidth(510)
    window.setHeight(440)
    window.show()
    app.processEvents()

    assert not window.findChild(QObject, "androidApply").property("enabled")
    assert window.findChild(QQuickItem, "androidScroll").property("contentHeight") > 440
    backend.apply.assert_not_called()
    backend.adb.devices.assert_not_called()
    snapshot = {"devices": [{"serial": "USB_A", "name": "Redmi", "state": "device"}], "busy": False}
    controller.receive(snapshot)
    assert controller.state["selectedIndex"] == 0
    controller.receive({"devices": [{"serial": "USB_B", "name": "Other", "state": "device"}]})
    controller.receive({"devices": [{"serial": "USB_B", "name": "Other", "state": "device"}]})
    assert controller.state["selectedIndex"] == -1
    assert not warnings
    window.hide()
    engine.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("failure", [False, True])
def test_shutdown_restores_before_stopping_only_the_component_adb(failure):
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
    backend.apply.assert_not_called()
    backend.adb.devices.assert_not_called()
    app.processEvents()
