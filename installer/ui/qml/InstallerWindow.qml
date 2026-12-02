import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 860
    height: 620
    visible: true
    title: "Furrbyte Linux Installer (UEFI + LUKS2 + Btrfs)"

    Dialog {
        id: confirmFormat
        anchors.centerIn: parent
        title: "Erase target disk?"
        modal: true
        standardButtons: Dialog.Yes | Dialog.Cancel
        Label {
            text: "All data on " + devField.text + " (serial " + serialField.text + ") will be erased."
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
            TextField { id: devField; Layout.fillWidth: true; placeholderText: "/dev/vdb" }

            Label { text: "Expected Disk Serial:" }
            TextField { id: serialField; Layout.fillWidth: true; placeholderText: "FURRBYTE-VM-TARGET-01" }

            Label { text: "Expected Disk Size (bytes):" }
            TextField { id: sizeField; Layout.fillWidth: true; placeholderText: "21474836480" }

            Label { text: "Hostname:" }
            TextField { id: hostField; Layout.fillWidth: true; text: "furrbyte" }

            Label { text: "Primary User:" }
            TextField { id: userField; Layout.fillWidth: true; text: "furuser" }

            Label { text: "LUKS2 Passphrase:" }
            TextField { id: passField; Layout.fillWidth: true; echoMode: TextInput.Password }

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
