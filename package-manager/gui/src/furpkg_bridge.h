#pragma once

#include <QObject>
#include <QString>
#include <QVariantList>

class FurpkgBridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantList installedPackages READ installedPackages NOTIFY installedPackagesChanged)
    Q_PROPERTY(QVariantList repositoryPackages READ repositoryPackages NOTIFY repositoryPackagesChanged)
    Q_PROPERTY(QString lastStatus READ lastStatus NOTIFY lastStatusChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)

public:
    explicit FurpkgBridge(QObject *parent = nullptr);

    QVariantList installedPackages() const { return m_installed; }
    QVariantList repositoryPackages() const { return m_repository; }
    QString lastStatus() const { return m_lastStatus; }
    bool busy() const { return m_busy; }

    Q_INVOKABLE void refreshInstalled();
    Q_INVOKABLE void refreshRepository(const QString &repoName);
    Q_INVOKABLE QString verifyPackage(const QString &name);
    Q_INVOKABLE QString syncRepository(const QString &repoName);
    Q_INVOKABLE QString checkUpdates(const QString &repoName);
    Q_INVOKABLE QString upgradeSystem(const QString &repoName);
    Q_INVOKABLE QString installFromRepo(const QString &repoName, const QString &pkgName);
    Q_INVOKABLE QString removePackage(const QString &pkgName);

signals:
    void installedPackagesChanged();
    void repositoryPackagesChanged();
    void lastStatusChanged();
    void busyChanged();

private:
    QString runCommand(const QString &program, const QStringList &args, int *exitCode = nullptr, int timeoutMs = 120000);
    void setStatus(const QString &status);

    QVariantList m_installed;
    QVariantList m_repository;
    QString m_lastStatus;
    bool m_busy = false;
};
