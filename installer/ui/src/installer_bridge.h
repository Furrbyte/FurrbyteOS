#pragma once

#include <QByteArray>
#include <QObject>
#include <QString>

class InstallerBridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QString planJson READ planJson NOTIFY planJsonChanged)
    Q_PROPERTY(QString statusText READ statusText NOTIFY statusTextChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)

public:
    explicit InstallerBridge(QObject *parent = nullptr) : QObject(parent) {}

    QString planJson() const { return m_planJson; }
    QString statusText() const { return m_statusText; }
    bool busy() const { return m_busy; }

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
};
