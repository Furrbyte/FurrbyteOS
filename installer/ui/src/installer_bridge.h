#pragma once

#include <QByteArray>
#include <QObject>
#include <QString>

class InstallerBridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QString planJson READ planJson NOTIFY planJsonChanged)
    Q_PROPERTY(QString statusText READ statusText NOTIFY statusTextChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)
    Q_PROPERTY(QString prefillDevice READ prefillDevice CONSTANT)
    Q_PROPERTY(QString prefillSerial READ prefillSerial CONSTANT)
    Q_PROPERTY(QString prefillSizeBytes READ prefillSizeBytes CONSTANT)
    Q_PROPERTY(QString prefillPassphrase READ prefillPassphrase CONSTANT)

public:
    explicit InstallerBridge(QObject *parent = nullptr) : QObject(parent) {}

    QString planJson() const { return m_planJson; }
    QString statusText() const { return m_statusText; }
    bool busy() const { return m_busy; }
    QString prefillDevice() const { return m_prefillDevice; }
    QString prefillSerial() const { return m_prefillSerial; }
    QString prefillSizeBytes() const { return m_prefillSizeBytes; }
    QString prefillPassphrase() const { return m_prefillPassphrase; }

    void setPrefill(const QString &device, const QString &serial, const QString &sizeBytes, const QString &passphrase) {
        m_prefillDevice = device;
        m_prefillSerial = serial;
        m_prefillSizeBytes = sizeBytes;
        m_prefillPassphrase = passphrase;
    }

    Q_INVOKABLE QString probeDevice(const QString &device);
    Q_INVOKABLE QString generatePlan(const QString &device, const QString &serial, const QString &sizeBytes,
                                     const QString &hostname, const QString &username, const QString &passphrase,
                                     const QString &packagesDir, const QString &pubkeyPath);
    Q_INVOKABLE QString runInstall(const QString &device, const QString &serial, const QString &sizeBytes,
                                   const QString &hostname, const QString &username, const QString &passphrase,
                                   const QString &packagesDir, const QString &pubkeyPath, bool dryRun);

signals:
    void planJsonChanged();
    void statusTextChanged();
    void busyChanged();

private:
    QString invokeBackend(const QStringList &args, int *rcOut, const QByteArray &input = {}, bool elevate = false);
    QString m_planJson;
    QString m_statusText;
    bool m_busy = false;
    QString m_prefillDevice;
    QString m_prefillSerial;
    QString m_prefillSizeBytes;
    QString m_prefillPassphrase;
};
