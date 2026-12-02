import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 960
    height: 640
    visible: true
    title: "Furrbyte Software Center (furpkg)"

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Label {
                text: "Furrbyte Package Manager"
                font.pixelSize: 20
                font.bold: true
                Layout.fillWidth: true
            }
            TextField {
                id: filterField
                placeholderText: "Filter installed packages..."
                Layout.preferredWidth: 260
            }
            Button {
                text: "Sync Dev Repo"
                enabled: !furpkgBridge.busy
                onClicked: furpkgBridge.syncRepository("dev")
            }
            Button {
                text: "Refresh"
                enabled: !furpkgBridge.busy
                onClicked: furpkgBridge.refreshInstalled()
            }
        }

        ListView {
            id: pkgList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: furpkgBridge.installedPackages
            delegate: Frame {
                required property var modelData
                width: pkgList.width
                visible: filterField.text.length === 0 || (modelData.name || "").indexOf(filterField.text) !== -1
                height: visible ? implicitHeight : 0

                RowLayout {
                    anchors.fill: parent
                    spacing: 12
                    ColumnLayout {
                        Layout.fillWidth: true
                        Label {
                            text: (modelData.name || "") + "  (" + (modelData.version || "") + "-" + (modelData.release || 1) + ")"
                            font.bold: true
                        }
                        Label {
                            text: modelData.description || ""
                            opacity: 0.75
                        }
                    }
                    Button {
                        text: "Verify"
                        enabled: !furpkgBridge.busy
                        onClicked: furpkgBridge.verifyPackage(modelData.name)
                    }
                    Button {
                        text: "Remove"
                        enabled: !furpkgBridge.busy
                        onClicked: furpkgBridge.removePackage(modelData.name)
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true
            text: furpkgBridge.lastStatus
            wrapMode: Text.Wrap
        }
    }
}
