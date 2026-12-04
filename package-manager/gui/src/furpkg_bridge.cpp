#include "furpkg_bridge.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QSet>
#include <QTimer>

#include <memory>

namespace {

// Read-only unprivileged queries are bounded; root pkexec operations never have
// a hard timeout and are never killed because kill() on a root child fails with
// EPERM and would falsely report failure while furpkg mutates the live system.
constexpr int kReadOnlyQueryTimeoutMs = 30000;
constexpr qint64 kMaxOutputBytes = 16 * 1024 * 1024;

void appendCapped(QByteArray &buffer, bool &truncated, const QByteArray &chunk) {
    if (chunk.isEmpty() || truncated) {
        return;
    }
    const qint64 remaining = kMaxOutputBytes - buffer.size();
    if (remaining <= 0) {
        truncated = true;
        return;
    }
    if (chunk.size() > remaining) {
        buffer.append(chunk.constData(), static_cast<qsizetype>(remaining));
        truncated = true;
    } else {
        buffer.append(chunk);
    }
}

QString extractLastLine(const QByteArray &chunk) {
    const QString text = QString::fromUtf8(chunk);
    const QStringList lines = text.split('\n');
    for (qsizetype i = lines.size() - 1; i >= 0; --i) {
        const QString line = lines.at(i).trimmed();
        if (!line.isEmpty()) {
            return line;
        }
    }
    return {};
}

} // namespace

QString FurpkgBridge::CommandResult::combinedOutput() const {
    if (timedOut) {
        return errorString;
    }
    if (!stdoutText.isEmpty() && !stderrText.isEmpty()) {
        return stdoutText + "\n" + stderrText;
    }
    if (!stdoutText.isEmpty()) {
        return stdoutText;
    }
    if (!stderrText.isEmpty()) {
        return stderrText;
    }
    if (!finishedNormally && !errorString.isEmpty()) {
        return errorString;
    }
    return {};
}

FurpkgBridge::FurpkgBridge(QObject *parent) : QObject(parent) {
    QTimer::singleShot(0, this, &FurpkgBridge::refreshInstalled);
}

FurpkgBridge::~FurpkgBridge() {
    if (m_activeProcess && m_activeProcess->state() != QProcess::NotRunning) {
        m_activeProcess->disconnect(this);
        if (m_activeIsPrivileged) {
            // Never call kill() or run ~QProcess on a root pkexec child:
            // kill() returns EPERM and ~QProcess blocks in waitForFinished().
            m_activeProcess->setParent(nullptr);
        } else {
            m_activeProcess->terminate();
            if (!m_activeProcess->waitForFinished(1000)) {
                m_activeProcess->kill();
                m_activeProcess->waitForFinished(1000);
            }
        }
        m_activeProcess = nullptr;
        m_activeIsPrivileged = false;
    }
}

void FurpkgBridge::setStatus(const QString &status) {
    if (m_lastStatus != status) {
        m_lastStatus = status;
        emit lastStatusChanged();
    }
}

void FurpkgBridge::setBusyState(bool busy, bool privileged) {
    const bool busyDidChange = (m_busy != busy);
    const bool privDidChange = (m_privilegedBusy != privileged);
    m_busy = busy;
    m_privilegedBusy = privileged;
    if (busyDidChange) {
        emit busyChanged();
    }
    if (privDidChange) {
        emit privilegedBusyChanged();
    }
}

void FurpkgBridge::notifyBusyCloseBlocked() {
    setStatus(tr("A privileged package operation is still in progress. Please wait for it to finish before closing."));
}

void FurpkgBridge::runAsync(const QString &program,
                            const QStringList &args,
                            bool privileged,
                            const QString &runningStatus,
                            bool streamStatus,
                            CompletionCallback onDone) {
    setBusyState(true, privileged);
    if (!runningStatus.isEmpty()) {
        setStatus(runningStatus);
    }

    auto *proc = new QProcess(this);
    m_activeProcess = proc;
    m_activeIsPrivileged = privileged;

    struct RunState {
        QByteArray stdoutBuf;
        QByteArray stderrBuf;
        QString lastError;
        CompletionCallback onDone;
        bool completed = false;
        bool timedOut = false;
        bool stdoutTruncated = false;
        bool stderrTruncated = false;
    };

    auto state = std::make_shared<RunState>();
    state->onDone = std::move(onDone);

    auto updateLiveStatus = [this, runningStatus](const QByteArray &chunk) {
        const QString line = extractLastLine(chunk);
        if (line.isEmpty()) {
            return;
        }
        if (runningStatus.isEmpty()) {
            setStatus(line);
        } else {
            setStatus(QString("%1\n%2").arg(runningStatus, line));
        }
    };

    QObject::connect(proc, &QProcess::readyReadStandardOutput, this,
                     [proc, state, streamStatus, updateLiveStatus]() {
        const QByteArray chunk = proc->readAllStandardOutput();
        appendCapped(state->stdoutBuf, state->stdoutTruncated, chunk);
        if (streamStatus) {
            updateLiveStatus(chunk);
        }
    });

    QObject::connect(proc, &QProcess::readyReadStandardError, this,
                     [proc, state, streamStatus, updateLiveStatus]() {
        const QByteArray chunk = proc->readAllStandardError();
        appendCapped(state->stderrBuf, state->stderrTruncated, chunk);
        if (streamStatus) {
            updateLiveStatus(chunk);
        }
    });

    QTimer *timeoutTimer = nullptr;
    if (!privileged) {
        timeoutTimer = new QTimer(proc);
        timeoutTimer->setSingleShot(true);
        QObject::connect(timeoutTimer, &QTimer::timeout, proc, [proc, state]() {
            if (state->completed || proc->state() == QProcess::NotRunning) {
                return;
            }
            state->timedOut = true;
            proc->terminate();
            QTimer::singleShot(3000, proc, [proc, state]() {
                if (!state->completed && proc->state() != QProcess::NotRunning) {
                    proc->kill();
                }
            });
        });
        timeoutTimer->start(kReadOnlyQueryTimeoutMs);
    }

    auto complete = [this, proc, timeoutTimer, state](int exitCode,
                                                      bool finishedNormally,
                                                      const QString &errorStr) {
        if (state->completed) {
            return;
        }
        state->completed = true;
        if (timeoutTimer) {
            timeoutTimer->stop();
        }
        appendCapped(state->stdoutBuf, state->stdoutTruncated, proc->readAllStandardOutput());
        appendCapped(state->stderrBuf, state->stderrTruncated, proc->readAllStandardError());

        if (m_activeProcess == proc) {
            m_activeProcess = nullptr;
            m_activeIsPrivileged = false;
        }
        proc->deleteLater();

        CommandResult result;
        result.finishedNormally = finishedNormally && !state->timedOut;
        result.exitCode = result.finishedNormally ? exitCode : -1;
        result.timedOut = state->timedOut;
        result.stdoutText = QString::fromUtf8(state->stdoutBuf).trimmed();
        result.stderrText = QString::fromUtf8(state->stderrBuf).trimmed();
        result.errorString = errorStr;

        CompletionCallback callback = std::move(state->onDone);
        if (callback) {
            callback(result);
        }
        if (m_activeProcess == nullptr) {
            setBusyState(false, false);
        }
    };

    QObject::connect(proc, &QProcess::finished, this,
                     [complete, state, proc](int exitCode, QProcess::ExitStatus exitStatus) {
        const bool normal = (exitStatus == QProcess::NormalExit) && !state->timedOut;
        const QString err = state->timedOut
            ? QString("Read-only package query timed out after %1s").arg(kReadOnlyQueryTimeoutMs / 1000)
            : (normal ? QString() : (state->lastError.isEmpty() ? proc->errorString() : state->lastError));
        complete(exitCode, normal, err);
    });

    QObject::connect(proc, &QProcess::errorOccurred, this,
                     [complete, state, proc](QProcess::ProcessError error) {
        state->lastError = proc->errorString();
        if (error == QProcess::FailedToStart) {
            complete(-1, false, proc->errorString());
        }
    });

    proc->start(program, args);
}

void FurpkgBridge::refreshInstalledInternal(bool preserveStatus) {
    auto applyResult = [this, preserveStatus](const CommandResult &res) {
        if (res.finishedNormally && res.exitCode == 0) {
            QVariantList items;
            const QJsonDocument doc = QJsonDocument::fromJson(res.stdoutText.toUtf8());
            if (doc.isArray()) {
                for (const QJsonValue &v : doc.array()) {
                    items.append(v.toObject().toVariantMap());
                }
            }
            m_installed = items;
            emit installedPackagesChanged();
            if (!preserveStatus) {
                setStatus(QString("Loaded %1 installed packages").arg(items.size()));
            }
        } else if (!preserveStatus) {
            m_installed.clear();
            emit installedPackagesChanged();
            setStatus(QString("Failed to query furpkg (rc=%1): %2")
                          .arg(res.exitCode)
                          .arg(res.combinedOutput()));
        }
    };

    runAsync("/usr/bin/furpkg",
             {"list", "--root", "/", "--allow-live-root", "--json"},
             /*privileged=*/false,
             preserveStatus ? QString() : tr("Loading installed packages..."),
             /*streamStatus=*/false,
             [this, preserveStatus, applyResult](const CommandResult &res) {
        if ((!res.finishedNormally || res.exitCode != 0) &&
            res.combinedOutput().contains("readonly database")) {
            runAsync("/usr/bin/pkexec",
                     {"/usr/libexec/furrbyte-pkg-list"},
                     /*privileged=*/true,
                     preserveStatus ? QString() : tr("Loading installed packages..."),
                     /*streamStatus=*/false,
                     applyResult);
            return;
        }
        applyResult(res);
    });
}

void FurpkgBridge::refreshInstalled() {
    if (m_busy) {
        return;
    }
    refreshInstalledInternal(/*preserveStatus=*/false);
}

void FurpkgBridge::refreshRepositoryInternal(const QString &repoName) {
    runAsync("/usr/bin/furpkg",
             {"repo-search", "--root", "/", "--allow-live-root", "--name", repoName, "--json"},
             /*privileged=*/false,
             tr("Loading repository catalog..."),
             /*streamStatus=*/false,
             [this](const CommandResult &res) {
        const QJsonDocument document = QJsonDocument::fromJson(res.stdoutText.toUtf8());
        m_repository.clear();
        if (res.finishedNormally && res.exitCode == 0 && document.isArray()) {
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
            setStatus(tr("Could not read the repository catalog. Sync the repository and try again.\n%1")
                          .arg(res.combinedOutput()));
        }
        emit repositoryPackagesChanged();
    });
}

void FurpkgBridge::refreshRepository(const QString &repoName) {
    if (m_busy) {
        return;
    }
    refreshRepositoryInternal(repoName);
}

void FurpkgBridge::verifyPackage(const QString &name) {
    if (m_busy) {
        return;
    }
    runAsync("/usr/bin/pkexec",
             {"/usr/libexec/furrbyte-pkg-helper", "verify-installed", name},
             /*privileged=*/true,
             QString("Verifying %1...").arg(name),
             /*streamStatus=*/true,
             [this, name](const CommandResult &res) {
        const QString out = res.combinedOutput();
        setStatus(res.finishedNormally && res.exitCode == 0
                      ? QString("Verified %1: %2").arg(name, out)
                      : QString("Verify failed: %1").arg(out));
    });
}

void FurpkgBridge::syncRepository(const QString &repoName) {
    if (m_busy) {
        return;
    }
    runAsync("/usr/bin/pkexec",
             {"/usr/libexec/furrbyte-pkg-helper", "repo-sync", repoName},
             /*privileged=*/true,
             QString("Syncing repository %1...").arg(repoName),
             /*streamStatus=*/true,
             [this, repoName](const CommandResult &res) {
        if (res.finishedNormally && res.exitCode == 0) {
            refreshRepositoryInternal(repoName);
        } else {
            setStatus(QString("Sync failed: %1").arg(res.combinedOutput()));
        }
    });
}

void FurpkgBridge::checkUpdates(const QString &repoName) {
    if (m_busy) {
        return;
    }
    runAsync("/usr/bin/pkexec",
             {"/usr/libexec/furrbyte-pkg-helper", "update", repoName},
             /*privileged=*/true,
             QString("Checking updates for %1...").arg(repoName),
             /*streamStatus=*/true,
             [this](const CommandResult &res) {
        const QString out = res.combinedOutput();
        setStatus(res.finishedNormally && res.exitCode == 0
                      ? out
                      : QString("Update check failed: %1").arg(out));
    });
}

void FurpkgBridge::upgradeSystem(const QString &repoName) {
    if (m_busy) {
        return;
    }
    runAsync("/usr/bin/pkexec",
             {"/usr/libexec/furrbyte-pkg-helper", "system-upgrade", repoName},
             /*privileged=*/true,
             QString("Upgrading system from %1...").arg(repoName),
             /*streamStatus=*/true,
             [this](const CommandResult &res) {
        const QString out = res.combinedOutput();
        setStatus(res.finishedNormally && res.exitCode == 0
                      ? QString("System update complete:\n%1").arg(out)
                      : QString("System upgrade failed: %1").arg(out));
        refreshInstalledInternal(/*preserveStatus=*/true);
    });
}

void FurpkgBridge::installFromRepo(const QString &repoName, const QString &pkgName) {
    if (m_busy) {
        return;
    }
    runAsync("/usr/bin/pkexec",
             {"/usr/libexec/furrbyte-pkg-helper", "repo-install", repoName, pkgName},
             /*privileged=*/true,
             QString("Installing %1 from %2...").arg(pkgName, repoName),
             /*streamStatus=*/true,
             [this, repoName, pkgName](const CommandResult &res) {
        const QString out = res.combinedOutput();
        setStatus(res.finishedNormally && res.exitCode == 0
                      ? QString("Installed %1 from %2").arg(pkgName, repoName)
                      : QString("Install failed: %1").arg(out));
        refreshInstalledInternal(/*preserveStatus=*/true);
    });
}

void FurpkgBridge::removePackage(const QString &pkgName) {
    if (m_busy) {
        return;
    }
    runAsync("/usr/bin/pkexec",
             {"/usr/libexec/furrbyte-pkg-helper", "remove", pkgName},
             /*privileged=*/true,
             QString("Removing %1...").arg(pkgName),
             /*streamStatus=*/true,
             [this, pkgName](const CommandResult &res) {
        const QString out = res.combinedOutput();
        setStatus(res.finishedNormally && res.exitCode == 0
                      ? QString("Removed %1").arg(pkgName)
                      : QString("Remove failed: %1").arg(out));
        refreshInstalledInternal(/*preserveStatus=*/true);
    });
}
