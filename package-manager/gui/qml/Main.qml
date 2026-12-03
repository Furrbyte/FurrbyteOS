import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root
    width: 960
    height: 640
    visible: true
    title: "Furrbyte Software Center"

    pageStack.initialPage: Kirigami.Page {
        title: "Installed packages"

        ColumnLayout {
            anchors.fill: parent
            spacing: Kirigami.Units.largeSpacing

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TextField {
                    id: filterField
                    placeholderText: "Filter installed packages..."
                    Layout.fillWidth: true
                }
                Button {
                    text: "Check Updates"
                    enabled: !furpkgBridge.busy
                    onClicked: furpkgBridge.checkUpdates("dev")
                }
                Button {
                    text: "Update System"
                    enabled: !furpkgBridge.busy
                    onClicked: furpkgBridge.upgradeSystem("dev")
                }
                Button {
                    text: "Refresh"
                    enabled: !furpkgBridge.busy
                    onClicked: furpkgBridge.refreshInstalled()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TextField {
                    id: installPkgField
                    placeholderText: "Package name from dev repo (e.g. htop, btop)..."
                    Layout.fillWidth: true
                }
                Button {
                    text: "Install from Dev Repo"
                    enabled: !furpkgBridge.busy && installPkgField.text.trim().length > 0
                    onClicked: furpkgBridge.installFromRepo("dev", installPkgField.text.trim())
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
}
