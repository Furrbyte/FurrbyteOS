#pragma once

#include <QObject>
#include <QProcess>
#include <QString>
#include <QStringList>
#include <QVariantList>

#include <functional>

class FurpkgBridge : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantList installedPackages READ installedPackages NOTIFY installedPackagesChanged)
    Q_PROPERTY(QVariantList repositoryPackages READ repositoryPackages NOTIFY repositoryPackagesChanged)
    Q_PROPERTY(QString lastStatus READ lastStatus NOTIFY lastStatusChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)
    Q_PROPERTY(bool privilegedBusy READ privilegedBusy NOTIFY privilegedBusyChanged)

public:
    explicit FurpkgBridge(QObject *parent = nullptr);
    ~FurpkgBridge() override;

    QVariantList installedPackages() const { return m_installed; }
    QVariantList repositoryPackages() const { return m_repository; }
    QString lastStatus() const { return m_lastStatus; }
    bool busy() const { return m_busy; }
    bool privilegedBusy() const { return m_privilegedBusy; }

    Q_INVOKABLE void refreshInstalled();
    Q_INVOKABLE void refreshRepository(const QString &repoName);
    Q_INVOKABLE void verifyPackage(const QString &name);
    Q_INVOKABLE void syncRepository(const QString &repoName);
    Q_INVOKABLE void checkUpdates(const QString &repoName);
    Q_INVOKABLE void upgradeSystem(const QString &repoName);
    Q_INVOKABLE void installFromRepo(const QString &repoName, const QString &pkgName);
    Q_INVOKABLE void removePackage(const QString &pkgName);
    Q_INVOKABLE void notifyBusyCloseBlocked();

signals:
    void installedPackagesChanged();
    void repositoryPackagesChanged();
    void lastStatusChanged();
    void busyChanged();
    void privilegedBusyChanged();

private:
    struct CommandResult {
        int exitCode = -1;
        bool finishedNormally = false;
        bool timedOut = false;
        QString stdoutText;
        QString stderrText;
        QString errorString;

        QString combinedOutput() const;
    };

    using CompletionCallback = std::function<void(const CommandResult &)>;

    void runAsync(const QString &program,
                  const QStringList &args,
                  bool privileged,
                  const QString &runningStatus,
                  bool streamStatus,
                  CompletionCallback onDone);
    void refreshInstalledInternal(bool preserveStatus);
    void refreshRepositoryInternal(const QString &repoName);
    void setStatus(const QString &status);
    void setBusyState(bool busy, bool privileged);

    QVariantList m_installed;
    QVariantList m_repository;
    QString m_lastStatus;
    bool m_busy = false;
    bool m_privilegedBusy = false;
    QProcess *m_activeProcess = nullptr;
    bool m_activeIsPrivileged = false;
};
