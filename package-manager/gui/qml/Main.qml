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

    onClosing: function(close) {
        if (furpkgBridge.privilegedBusy) {
            close.accepted = false
            furpkgBridge.notifyBusyCloseBlocked()
        }
    }

    Dialog {
        id: removeConfirmDialog
        property string pendingPackageName: ""
        title: qsTr("Confirm Package Removal")
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 64, 440)
        closePolicy: Popup.CloseOnEscape

        contentItem: ColumnLayout {
            spacing: Kirigami.Units.smallSpacing
            Label {
                text: qsTr("Are you sure you want to remove the following package?")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Label {
                text: removeConfirmDialog.pendingPackageName
                textFormat: Text.PlainText
                font.bold: true
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            Label {
                text: qsTr("Removing system or essential packages may affect system stability.")
                textFormat: Text.PlainText
                opacity: 0.8
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
        }

        footer: DialogButtonBox {
            Button {
                text: qsTr("Cancel")
                DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
            }
            Button {
                text: qsTr("Remove Package")
                enabled: !furpkgBridge.busy && removeConfirmDialog.pendingPackageName.length > 0
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
        }

        onAccepted: {
            const pkg = pendingPackageName
            pendingPackageName = ""
            if (pkg.length > 0) {
                furpkgBridge.removePackage(pkg)
            }
        }

        onRejected: {
            pendingPackageName = ""
        }
    }

    pageStack.initialPage: Kirigami.Page {
        id: packagePage
        title: qsTr("Packages")
        readonly property string repository: "dev"
        readonly property bool browsing: packageTabs.currentIndex === 1

        ColumnLayout {
            anchors.fill: parent
            spacing: Kirigami.Units.largeSpacing

            TabBar {
                id: packageTabs
                Layout.fillWidth: true
                enabled: !furpkgBridge.busy
                TabButton { text: qsTr("Installed") }
                TabButton { text: qsTr("Repository") }
                onCurrentIndexChanged: {
                    if (currentIndex === 1)
                        furpkgBridge.refreshRepository(packagePage.repository)
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TextField {
                    id: filterField
                    placeholderText: packagePage.browsing ? qsTr("Search the repository") : qsTr("Filter installed packages")
                    Layout.fillWidth: true
                }
                Button {
                    text: "Check Updates"
                    visible: !packagePage.browsing
                    enabled: !furpkgBridge.busy
                    onClicked: furpkgBridge.checkUpdates("dev")
                }
                Button {
                    text: "Update System"
                    visible: !packagePage.browsing
                    enabled: !furpkgBridge.busy
                    onClicked: furpkgBridge.upgradeSystem("dev")
                }
                Button {
                    text: packagePage.browsing ? qsTr("Sync Repository") : qsTr("Refresh")
                    enabled: !furpkgBridge.busy
                    onClicked: {
                        if (packagePage.browsing)
                            furpkgBridge.syncRepository(packagePage.repository)
                        else
                            furpkgBridge.refreshInstalled()
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                visible: !packagePage.browsing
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
                model: packagePage.browsing ? furpkgBridge.repositoryPackages : furpkgBridge.installedPackages
                delegate: Frame {
                    required property var modelData
                    readonly property string searchText: filterField.text.trim().toLowerCase()
                    width: pkgList.width
                    visible: ((modelData.name || "") + " " + (modelData.description || "")).toLowerCase().includes(searchText)
                    height: visible ? implicitHeight : 0

                    RowLayout {
                        anchors.fill: parent
                        spacing: 12
                        ColumnLayout {
                            Layout.fillWidth: true
                            Label {
                                text: packagePage.browsing
                                    ? (modelData.name || "")
                                    : (modelData.name || "") + "  (" + (modelData.version || "") + "-" + (modelData.release || "") + ")"
                                textFormat: Text.PlainText
                                font.bold: true
                            }
                            Label {
                                text: modelData.description || ""
                                textFormat: Text.PlainText
                                opacity: 0.75
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                            }
                        }
                        Button {
                            readonly property bool installed: furpkgBridge.installedPackages.some(
                                entry => entry.name === modelData.name
                            )
                            text: installed ? qsTr("Installed") : qsTr("Install")
                            visible: packagePage.browsing
                            enabled: !furpkgBridge.busy && !installed
                            onClicked: furpkgBridge.installFromRepo(packagePage.repository, modelData.name)
                        }
                        Button {
                            text: "Verify"
                            visible: !packagePage.browsing
                            enabled: !furpkgBridge.busy
                            onClicked: furpkgBridge.verifyPackage(modelData.name)
                        }
                        Button {
                            text: "Remove"
                            visible: !packagePage.browsing
                            enabled: !furpkgBridge.busy
                            onClicked: {
                                removeConfirmDialog.pendingPackageName = modelData.name || ""
                                removeConfirmDialog.open()
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                BusyIndicator {
                    running: furpkgBridge.busy
                    visible: furpkgBridge.busy
                    implicitWidth: 24
                    implicitHeight: 24
                }
                Label {
                    Layout.fillWidth: true
                    text: furpkgBridge.lastStatus
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                }
            }
        }
    }
}
