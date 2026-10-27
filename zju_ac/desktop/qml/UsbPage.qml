import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: page
    required property var controller
    property var theme: ApplicationWindow.window.theme
    readonly property bool androidMode: page.controller.state.platform === 1
    // Automatic discovery must not disable editors and dismiss open menus.
    readonly property bool controlsBusy: page.controller.state.busy && page.controller.state.backgroundScanning !== true
    spacing: 18

    Panel {
        Layout.fillWidth: true
        implicitHeight: platformContent.implicitHeight + 36
        visible: page.controller.state.platform !== undefined
        ColumnLayout {
            id: platformContent
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 18; spacing: 10
            Text { text: "手机类型"; color: page.theme.text; font.pixelSize: 14; font.weight: Font.DemiBold }
            ZCombo {
                objectName: "usbPlatform"
                Layout.fillWidth: true
                model: ["iPhone", "Android · 小米 / Redmi 等"]
                currentIndex: page.controller.state.platform || 0
                enabled: !page.controlsBusy && !page.controller.state.active && !page.controller.state.closing
                onActivated: page.controller.selectPlatform(currentIndex)
            }
            Text { Layout.fillWidth: true; text: "选择手机类型后检测设备；安装对应 USB 驱动与支持工具后即可使用。切换类型前请先恢复定位。"; color: page.theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
            Text {
                objectName: "androidSupportNotice"
                Layout.fillWidth: true
                visible: page.androidMode
                text: "安卓系统尚未完全支持（实验性）。部分小米 / HyperOS 和地图应用可能忽略模拟位置或回到真实位置，系统回读通过也不代表目标应用已采用。"
                color: page.theme.danger
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
        }
    }

    Panel {
        Layout.fillWidth: true
        implicitHeight: deviceContent.implicitHeight + 44
        ColumnLayout {
            id: deviceContent
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 22; spacing: 14
            Text { text: page.androidMode ? "连接你的 Android 手机" : "连接你的 iPhone"; font.pixelSize: 21; font.weight: Font.DemiBold; color: page.theme.text }
            Text { Layout.fillWidth: true; text: page.androidMode ? "开启 USB 调试并允许此电脑。小米部分系统还需开启 USB 调试（安全设置）和系统位置信息。" : "自动检测 USB 连接 · iOS 17+ 使用独立开发者通道，首次准备镜像可能需要联网"; wrapMode: Text.Wrap; color: page.theme.muted; font.pixelSize: 12 }
            RowLayout {
                Layout.fillWidth: true; spacing: 10
                ZCombo { id: device; objectName: "iosDevice"; Layout.fillWidth: true; model: page.controller.devices; textRole: "name"; currentIndex: page.controller.state.selectedIndex; onActivated: page.controller.selectDevice(currentIndex); enabled: !page.controlsBusy; displayText: currentIndex >= 0 ? currentText : "等待设备 / 请选择设备" }
                ZButton { text: page.controller.state.available === false ? "检查支持工具" : "检测设备"; enabled: !page.controller.state.busy && !page.controller.state.driverInstalling; onClicked: page.controller.scan() }
            }
            Text { Layout.fillWidth: true; textFormat: Text.PlainText; text: page.controller.state.status + " · " + page.controller.state.message; wrapMode: Text.Wrap; color: page.theme.accent; font.pixelSize: 12 }
            Text {
                objectName: "androidReadback"
                Layout.fillWidth: true
                visible: page.androidMode && page.controller.state.active === true
                text: page.controller.state.health && page.controller.state.health.verified === true
                    ? "系统定位源回读通过：" + (page.controller.state.health.providers || []).join(" / ") + " · 持续复核中"
                    : "系统定位源尚未核验通过，请查看状态提示；不要据此判断地图已生效。"
                wrapMode: Text.Wrap
                color: page.theme.muted
                font.pixelSize: 11
            }
        }
    }

    Panel {
        Layout.fillWidth: true
        implicitHeight: locationContent.implicitHeight + 44
        ColumnLayout {
            id: locationContent
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 22; spacing: 14
            RowLayout {
                Layout.fillWidth: true
                Text { text: "选择位置"; color: page.theme.text; font.pixelSize: 15; font.weight: Font.DemiBold }
                Item { Layout.fillWidth: true }
                ZButton { text: "重读地点"; secondary: true; enabled: !page.controlsBusy; onClicked: page.controller.reloadLocations() }
            }
            ZCombo {
                id: preset; objectName: "iosPreset"
                Layout.fillWidth: true; model: page.controller.locations; textRole: "name"; currentIndex: -1
                displayText: currentIndex < 0 ? "从 location.md 选择预设地点" : currentText
                enabled: !page.controlsBusy
                onActivated: {
                    longitude.text = page.controller.locations[currentIndex].longitude
                    latitude.text = page.controller.locations[currentIndex].latitude
                    coordinateSystem.currentIndex = 1
                }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 14
                ColumnLayout {
                    Layout.fillWidth: true
                    Text { text: "经度"; color: page.theme.muted; font.pixelSize: 11 }
                    ZField { id: longitude; objectName: "iosLongitude"; Layout.fillWidth: true; placeholderText: "-180 ～ 180"; enabled: !page.controlsBusy; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Text { text: "纬度"; color: page.theme.muted; font.pixelSize: 11 }
                    ZField { id: latitude; objectName: "iosLatitude"; Layout.fillWidth: true; placeholderText: "-90 ～ 90"; enabled: !page.controlsBusy; inputMethodHints: Qt.ImhFormattedNumbersOnly }
                }
            }
            ZCombo { id: coordinateSystem; objectName: "iosCoordinateSystem"; Layout.fillWidth: true; model: ["WGS84 · GPS 原始坐标", "GCJ-02 · 高德 / 腾讯地图"]; currentIndex: 1; enabled: !page.controlsBusy }
            Text { Layout.fillWidth: true; text: "预设地点默认按高德坐标转换为 WGS84 后发送。也可手动输入经纬度并选择对应坐标系。"; wrapMode: Text.Wrap; color: page.theme.muted; font.pixelSize: 11 }
            RowLayout {
                Layout.fillWidth: true; spacing: 10
                ZButton { text: "应用到设备"; objectName: "iosApply"; enabled: page.controller.state.available !== false && !page.controller.state.busy && !page.controller.state.closing && !page.controller.state.driverInstalling && device.currentIndex >= 0 && longitude.text.trim().length > 0 && latitude.text.trim().length > 0
                    onClicked: page.controller.applyLocation(device.currentIndex, longitude.text, latitude.text, coordinateSystem.currentIndex === 0 ? "wgs84" : "gcj02") }
                ZButton { text: "恢复真实定位"; secondary: true; enabled: page.controller.state.active && !page.controller.state.busy; onClicked: page.controller.resetLocation() }
            }
            Text { Layout.fillWidth: true; text: "关闭窗口后保持后台运行。退出程序时会尝试恢复真实定位，请保留 USB 连接。"; wrapMode: Text.Wrap; color: page.theme.muted; font.pixelSize: 11 }
        }
    }

    Panel {
        Layout.fillWidth: true
        implicitHeight: driverContent.implicitHeight + 44
        ColumnLayout {
            id: driverContent
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 22; spacing: 14
            Text { text: page.androidMode ? "Android USB 支持" : "Apple USB 组件"; color: page.theme.text; font.pixelSize: 15; font.weight: Font.DemiBold }
            Text { Layout.fillWidth: true; text: page.androidMode ? (page.controller.state.available === false ? "Android 支持工具尚未安装。请重新运行 ZJU-AC 安装包，勾选 Android USB 支持工具；安装手机厂商的 ADB 驱动后连接设备。" : "支持工具已安装。若检测不到手机，请安装手机厂商提供的 ADB USB 驱动，并在手机上允许 USB 调试。系统模拟位置不保证被所有应用采用。") : "首次使用可安装驱动与通信组件。将从 Apple 和 Microsoft 下载，并请求 Windows 管理员授权；已有组件会保留。"; wrapMode: Text.Wrap; color: page.theme.muted; font.pixelSize: 12 }
            Flow {
                Layout.fillWidth: true
                spacing: 10
                ZButton { text: page.androidMode ? "重新检查支持工具" : page.controller.state.driverInstalling ? "正在准备驱动…" : "安装 Apple USB 驱动"; secondary: true; enabled: !page.controller.state.busy && !page.controller.state.driverInstalling; onClicked: page.controller.installDrivers() }
                ZButton { visible: page.androidMode; text: "设备管理器"; secondary: true; onClicked: page.controller.openDeviceManager() }
                ZButton { visible: page.androidMode && page.controller.state.available !== false; text: "导出诊断"; secondary: true; enabled: !page.controller.state.busy; onClicked: page.controller.exportDiagnostics() }
            }
        }
    }
}
