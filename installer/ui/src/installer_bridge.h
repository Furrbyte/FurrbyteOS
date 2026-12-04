#pragma once

#include <QByteArray>
#include <QObject>
#include <QString>
#include <QVariantList>

class InstallerBridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QString planJson READ planJson NOTIFY planJsonChanged)
    Q_PROPERTY(QString statusText READ statusText NOTIFY statusTextChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)
    Q_PROPERTY(int progressPercent READ progressPercent NOTIFY progressPercentChanged)
    Q_PROPERTY(bool installSucceeded READ installSucceeded NOTIFY installSucceededChanged)
    Q_PROPERTY(QVariantList disksModel READ disksModel NOTIFY disksModelChanged)
    Q_PROPERTY(QVariantList espPartitionsModel READ espPartitionsModel NOTIFY diskInspectionChanged)
    Q_PROPERTY(QVariantList rootPartitionsModel READ rootPartitionsModel NOTIFY diskInspectionChanged)
    Q_PROPERTY(qint64 diskFreeBytes READ diskFreeBytes NOTIFY diskInspectionChanged)
    Q_PROPERTY(bool diskWindowsDetected READ diskWindowsDetected NOTIFY diskInspectionChanged)
    Q_PROPERTY(bool diskHasGpt READ diskHasGpt NOTIFY diskInspectionChanged)
    Q_PROPERTY(QString diskSummary READ diskSummary NOTIFY diskInspectionChanged)
    Q_PROPERTY(QVariantList partitionBarModel READ partitionBarModel NOTIFY diskInspectionChanged)
    Q_PROPERTY(QString prefillDevice READ prefillDevice CONSTANT)
    Q_PROPERTY(QString prefillSerial READ prefillSerial CONSTANT)
    Q_PROPERTY(QString prefillSizeBytes READ prefillSizeBytes CONSTANT)
    Q_PROPERTY(QString prefillUserPassword READ prefillUserPassword CONSTANT)
    Q_PROPERTY(QString prefillPassphrase READ prefillPassphrase CONSTANT)

public:
    explicit InstallerBridge(QObject *parent = nullptr) : QObject(parent) {}

    QString planJson() const { return m_planJson; }
    QString statusText() const { return m_statusText; }
    bool busy() const { return m_busy; }
    int progressPercent() const { return m_progressPercent; }
    bool installSucceeded() const { return m_installSucceeded; }
    QVariantList disksModel() const { return m_disksModel; }
    QVariantList espPartitionsModel() const { return m_espPartitionsModel; }
    QVariantList rootPartitionsModel() const { return m_rootPartitionsModel; }
    qint64 diskFreeBytes() const { return m_diskFreeBytes; }
    bool diskWindowsDetected() const { return m_diskWindowsDetected; }
    bool diskHasGpt() const { return m_diskHasGpt; }
    QString diskSummary() const { return m_diskSummary; }
    QVariantList partitionBarModel() const { return m_partitionBarModel; }
    QString prefillDevice() const { return m_prefillDevice; }
    QString prefillSerial() const { return m_prefillSerial; }
    QString prefillSizeBytes() const { return m_prefillSizeBytes; }
    QString prefillUserPassword() const { return m_prefillUserPassword; }
    QString prefillPassphrase() const { return m_prefillPassphrase; }

    void setPrefill(const QString &device, const QString &serial, const QString &sizeBytes, const QString &passphrase, const QString &userPassword) {
        m_prefillDevice = device;
        m_prefillSerial = serial;
        m_prefillSizeBytes = sizeBytes;
        m_prefillPassphrase = passphrase;
        m_prefillUserPassword = userPassword;
    }

    Q_INVOKABLE void refreshDisks();
    Q_INVOKABLE void inspectDisk(const QString &device);
    Q_INVOKABLE QString probeDevice(const QString &device);
    Q_INVOKABLE QString generatePlan(const QString &device, const QString &serial, const QString &sizeBytes,
                                     const QString &mode, const QString &espPartition, const QString &rootPartition,
                                     const QString &hostname, const QString &username, const QString &userPassword,
                                     const QString &timezone, const QString &locale, const QString &passphrase,
                                     const QString &packagesDir, const QString &pubkeyPath);
    Q_INVOKABLE QString runInstall(const QString &device, const QString &serial, const QString &sizeBytes,
                                   const QString &mode, const QString &espPartition, const QString &rootPartition,
                                   const QString &hostname, const QString &username, const QString &userPassword,
                                   const QString &timezone, const QString &locale, const QString &passphrase,
                                   const QString &packagesDir, const QString &pubkeyPath, bool dryRun);
    Q_INVOKABLE void rebootSystem();

signals:
    void planJsonChanged();
    void statusTextChanged();
    void busyChanged();
    void progressPercentChanged();
    void installSucceededChanged();
    void disksModelChanged();
    void diskInspectionChanged();

private:
    QString invokeBackend(const QStringList &args, int *rcOut, const QByteArray &input = {}, bool elevate = false);
    QString m_planJson;
    QString m_statusText;
    bool m_busy = false;
    int m_progressPercent = 0;
    bool m_installSucceeded = false;
    QVariantList m_disksModel;
    QVariantList m_espPartitionsModel;
    QVariantList m_rootPartitionsModel;
    qint64 m_diskFreeBytes = 0;
    bool m_diskWindowsDetected = false;
    bool m_diskHasGpt = false;
    QString m_diskSummary;
    QVariantList m_partitionBarModel;
    QString m_prefillDevice;
    QString m_prefillSerial;
    QString m_prefillSizeBytes;
    QString m_prefillPassphrase;
    QString m_prefillUserPassword;
};
