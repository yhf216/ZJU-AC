import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: window
    width: 700; height: 740
    minimumWidth: 500; minimumHeight: 420
    visible: true
    title: "Android USB 定位"
    color: "#0e171f"
    readonly property color ink: "#edf3f6"
    readonly property color muted: "#8fa3b3"
    readonly property color accent: "#86dbac"
    readonly property bool busy: android.state.busy || android.state.closing
    onClosing: function(event) {
        event.accepted = false
        android.shutdown()
    }

    component Copy: Label {
        color: window.ink
        textFormat: Text.PlainText
        font.pixelSize: 13
        wrapMode: Text.WordWrap
    }
    component Card: Rectangle {
        color: "#172530"
        radius: 20
        border.color: "#283c49"
    }
    component Action: Button {
        id: button
        property bool secondary: false
        implicitHeight: 44
        implicitWidth: Math.max(108, contentItem.implicitWidth + 32)
        hoverEnabled: true
        opacity: enabled ? 1 : 0.4
        contentItem: Text {
            text: button.text; textFormat: Text.PlainText
            font.pixelSize: 13; font.weight: Font.DemiBold
            color: button.secondary ? window.ink : "#10281c"
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 12
            color: button.secondary ? (button.hovered ? "#314754" : "#223541") : (button.hovered ? "#a1e9bf" : window.accent)
            border.width: button.activeFocus ? 2 : 0
            border.color: window.ink
        }
    }
    component Entry: TextField {
        id: entry
        color: window.ink
        placeholderTextColor: window.muted
        font.pixelSize: 14
        implicitHeight: 46
        padding: 13
        selectByMouse: true
        background: Rectangle {
            radius: 11; color: "#101e28"
            border.color: entry.activeFocus ? window.accent : "#304550"
        }
    }
    component Choice: ComboBox {
        id: choice
        implicitHeight: 46
        leftPadding: 13; rightPadding: 28
        contentItem: Text {
            text: choice.displayText; textFormat: Text.PlainText
            color: window.ink; font.pixelSize: 13
            elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter
        }
        indicator: Canvas {
            width: 12; height: 8
            anchors.right: parent.right; anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            onPaint: {
                let ctx = getContext("2d")
                ctx.strokeStyle = "#8fa3b3"; ctx.lineWidth = 1.5
                ctx.beginPath(); ctx.moveTo(2, 2); ctx.lineTo(6, 6); ctx.lineTo(10, 2); ctx.stroke()
            }
        }
        background: Rectangle { radius: 11; color: "#101e28"; border.color: choice.activeFocus ? window.accent : "#304550" }
        delegate: ItemDelegate {
            required property var modelData
            width: choice.width
            contentItem: Text {
                text: choice.textRole ? modelData[choice.textRole] : modelData
                textFormat: Text.PlainText; color: window.ink; font.pixelSize: 13
                elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle { color: parent.hovered ? "#284737" : "#172530"; radius: 8 }
        }
        popup: Popup {
            y: choice.height + 5; width: choice.width; padding: 6
            implicitHeight: Math.min(280, contentItem.implicitHeight + 12)
            background: Rectangle { radius: 12; color: "#172530"; border.color: "#304550" }
            contentItem: ListView {
                clip: true; implicitHeight: contentHeight
                model: choice.popup.visible ? choice.delegateModel : null
                ScrollIndicator.vertical: ScrollIndicator {}
            }
        }
    }

    ScrollView {
        id: scroll
        objectName: "androidScroll"
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 18
            Item { Layout.preferredHeight: 10 }
            RowLayout {
                Layout.fillWidth: true; Layout.leftMargin: 26; Layout.rightMargin: 26
                ColumnLayout {
                    spacing: 7
                    Copy { text: "ANDROID / USB"; color: window.accent; font.pixelSize: 11; font.letterSpacing: 2 }
                    Copy { text: "让位置，由你选择"; font.pixelSize: 27; font.weight: Font.DemiBold }
                    Copy { text: "独立组件 · 手动应用 · 本地连接"; color: window.muted; font.pixelSize: 12 }
                }
                Item { Layout.fillWidth: true }
                Rectangle {
                    implicitWidth: 80; implicitHeight: 32; radius: 16; color: "#234234"
                    Copy { anchors.centerIn: parent; text: "●  Android"; color: window.accent; font.pixelSize: 11 }
                }
            }
            Card {
                Layout.fillWidth: true; Layout.leftMargin: 26; Layout.rightMargin: 26
                implicitHeight: connection.implicitHeight + 42
                ColumnLayout {
                    id: connection
                    anchors.fill: parent; anchors.margins: 21; spacing: 13
                    Copy { text: "01   连接手机"; font.pixelSize: 16; font.weight: Font.DemiBold }
                    Copy { Layout.fillWidth: true; text: "解锁手机，开启 USB 调试，在手机上允许此电脑。小米部分系统还需开启 USB 调试（安全设置）。"; color: window.muted; font.pixelSize: 12 }
                    RowLayout {
                        Layout.fillWidth: true
                        Choice {
                            Layout.fillWidth: true
                            model: android.state.devices.map(function(d) { return {name: d.name + " · …" + d.serial.slice(-6) + " · " + (d.state === "device" ? "已连接" : d.state === "unauthorized" ? "等待授权" : "离线")}; })
                            textRole: "name"
                            currentIndex: android.state.selectedIndex
                            displayText: currentIndex < 0 ? "等待设备 / 请选择手机" : currentText
                            enabled: !window.busy
                            onActivated: function(index) { android.selectDevice(index) }
                        }
                        Action { text: "重新检测"; secondary: true; enabled: !window.busy; onClicked: android.scan() }
                    }
                }
            }
            Card {
                Layout.fillWidth: true; Layout.leftMargin: 26; Layout.rightMargin: 26
                implicitHeight: position.implicitHeight + 42
                ColumnLayout {
                    id: position
                    anchors.fill: parent; anchors.margins: 21; spacing: 13
                    RowLayout {
                        Layout.fillWidth: true
                        Copy { text: "02   选择位置"; font.pixelSize: 16; font.weight: Font.DemiBold }
                        Item { Layout.fillWidth: true }
                        Action { text: "重读地点"; secondary: true; enabled: !window.busy; onClicked: android.reloadLocations() }
                    }
                    Choice {
                        Layout.fillWidth: true
                        model: [{name:"从地点清单选择，或手动输入"}].concat(android.locations)
                        textRole: "name"
                        enabled: !window.busy
                        onActivated: function(index) {
                            if (index > 0) {
                                let place = android.locations[index - 1]
                                longitude.text = place.longitude; latitude.text = place.latitude
                                system.currentIndex = 0
                            }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            Copy { text: "经度"; color: window.muted; font.pixelSize: 11 }
                            Entry { id: longitude; objectName: "androidLongitude"; Layout.fillWidth: true; placeholderText: "-180 ～ 180"; enabled: !window.busy; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Copy { text: "纬度"; color: window.muted; font.pixelSize: 11 }
                            Entry { id: latitude; Layout.fillWidth: true; placeholderText: "-90 ～ 90"; enabled: !window.busy; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                        }
                    }
                    Choice { id: system; Layout.fillWidth: true; model: ["GCJ-02 · 高德 / 腾讯地图", "WGS84 · 原始 GPS 坐标"]; enabled: !window.busy }
                    Copy { Layout.fillWidth: true; text: "地点清单默认按高德坐标转换后发送。Android 会标记模拟位置，接收应用可能不接受该位置。"; color: window.muted; font.pixelSize: 12 }
                    RowLayout {
                        Layout.fillWidth: true
                        Action {
                            objectName: "androidApply"
                            text: android.state.active ? "更新位置" : "应用到手机"
                            enabled: !window.busy && !android.state.recovery && !android.state.blocked && android.state.selectedIndex >= 0 && longitude.text.trim() !== "" && latitude.text.trim() !== ""
                            onClicked: android.apply(longitude.text, latitude.text, system.currentIndex === 0 ? "gcj02" : "wgs84")
                        }
                        Action { text: "恢复定位"; secondary: true; enabled: !window.busy && android.state.active; onClicked: android.restore() }
                        Item { Layout.fillWidth: true }
                        BusyIndicator { running: window.busy; visible: running; implicitWidth: 32; implicitHeight: 32 }
                    }
                }
            }
            Card {
                Layout.fillWidth: true; Layout.leftMargin: 26; Layout.rightMargin: 26
                implicitHeight: status.implicitHeight + 38
                ColumnLayout {
                    id: status
                    anchors.fill: parent; anchors.margins: 19; spacing: 10
                    Copy { Layout.fillWidth: true; text: android.state.message; color: android.state.recovery ? "#f3b08e" : window.accent }
                    Copy { Layout.fillWidth: true; text: "退出时会尝试恢复；直接拔线或进程异常退出后可能保留测试位置。重新连接原手机，可继续恢复。"; font.pixelSize: 11; color: window.muted }
                }
            }
            RowLayout {
                Layout.fillWidth: true; Layout.leftMargin: 26; Layout.rightMargin: 26
                Copy { text: "独立运行  /  v" + android.state.version; color: window.muted; font.pixelSize: 11 }
                Item { Layout.fillWidth: true }
                Action { text: "导出诊断"; secondary: true; enabled: !window.busy; onClicked: android.exportDiagnostics() }
            }
            Item { Layout.preferredHeight: 12 }
        }
    }
}
