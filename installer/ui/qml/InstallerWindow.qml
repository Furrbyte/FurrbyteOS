import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    width: 900
    height: 640
    minimumWidth: 820
    minimumHeight: 580
    visible: true
    color: "#1b1e23"
    title: t("Install Furrbyte Linux", "Установка Furrbyte Linux")

    property bool isRu: false
    property int currentStep: 0
    property int modeIndex: installerBridge.prefillDevice.length > 0 ? 2 : 0
    property string selectedDevice: installerBridge.prefillDevice
    property string selectedSerial: installerBridge.prefillSerial
    property string selectedSizeBytes: installerBridge.prefillSizeBytes
    property string selectedDriveLabel: installerBridge.prefillDevice
    property bool showTechDetails: false
    property bool showInstallLog: false

    function t(en, ru) { return isRu ? ru : en; }

    readonly property var installModes: ["alongside", "use-partition", "wipe-disk"]
    readonly property string selectedMode: (modeIndex >= 0 && modeIndex < installModes.length)
                                           ? installModes[modeIndex]
                                           : "wipe-disk"
    readonly property bool isPrefill: installerBridge.prefillDevice.length > 0
    readonly property bool hasAlongsideSpace: installerBridge.diskHasGpt
                                              && installerBridge.espPartitionsModel.length > 0
                                              && installerBridge.diskFreeBytes >= 13421772800
    readonly property bool hasUsePartition: installerBridge.diskHasGpt
                                            && installerBridge.espPartitionsModel.length > 0
                                            && installerBridge.rootPartitionsModel.length > 0
    readonly property bool dualBootPartsValid: selectedMode === "wipe-disk"
                                             || (selectedEspPath().length > 0
                                                 && (selectedMode !== "use-partition" || selectedRootPath().length > 0)
                                                 && (selectedMode !== "alongside" || hasAlongsideSpace))

    readonly property string selectedLocale: isRu ? "ru_RU.UTF-8" : "en_US.UTF-8"
    readonly property string effectiveLuksPass: samePassCheck.checked ? userPassField.text : passField.text
    readonly property bool userPassMatch: userPassField.text.length >= 1 && userPassField.text === userPassConfirmField.text
    readonly property bool luksPassValid: /^[\x20-\x7e]{8,511}$/.test(effectiveLuksPass)
                                          && (samePassCheck.checked || passField.text === passConfirmField.text)
    readonly property bool hostValid: /^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$/.test(hostField.text.trim())
    readonly property bool accountValid: userField.text.trim().length >= 1
                                         && hostValid
                                         && userPassMatch && luksPassValid
    readonly property bool diskValid: selectedDevice.length > 0 && selectedSerial.length > 0
                                      && selectedSizeBytes.length > 0 && dualBootPartsValid
    readonly property bool canInstall: !installerBridge.busy && diskValid && accountValid

    function selectedEspPath() {
        var rows = installerBridge.espPartitionsModel;
        if (rows && rows.length > 0) {
            var idx = espCombo.currentIndex >= 0 && espCombo.currentIndex < rows.length ? espCombo.currentIndex : 0;
            return rows[idx].path || "";
        }
        return "";
    }

    function selectedRootPath() {
        var rows = installerBridge.rootPartitionsModel;
        if (rows && rootPartCombo.currentIndex >= 0 && rootPartCombo.currentIndex < rows.length) {
            return rows[rootPartCombo.currentIndex].path || "";
        }
        return "";
    }

    function segColor(kind) {
        if (kind === "windows") return "#2980b9";
        if (kind === "esp") return "#8e44ad";
        if (kind === "linux") return "#16a085";
        if (kind === "free") return "#27ae60";
        return "#7f8c8d";
    }

    function normalizedBarWeight(idx) {
        var bar = installerBridge.partitionBarModel;
        if (!bar || bar.length === 0) return 1.0;
        var sum = 0.0;
        for (var i = 0; i < bar.length; i++) {
            sum += Math.max(bar[i].fraction || 0.0, 0.05);
        }
        var w = Math.max(bar[idx].fraction || 0.0, 0.05);
        return sum > 0.0 ? (w / sum) : (1.0 / bar.length);
    }

    function applyDiskRow(row) {
        if (!row) return;
        selectedDevice = row.path || "";
        selectedSerial = row.serial || "";
        selectedSizeBytes = row.sizeBytes || "";
        selectedDriveLabel = row.label || row.path || "";
        installerBridge.inspectDisk(selectedDevice);
    }

    function selectInitialDisk() {
        var rows = installerBridge.disksModel;
        if (!rows || rows.length === 0) return;
        if (isPrefill) {
            modeIndex = 2;
            for (var i = 0; i < rows.length; i++) {
                if (rows[i].path === installerBridge.prefillDevice) {
                    diskCombo.currentIndex = i;
                    selectedDriveLabel = rows[i].label || rows[i].path || "";
                    installerBridge.inspectDisk(selectedDevice);
                    return;
                }
            }
            return;
        }
        if (selectedDevice.length === 0) {
            var chosen = 0;
            for (var j = 0; j < rows.length; j++) {
                if (!rows[j].mounted) { chosen = j; break; }
            }
            diskCombo.currentIndex = chosen;
            applyDiskRow(rows[chosen]);
        } else {
            for (var k = 0; k < rows.length; k++) {
                if (rows[k].path === selectedDevice) {
                    diskCombo.currentIndex = k;
                    applyDiskRow(rows[k]);
                    return;
                }
            }
            diskCombo.currentIndex = 0;
            applyDiskRow(rows[0]);
        }
    }

    Component.onCompleted: installerBridge.refreshDisks()

    Connections {
        target: installerBridge
        function onDisksModelChanged() { selectInitialDisk(); }
        function onDiskInspectionChanged() {
            rootPartCombo.currentIndex = -1;
            if (isPrefill) {
                modeIndex = 2;
                return;
            }
            if (hasAlongsideSpace) {
                modeIndex = 0;
            } else if (!hasUsePartition && !installerBridge.diskWindowsDetected) {
                modeIndex = 2;
            } else {
                modeIndex = 0;
            }
        }
    }

    Shortcut {
        sequence: "Ctrl+I"
        enabled: canInstall && !confirmFormat.visible
        onActivated: confirmFormat.open()
    }

    Dialog {
        id: confirmFormat
        anchors.centerIn: parent
        width: 520
        title: selectedMode === "wipe-disk"
               ? t("Erase entire drive?", "Стереть диск целиком?")
               : t("Confirm Dual-Boot Install", "Подтвердить установку рядом с ОС")
        modal: true
        standardButtons: Dialog.Yes | Dialog.Cancel
        onOpened: confirmLabel.forceActiveFocus()
        contentItem: Label {
            id: confirmLabel
            focus: true
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            text: selectedMode === "alongside"
                  ? t("Furrbyte Linux will be installed safely into unallocated free space on " + selectedDriveLabel + ".\n\nWindows and all your personal files stay untouched. At startup you can choose Furrbyte Linux or Windows.",
                      "Furrbyte Linux будет установлен в свободное неразмеченное место на диске " + selectedDriveLabel + ".\n\nWindows и все ваши файлы останутся нетронутыми. При включении ПК можно будет выбрать Furrbyte Linux или Windows.")
                  : (selectedMode === "use-partition"
                     ? t("Only partition " + selectedRootPath() + " will be encrypted and formatted.\nAll other partitions (including Windows) remain untouched.",
                         "Будет зашифрован и отформатирован ТОЛЬКО раздел " + selectedRootPath() + ".\nОстальные разделы (включая Windows) не будут затронуты.")
                     : t("WARNING: EVERYTHING on drive " + selectedDriveLabel + " (including Windows and all files) will be permanently erased!\n\nPress Enter or Yes to begin.",
                         "ВНИМАНИЕ: ВСЕ ДАННЫЕ на диске " + selectedDriveLabel + " (включая Windows и все файлы) будут полностью удалены!\n\nНажмите Enter или Yes для запуска."))
            Keys.onReturnPressed: confirmFormat.accept()
            Keys.onEnterPressed: confirmFormat.accept()
        }
        onAccepted: {
            currentStep = 3;
            installerBridge.runInstall(
                selectedDevice, selectedSerial, selectedSizeBytes,
                selectedMode, selectedEspPath(), selectedRootPath(),
                hostField.text.trim(), userField.text.trim(), userPassField.text,
                tzCombo.currentText, selectedLocale, effectiveLuksPass,
                pkgsField.text, pubField.text, false
            );
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 14

        // Header bar: Title + 4-Step Stepper + EN/RU Toggle
        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            ColumnLayout {
                spacing: 2
                Label {
                    text: t("Install Furrbyte Linux", "Установка Furrbyte Linux")
                    font.pixelSize: 22
                    font.bold: true
                    color: "#eff0f1"
                }
                Label {
                    text: t("Simple guided setup with full disk encryption", "Простой пошаговый мастер с шифрованием диска")
                    font.pixelSize: 12
                    color: "#9aa4ae"
                }
            }

            Item { Layout.fillWidth: true }

            RowLayout {
                spacing: 6
                Repeater {
                    model: [
                        t("1. Disk", "1. Диск"),
                        t("2. Account", "2. Аккаунт"),
                        t("3. Review", "3. Обзор"),
                        t("4. Install", "4. Установка")
                    ]
                    delegate: Rectangle {
                        radius: 12
                        color: index === currentStep ? "#2980b9" : (index < currentStep ? "#1e4b3c" : "#262b32")
                        border.color: index === currentStep ? "#3daee9" : "#3a404a"
                        border.width: 1
                        implicitHeight: 26
                        implicitWidth: stepLbl.implicitWidth + 18
                        Label {
                            id: stepLbl
                            anchors.centerIn: parent
                            text: modelData
                            font.pixelSize: 12
                            font.bold: index === currentStep
                            color: index === currentStep ? "#ffffff" : "#cfd5dc"
                        }
                    }
                }
            }

            Button {
                text: isRu ? "EN" : "RU"
                enabled: !installerBridge.busy
                onClicked: isRu = !isRu
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: "#31363b" }

        // Main Wizard Content
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: currentStep

            // ==================== STEP 0: DISK & MODE ====================
            ColumnLayout {
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Label {
                        text: t("Select drive:", "Выберите диск:")
                        font.bold: true
                        color: "#eff0f1"
                    }
                    ComboBox {
                        id: diskCombo
                        Layout.fillWidth: true
                        model: installerBridge.disksModel
                        textRole: "label"
                        enabled: !installerBridge.busy
                        onActivated: function(idx) {
                            var rows = installerBridge.disksModel;
                            if (idx >= 0 && idx < rows.length) applyDiskRow(rows[idx]);
                        }
                    }
                    Button {
                        text: t("Refresh", "Обновить")
                        enabled: !installerBridge.busy
                        onClicked: installerBridge.refreshDisks()
                    }
                }

                // Visual partition bar
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: barCol.implicitHeight + 16
                    radius: 8
                    color: "#23272e"
                    border.color: "#363c46"

                    ColumnLayout {
                        id: barCol
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                text: installerBridge.diskSummary.length > 0
                                      ? installerBridge.diskSummary
                                      : t("Inspecting drive layout...", "Анализ разметки диска...")
                                textFormat: Text.PlainText
                                color: "#dce2e8"
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                                Layout.fillWidth: true
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            height: 22
                            spacing: 2
                            Repeater {
                                model: installerBridge.partitionBarModel
                                delegate: Rectangle {
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: Math.max(12, Math.round(normalizedBarWeight(index) * 800))
                                    height: 20
                                    radius: 4
                                    color: segColor(modelData.kind)
                                    Label {
                                        anchors.centerIn: parent
                                        width: parent.width - 6
                                        horizontalAlignment: Text.AlignHCenter
                                        elide: Text.ElideRight
                                        text: width >= 54 ? modelData.sizeText : ""
                                        textFormat: Text.PlainText
                                        font.pixelSize: 10
                                        font.bold: true
                                        color: "#ffffff"
                                    }
                                    ToolTip {
                                        id: segTip
                                        visible: segMouse.containsMouse
                                        text: modelData.label
                                        contentItem: Label {
                                            text: segTip.text
                                            textFormat: Text.PlainText
                                            color: "#eff0f1"
                                        }
                                    }
                                    MouseArea { id: segMouse; anchors.fill: parent; hoverEnabled: true }
                                }
                            }
                        }

                        Flow {
                            Layout.fillWidth: true
                            spacing: 14
                            Repeater {
                                model: installerBridge.partitionBarModel
                                delegate: Row {
                                    spacing: 5
                                    Rectangle { width: 10; height: 10; radius: 2; anchors.verticalCenter: parent.verticalCenter; color: segColor(modelData.kind) }
                                    Label { text: modelData.label; textFormat: Text.PlainText; font.pixelSize: 11; color: "#b6bec7" }
                                }
                            }
                        }
                    }
                }

                Label {
                    text: t("How would you like to install Furrbyte Linux?", "Как установить Furrbyte Linux?")
                    font.bold: true
                    color: "#eff0f1"
                }

                // Card 0: Alongside Windows (Green)
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: card0Col.implicitHeight + 18
                    radius: 8
                    color: modeIndex === 0 ? "#1f3229" : "#23272e"
                    border.color: modeIndex === 0 ? "#2ecc71" : "#3a404a"
                    border.width: modeIndex === 0 ? 2 : 1
                    opacity: (hasAlongsideSpace || isPrefill) ? 1.0 : 0.78

                    MouseArea {
                        anchors.fill: parent
                        enabled: !installerBridge.busy
                        onClicked: modeIndex = 0
                    }

                    ColumnLayout {
                        id: card0Col
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 4

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Rectangle {
                                width: 16; height: 16; radius: 8
                                color: "transparent"
                                border.color: modeIndex === 0 ? "#2ecc71" : "#7f8c8d"
                                border.width: 2
                                Rectangle { anchors.centerIn: parent; width: 8; height: 8; radius: 4; color: "#2ecc71"; visible: modeIndex === 0 }
                            }
                            Label {
                                text: t("Install alongside Windows / existing OS (Free space)", "Установить рядом с Windows (в свободное место)")
                                font.bold: true
                                font.pixelSize: 14
                                color: "#eff0f1"
                            }
                            Rectangle {
                                radius: 8; color: "#27ae60"; implicitWidth: b0.implicitWidth + 14; implicitHeight: 20
                                Label { id: b0; anchors.centerIn: parent; text: t("Recommended", "Безопасно"); font.pixelSize: 11; font.bold: true; color: "#ffffff" }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        Label {
                            Layout.fillWidth: true
                            Layout.leftMargin: 24
                            wrapMode: Text.Wrap
                            font.pixelSize: 12
                            color: "#c5cdd5"
                            text: hasAlongsideSpace
                                  ? t("Keeps Windows and all your files intact. Installs into unallocated free space and adds a startup boot menu.",
                                      "Windows и все ваши файлы останутся целыми. Установка пройдёт в неразмеченное место и добавит меню выбора ОС при включении.")
                                  : (installerBridge.diskWindowsDetected
                                     ? t("Needs at least 13 GB of unallocated space. In Windows: right-click Start → Disk Management → right-click C: → Shrink Volume (e.g. 25 GB), then click Refresh.",
                                         "Нужно от 13 GB неразмеченного места. В Windows: ПКМ по Пуск → Управление дисками → ПКМ по C: → Сжать том (например, 25 GB), затем нажмите «Обновить».")
                                     : t("Requires GPT partitioning with an EFI partition and >=13 GB unallocated free space.",
                                         "Требуется диск GPT с EFI-разделом и от 13 GB неразмеченного места."))
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.leftMargin: 24
                            visible: modeIndex === 0 && installerBridge.espPartitionsModel.length > 1
                            spacing: 8
                            Label { text: t("EFI System Partition:", "Раздел EFI:"); font.pixelSize: 12; color: "#cfd5dc" }
                            ComboBox {
                                id: espCombo
                                Layout.fillWidth: true
                                model: installerBridge.espPartitionsModel
                                textRole: "label"
                            }
                        }
                    }
                }

                // Card 1: Existing Partition (Amber)
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: card1Col.implicitHeight + 18
                    radius: 8
                    color: modeIndex === 1 ? "#332c1f" : "#23272e"
                    border.color: modeIndex === 1 ? "#f39c12" : "#3a404a"
                    border.width: modeIndex === 1 ? 2 : 1

                    MouseArea {
                        anchors.fill: parent
                        enabled: !installerBridge.busy
                        onClicked: modeIndex = 1
                    }

                    ColumnLayout {
                        id: card1Col
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Rectangle {
                                width: 16; height: 16; radius: 8
                                color: "transparent"
                                border.color: modeIndex === 1 ? "#f39c12" : "#7f8c8d"
                                border.width: 2
                                Rectangle { anchors.centerIn: parent; width: 8; height: 8; radius: 4; color: "#f39c12"; visible: modeIndex === 1 }
                            }
                            Label {
                                text: t("Install into a specific partition", "Установить в отдельный выбранный раздел")
                                font.bold: true
                                font.pixelSize: 14
                                color: "#eff0f1"
                            }
                            Rectangle {
                                radius: 8; color: "#d68910"; implicitWidth: b1.implicitWidth + 14; implicitHeight: 20
                                Label { id: b1; anchors.centerIn: parent; text: t("Keeps other partitions", "Сохраняет другие разделы"); font.pixelSize: 11; font.bold: true; color: "#ffffff" }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        Label {
                            Layout.fillWidth: true
                            Layout.leftMargin: 24
                            visible: modeIndex === 1 && installerBridge.rootPartitionsModel.length === 0
                            font.pixelSize: 12
                            color: "#f5cba7"
                            text: t("No eligible spare >=12 GB partition found on this drive (Windows EFI/Recovery partitions are protected).",
                                    "На этом диске нет подходящего отдельного раздела (>=12 GB); системные разделы EFI/Recovery защищены.")
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.leftMargin: 24
                            visible: modeIndex === 1 && installerBridge.rootPartitionsModel.length > 0
                            spacing: 8
                            Label { text: t("Target partition:", "Раздел для системы:"); font.pixelSize: 12; color: "#cfd5dc" }
                            ComboBox {
                                id: rootPartCombo
                                currentIndex: -1
                                Layout.fillWidth: true
                                model: installerBridge.rootPartitionsModel
                                textRole: "label"
                            }
                        }
                    }
                }

                // Card 2: Wipe Whole Disk (Red)
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: card2Col.implicitHeight + 18
                    radius: 8
                    color: modeIndex === 2 ? "#362023" : "#23272e"
                    border.color: modeIndex === 2 ? "#e74c3c" : "#3a404a"
                    border.width: modeIndex === 2 ? 2 : 1

                    MouseArea {
                        anchors.fill: parent
                        enabled: !installerBridge.busy
                        onClicked: modeIndex = 2
                    }

                    ColumnLayout {
                        id: card2Col
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 4

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Rectangle {
                                width: 16; height: 16; radius: 8
                                color: "transparent"
                                border.color: modeIndex === 2 ? "#e74c3c" : "#7f8c8d"
                                border.width: 2
                                Rectangle { anchors.centerIn: parent; width: 8; height: 8; radius: 4; color: "#e74c3c"; visible: modeIndex === 2 }
                            }
                            Label {
                                text: t("Erase entire drive and install Furrbyte Linux", "Очистить весь диск и установить Furrbyte Linux")
                                font.bold: true
                                font.pixelSize: 14
                                color: "#eff0f1"
                            }
                            Rectangle {
                                radius: 8; color: "#c0392b"; implicitWidth: b2.implicitWidth + 14; implicitHeight: 20
                                Label { id: b2; anchors.centerIn: parent; text: t("Erases ALL data", "Удалит ВСЁ с диска"); font.pixelSize: 11; font.bold: true; color: "#ffffff" }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        Label {
                            Layout.fillWidth: true
                            Layout.leftMargin: 24
                            wrapMode: Text.Wrap
                            font.pixelSize: 12
                            color: "#d7b9bd"
                            text: t("Best for a clean dedicated drive or VM. Deletes all partitions and operating systems currently on this drive.",
                                    "Подходит для отдельного пустого диска или виртуальной машины. Полностью удаляет все разделы и ОС с выбранного диска.")
                        }
                    }
                }

                Item { Layout.fillHeight: true }
            }

            // ==================== STEP 1: ACCOUNT & ENCRYPTION ====================
            ColumnLayout {
                spacing: 14

                Label {
                    text: t("Set up your user account and disk encryption", "Настройте учётную запись и шифрование")
                    font.pixelSize: 16
                    font.bold: true
                    color: "#eff0f1"
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: accGrid.implicitHeight + 28
                    radius: 8
                    color: "#23272e"
                    border.color: "#363c46"

                    GridLayout {
                        id: accGrid
                        anchors.fill: parent
                        anchors.margins: 14
                        columns: 2
                        columnSpacing: 16
                        rowSpacing: 10

                        Label { text: t("Username:", "Имя пользователя:"); color: "#cfd5dc" }
                        TextField {
                            id: userField
                            Layout.fillWidth: true
                            text: "furuser"
                            placeholderText: "furuser"
                        }

                        Label { text: t("Computer name:", "Имя компьютера:"); color: "#cfd5dc" }
                        TextField {
                            id: hostField
                            Layout.fillWidth: true
                            text: isPrefill ? "furrbyte-installed" : "furrbyte-pc"
                            placeholderText: "furrbyte-pc"
                        }

                        Label { text: t("Your password:", "Ваш пароль:"); color: "#cfd5dc" }
                        TextField {
                            id: userPassField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            text: installerBridge.prefillUserPassword
                            placeholderText: t("Used for login and admin prompts", "Для входа в систему и прав администратора")
                        }

                        Label { text: t("Confirm password:", "Повторите пароль:"); color: "#cfd5dc" }
                        TextField {
                            id: userPassConfirmField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            text: installerBridge.prefillUserPassword
                            placeholderText: t("Re-enter password", "Введите пароль ещё раз")
                        }

                        Label { text: t("Timezone:", "Часовой пояс:"); color: "#cfd5dc" }
                        ComboBox {
                            id: tzCombo
                            Layout.fillWidth: true
                            editable: true
                            model: isPrefill
                                   ? ["UTC", "Europe/Moscow", "Europe/Kyiv", "Europe/Berlin", "Europe/London", "America/New_York", "Asia/Tokyo"]
                                   : ["Europe/Moscow", "Europe/Kyiv", "Europe/Berlin", "Europe/London", "UTC", "America/New_York", "Asia/Almaty", "Asia/Tokyo"]
                        }

                        Rectangle { Layout.columnSpan: 2; Layout.fillWidth: true; height: 1; color: "#363c46" }

                        CheckBox {
                            id: samePassCheck
                            Layout.columnSpan: 2
                            checked: !isPrefill
                            text: t("Use the same password to unlock disk encryption at startup (must be 8+ characters)",
                                    "Использовать этот же пароль для расшифровки диска при включении (минимум 8 символов)")
                        }

                        Label {
                            text: t("Disk encryption passphrase:", "Пароль шифрования диска:")
                            color: "#cfd5dc"
                            visible: !samePassCheck.checked
                        }
                        TextField {
                            id: passField
                            Layout.fillWidth: true
                            visible: !samePassCheck.checked
                            echoMode: TextInput.Password
                            text: installerBridge.prefillPassphrase
                            placeholderText: t("8–511 printable ASCII characters, US keyboard", "8–511 печатных ASCII-символов, раскладка США")
                        }

                        Label {
                            text: t("Confirm passphrase:", "Повторите ключ диска:")
                            color: "#cfd5dc"
                            visible: !samePassCheck.checked
                        }
                        TextField {
                            id: passConfirmField
                            Layout.fillWidth: true
                            visible: !samePassCheck.checked
                            echoMode: TextInput.Password
                            text: installerBridge.prefillPassphrase
                            placeholderText: t("Re-enter disk encryption passphrase", "Повторите пароль шифрования")
                        }
                    }
                }

                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: "#e67e22"
                    visible: !accountValid
                    text: !userPassMatch
                          ? t("Please enter matching account passwords.", "Введите и подтвердите пароль пользователя.")
                          : (!luksPassValid
                             ? (samePassCheck.checked
                                ? t("Use 8–511 printable US keyboard characters, or choose a separate disk password.",
                                    "Введите от 8 до 511 печатных символов в раскладке США или задайте отдельный пароль диска.")
                                : t("Enter matching disk passwords of 8–511 printable US keyboard characters.",
                                    "Введите два одинаковых пароля диска длиной от 8 до 511 печатных символов в раскладке США."))
                             : "")
                }

                Item { Layout.fillHeight: true }
            }

            // ==================== STEP 2: REVIEW & CONFIRM ====================
            ColumnLayout {
                spacing: 12

                Label {
                    text: t("Ready to install Furrbyte Linux", "Всё готово к установке Furrbyte Linux")
                    font.pixelSize: 16
                    font.bold: true
                    color: "#eff0f1"
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: revCol.implicitHeight + 24
                    radius: 8
                    color: "#23272e"
                    border.color: selectedMode === "wipe-disk" ? "#c0392b" : (selectedMode === "alongside" ? "#27ae60" : "#d68910")
                    border.width: 2

                    ColumnLayout {
                        id: revCol
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 8

                        Label {
                            text: t("Drive: ", "Диск: ") + selectedDriveLabel
                            textFormat: Text.PlainText
                            font.bold: true
                            color: "#eff0f1"
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                        Label {
                            text: selectedMode === "alongside"
                                  ? t("Mode: Install alongside existing OS in unallocated free space (Windows stays untouched).",
                                      "Режим: Установка рядом с существующей ОС в свободное место (Windows не будет затронута).")
                                  : (selectedMode === "use-partition"
                                     ? t("Mode: Install into partition " + selectedRootPath() + " (other partitions untouched).",
                                         "Режим: Установка только в раздел " + selectedRootPath() + " (остальные разделы не трогаются).")
                                     : t("Mode: Erase entire drive (ALL existing data and Windows on this drive will be wiped).",
                                         "Режим: Полная очистка всего диска (ВСЕ данные и ОС на этом диске будут удалены)."))
                            textFormat: Text.PlainText
                            color: selectedMode === "wipe-disk" ? "#f1948a" : "#abebc6"
                            font.bold: true
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                        Label {
                            text: t("Account: ", "Учётная запись: ") + userField.text + " @" + hostField.text + " (" + tzCombo.currentText + ", " + selectedLocale + ")"
                            textFormat: Text.PlainText
                            color: "#cfd5dc"
                        }
                        Label {
                            text: t("Security: LUKS2 full root encryption + Btrfs snapshots + AppArmor + nftables firewall",
                                    "Безопасность: шифрование LUKS2 + снимки Btrfs + AppArmor + межсетевой экран nftables")
                            color: "#cfd5dc"
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                    }
                }

                Button {
                    text: showTechDetails ? t("Hide technical details", "Скрыть технические детали") : t("Technical details && Dry-Run", "Технические детали и Dry-Run")
                    flat: true
                    onClicked: showTechDetails = !showTechDetails
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: showTechDetails
                    visible: showTechDetails
                    radius: 6
                    color: "#15171b"
                    border.color: "#363c46"
                    implicitHeight: 170

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Label { text: "Serial: " + selectedSerial + " | Bytes: " + selectedSizeBytes; textFormat: Text.PlainText; font.pixelSize: 11; color: "#9aa4ae"; Layout.fillWidth: true }
                            TextField { id: pkgsField; visible: false; text: "/run/furrbyte-live/packages" }
                            TextField { id: pubField; visible: false; text: "/etc/furpkg/dev-pkg.pub" }
                            Button {
                                text: "Verify && Plan"
                                enabled: canInstall
                                onClicked: installerBridge.generatePlan(
                                    selectedDevice, selectedSerial, selectedSizeBytes,
                                    selectedMode, selectedEspPath(), selectedRootPath(),
                                    hostField.text.trim(), userField.text.trim(), userPassField.text,
                                    tzCombo.currentText, selectedLocale, effectiveLuksPass,
                                    pkgsField.text, pubField.text
                                )
                            }
                            Button {
                                text: "Dry Run"
                                enabled: canInstall
                                onClicked: installerBridge.runInstall(
                                    selectedDevice, selectedSerial, selectedSizeBytes,
                                    selectedMode, selectedEspPath(), selectedRootPath(),
                                    hostField.text.trim(), userField.text.trim(), userPassField.text,
                                    tzCombo.currentText, selectedLocale, effectiveLuksPass,
                                    pkgsField.text, pubField.text, true
                                )
                            }
                        }
                        ScrollView {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            TextArea {
                                readOnly: true
                                textFormat: TextEdit.PlainText
                                text: installerBridge.planJson
                                font.family: "monospace"
                                font.pixelSize: 11
                            }
                        }
                    }
                }

                Item { Layout.fillHeight: !showTechDetails }
            }

            // ==================== STEP 3: PROGRESS & COMPLETE ====================
            ColumnLayout {
                spacing: 16

                Item { Layout.fillHeight: true }

                Label {
                    Layout.alignment: Qt.AlignHCenter
                    font.pixelSize: 22
                    font.bold: true
                    color: installerBridge.installSucceeded ? "#2ecc71" : "#eff0f1"
                    text: installerBridge.installSucceeded
                          ? t("Installation Complete!", "Установка завершена!")
                          : (installerBridge.busy
                             ? t("Installing Furrbyte Linux...", "Устанавливается Furrbyte Linux...")
                             : t("Installation status", "Статус установки"))
                }

                Label {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    font.pixelSize: 13
                    color: "#cfd5dc"
                    text: installerBridge.installSucceeded
                          ? t("Furrbyte Linux is installed. Click Restart Now and remove your USB drive.",
                              "Furrbyte Linux успешно установлен. Нажмите «Перезагрузить сейчас» и извлеките флешку.")
                          : installerBridge.statusText
                }

                ProgressBar {
                    Layout.fillWidth: true
                    Layout.leftMargin: 40
                    Layout.rightMargin: 40
                    from: 0
                    to: 100
                    value: installerBridge.progressPercent
                }

                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    spacing: 12
                    Button {
                        text: t("Restart Now", "Перезагрузить сейчас")
                        visible: installerBridge.installSucceeded
                        enabled: !installerBridge.busy
                        highlighted: true
                        onClicked: installerBridge.rebootSystem()
                    }
                    Button {
                        text: t("Back", "Назад")
                        visible: !installerBridge.busy && !installerBridge.installSucceeded
                        onClicked: currentStep = 2
                    }
                    Button {
                        text: showInstallLog ? t("Hide log", "Скрыть лог") : t("Show technical log", "Показать лог")
                        flat: true
                        onClicked: showInstallLog = !showInstallLog
                    }
                }

                ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 160
                    visible: showInstallLog
                    TextArea {
                        readOnly: true
                        textFormat: TextEdit.PlainText
                        text: installerBridge.planJson
                        font.family: "monospace"
                        font.pixelSize: 11
                    }
                }

                Item { Layout.fillHeight: true }
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: "#31363b" }

        // Bottom Navigation Bar
        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Label {
                Layout.fillWidth: true
                text: currentStep === 0 && !diskValid
                      ? t("Choose a valid target/mode above to continue.", "Выберите подходящий диск или режим установки выше.")
                      : installerBridge.statusText
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font.pixelSize: 12
                color: "#9aa4ae"
            }

            Button {
                text: t("← Back", "← Назад")
                visible: currentStep === 1 || currentStep === 2
                enabled: !installerBridge.busy
                onClicked: currentStep = currentStep - 1
            }

            Button {
                text: t("Continue →", "Далее →")
                visible: currentStep === 0 || currentStep === 1
                highlighted: true
                enabled: !installerBridge.busy && (currentStep === 0 ? diskValid : accountValid)
                onClicked: currentStep = currentStep + 1
            }

            Button {
                id: installBtn
                visible: currentStep === 2
                highlighted: true
                text: selectedMode === "wipe-disk"
                      ? t("Erase && Install Furrbyte Linux", "Стереть и установить Furrbyte Linux")
                      : t("Install Furrbyte Linux", "Установить Furrbyte Linux")
                enabled: canInstall
                onClicked: confirmFormat.open()
            }
        }
    }
}
