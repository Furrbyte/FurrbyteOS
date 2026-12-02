import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 860
    height: 620
    visible: true
    title: "Furrbyte Linux Installer (UEFI + LUKS2 + Btrfs)"

    Shortcut {
        sequence: "Ctrl+I"
        enabled: !installerBridge.busy && !confirmFormat.visible
        onActivated: confirmFormat.open()
    }

    Dialog {
        id: confirmFormat
        anchors.centerIn: parent
        title: "Erase target disk?"
        modal: true
        standardButtons: Dialog.Yes | Dialog.Cancel
        onOpened: confirmLabel.forceActiveFocus()
        contentItem: Label {
            id: confirmLabel
            focus: true
            text: "All data on " + devField.text + " (serial " + serialField.text + ") will be erased.\nPress Enter or click Yes to continue."
            Keys.onReturnPressed: confirmFormat.accept()
            Keys.onEnterPressed: confirmFormat.accept()
        }
        onAccepted: installerBridge.runInstall(devField.text, serialField.text, sizeField.text,
                                               hostField.text, userField.text, passField.text,
                                               pkgsField.text, pubField.text, false)
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10

        Label {
            text: "Install Furrbyte Linux"
            font.pixelSize: 22
            font.bold: true
        }

        GridLayout {
            columns: 2
            Layout.fillWidth: true
            columnSpacing: 12
            rowSpacing: 8

            Label { text: "Target Block Device:" }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TextField {
                    id: devField
                    Layout.fillWidth: true
                    placeholderText: "/dev/vdb"
                    text: installerBridge.prefillDevice
                }
                Button {
                    text: "Probe Device"
                    enabled: !installerBridge.busy && devField.text.length > 0
                    onClicked: {
                        var raw = installerBridge.probeDevice(devField.text)
                        if (raw.length > 0) {
                            try {
                                var info = JSON.parse(raw)
                                if (info.serial) serialField.text = info.serial
                                if (info.size_bytes) sizeField.text = String(info.size_bytes)
                            } catch (e) {}
                        }
                    }
                }
            }

            Label { text: "Expected Disk Serial:" }
            TextField {
                id: serialField
                Layout.fillWidth: true
                placeholderText: "FURRBYTE-VM-TARGET-01"
                text: installerBridge.prefillSerial
            }

            Label { text: "Expected Disk Size (bytes):" }
            TextField {
                id: sizeField
                Layout.fillWidth: true
                placeholderText: "21474836480"
                text: installerBridge.prefillSizeBytes
            }

            Label { text: "Hostname:" }
            TextField { id: hostField; Layout.fillWidth: true; text: "furrbyte-installed" }

            Label { text: "Primary User:" }
            TextField { id: userField; Layout.fillWidth: true; text: "furuser" }

            Label { text: "LUKS2 Passphrase:" }
            TextField {
                id: passField
                Layout.fillWidth: true
                echoMode: TextInput.Password
                text: installerBridge.prefillPassphrase
            }

            Label { text: "Signed .fur Packages Dir:" }
            TextField { id: pkgsField; Layout.fillWidth: true; text: "/run/furrbyte-live/packages" }

            Label { text: "Package Verification Key:" }
            TextField { id: pubField; Layout.fillWidth: true; text: "/etc/furpkg/dev-pkg.pub" }
        }

        RowLayout {
            spacing: 10
            Button {
                text: "Verify & Plan (No Writes)"
                enabled: !installerBridge.busy
                onClicked: installerBridge.generatePlan(devField.text, serialField.text, sizeField.text,
                                                        hostField.text, userField.text, passField.text,
                                                        pkgsField.text, pubField.text)
            }
            Button {
                text: "Dry Run"
                enabled: !installerBridge.busy
                onClicked: installerBridge.runInstall(devField.text, serialField.text, sizeField.text,
                                                      hostField.text, userField.text, passField.text,
                                                      pkgsField.text, pubField.text, true)
            }
            Button {
                id: installBtn
                text: "Format & Install (LUKS2 + Btrfs)"
                enabled: !installerBridge.busy
                onClicked: confirmFormat.open()
            }
        }

        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            TextArea {
                readOnly: true
                text: installerBridge.planJson
                font.family: "monospace"
            }
        }

        Label {
            Layout.fillWidth: true
            text: installerBridge.statusText
            wrapMode: Text.Wrap
        }
    }
}
