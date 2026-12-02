#include "furpkg_bridge.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>

FurpkgBridge::FurpkgBridge(QObject *parent) : QObject(parent) {
    refreshInstalled();
}

void FurpkgBridge::setStatus(const QString &status) {
    if (m_lastStatus != status) {
        m_lastStatus = status;
        emit lastStatusChanged();
    }
}

QString FurpkgBridge::runCommand(const QString &program, const QStringList &args, int *exitCode) {
    m_busy = true;
    emit busyChanged();
    QProcess proc;
    proc.start(program, args);
    const bool finished = proc.waitForStarted() && proc.waitForFinished(120000);
    if (exitCode) {
        *exitCode = finished && proc.exitStatus() == QProcess::NormalExit ? proc.exitCode() : -1;
    }
    const QString out = QString::fromUtf8(proc.readAllStandardOutput()).trimmed();
    const QString err = QString::fromUtf8(proc.readAllStandardError()).trimmed();
    m_busy = false;
    emit busyChanged();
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

QString FurpkgBridge::verifyPackage(const QString &name) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "verify-installed", name}, &rc);
    setStatus(rc == 0 ? QString("Verified %1: %2").arg(name, out) : QString("Verify failed: %1").arg(out));
    return m_lastStatus;
}

QString FurpkgBridge::syncRepository(const QString &repoName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "repo-sync", repoName}, &rc);
    setStatus(rc == 0 ? QString("Synced repo '%1': %2").arg(repoName, out) : QString("Sync failed: %1").arg(out));
    return m_lastStatus;
}

QString FurpkgBridge::installFromRepo(const QString &repoName, const QString &pkgName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "repo-install", repoName, pkgName}, &rc);
    setStatus(rc == 0 ? QString("Installed %1 from %2").arg(pkgName, repoName) : QString("Install failed: %1").arg(out));
    refreshInstalled();
    return m_lastStatus;
}

QString FurpkgBridge::removePackage(const QString &pkgName) {
    int rc = -1;
    const QString out = runCommand("/usr/bin/pkexec", {"/usr/libexec/furrbyte-pkg-helper", "remove", pkgName}, &rc);
    setStatus(rc == 0 ? QString("Removed %1").arg(pkgName) : QString("Remove failed: %1").arg(out));
    refreshInstalled();
    return m_lastStatus;
}
