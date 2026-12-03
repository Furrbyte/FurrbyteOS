#include "furpkg_bridge.h"

#include <QEventLoop>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QSet>
#include <QTimer>

FurpkgBridge::FurpkgBridge(QObject *parent) : QObject(parent) {
    refreshInstalled();
}

void FurpkgBridge::setStatus(const QString &status) {
    if (m_lastStatus != status) {
        m_lastStatus = status;
        emit lastStatusChanged();
    }
}

QString FurpkgBridge::runCommand(const QString &program, const QStringList &args, int *exitCode, int timeoutMs) {
    m_busy = true;
    emit busyChanged();
    QProcess proc;
    QEventLoop loop;
    bool timedOut = false;
    QTimer timer;
    timer.setSingleShot(true);
    QObject::connect(&timer, &QTimer::timeout, &loop, [&]() {
        timedOut = true;
        proc.kill();
        loop.quit();
    });
    QObject::connect(&proc, &QProcess::finished, &loop, &QEventLoop::quit);
    QObject::connect(&proc, &QProcess::errorOccurred, &loop, &QEventLoop::quit);

    proc.start(program, args);
    if (!proc.waitForStarted(5000)) {
        if (exitCode) {
            *exitCode = -1;
        }
        m_busy = false;
        emit busyChanged();
        return proc.errorString();
    }
    if (proc.state() != QProcess::NotRunning) {
        timer.start(timeoutMs);
        loop.exec();
        timer.stop();
    }

    const bool finished = !timedOut && proc.state() == QProcess::NotRunning && proc.exitStatus() == QProcess::NormalExit;
    if (exitCode) {
        *exitCode = finished ? proc.exitCode() : -1;
    }
    const QString out = QString::fromUtf8(proc.readAllStandardOutput()).trimmed();
    const QString err = QString::fromUtf8(proc.readAllStandardError()).trimmed();
    m_busy = false;
    emit busyChanged();
    if (timedOut) {
        return QString("Package command timed out after %1s").arg(timeoutMs / 1000);
    }
    if (!finished) {
        return proc.errorString();
    }
    if (!out.isEmpty() && !err.isEmpty()) {
        return out + "\n" + err;
    }
    return !out.isEmpty() ? out : err;
}

void FurpkgBridge::refreshInstalled() {
    int rc = -1;
    QString raw = runCommand("/usr/bin/furpkg", {"list", "--root", "/", "--allow-live-root", "--json"}, &rc);
    if (rc != 0 && raw.contains("readonly database")) {
        raw = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-list"}, &rc);
    }
    QVariantList items;
    if (rc == 0) {
        const QJsonDocument doc = QJsonDocument::fromJson(raw.toUtf8());
        if (doc.isArray()) {
            for (const QJsonValue &v : doc.array()) {
                items.append(v.toObject().toVariantMap());
            }
        }
        setStatus(QString("Loaded %1 installed packages").arg(items.size()));
    } else {
        setStatus(QString("Failed to query furpkg (rc=%1): %2").arg(rc).arg(raw));
    }
    m_installed = items;
    emit installedPackagesChanged();
}

void FurpkgBridge::refreshRepository(const QString &repoName) {
    int rc = -1;
    const QString output = runCommand("/usr/bin/furpkg",
        {"repo-search", "--root", "/", "--allow-live-root", "--name", repoName, "--json"}, &rc);
    const QJsonDocument document = QJsonDocument::fromJson(output.toUtf8());
    m_repository.clear();
    if (rc == 0 && document.isArray()) {
        QSet<QString> names;
        for (const QJsonValue &entry : document.array()) {
            const QJsonObject item = entry.toObject();
            const QString name = item.value("name").toString();
            if (!name.isEmpty() && !names.contains(name)) {
                names.insert(name);
                m_repository.append(item.toVariantMap());
            }
        }
        setStatus(tr("Loaded %1 packages from the repository").arg(m_repository.size()));
    } else {
        setStatus(tr("Could not read the repository catalog. Sync the repository and try again.\n%1").arg(output));
    }
    emit repositoryPackagesChanged();
}

QString FurpkgBridge::verifyPackage(const QString &name) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "verify-installed", name}, &rc);
    setStatus(rc == 0 ? QString("Verified %1: %2").arg(name, out) : QString("Verify failed: %1").arg(out));
    return m_lastStatus;
}

QString FurpkgBridge::syncRepository(const QString &repoName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "repo-sync", repoName}, &rc);
    if (rc == 0) {
        refreshRepository(repoName);
    } else {
        setStatus(QString("Sync failed: %1").arg(out));
    }
    return m_lastStatus;
}

QString FurpkgBridge::checkUpdates(const QString &repoName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "update", repoName}, &rc);
    setStatus(rc == 0 ? out : QString("Update check failed: %1").arg(out));
    return m_lastStatus;
}

QString FurpkgBridge::upgradeSystem(const QString &repoName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "system-upgrade", repoName}, &rc, 600000);
    refreshInstalled();
    setStatus(rc == 0 ? QString("System update complete:\n%1").arg(out) : QString("System upgrade failed: %1").arg(out));
    return m_lastStatus;
}

QString FurpkgBridge::installFromRepo(const QString &repoName, const QString &pkgName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "repo-install", repoName, pkgName}, &rc);
    refreshInstalled();
    setStatus(rc == 0 ? QString("Installed %1 from %2").arg(pkgName, repoName) : QString("Install failed: %1").arg(out));
    return m_lastStatus;
}

QString FurpkgBridge::removePackage(const QString &pkgName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "remove", pkgName}, &rc);
    setStatus(rc == 0 ? QString("Removed %1").arg(pkgName) : QString("Remove failed: %1").arg(out));
    refreshInstalled();
    return m_lastStatus;
}
