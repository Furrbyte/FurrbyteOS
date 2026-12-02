#include "installer_bridge.h"

#include <QProcess>
#include <unistd.h>

QString InstallerBridge::invokeBackend(const QStringList &args, int *rcOut, const QByteArray &input, bool elevate) {
    m_busy = true;
    emit busyChanged();
    QProcess proc;
    QString program = "/usr/bin/furrbyte-installer";
    QStringList backendArgs = args;
    if (elevate && geteuid() != 0) {
        backendArgs.prepend(program);
        program = "/usr/bin/pkexec";
    }
    proc.start(program, backendArgs);
    bool finished = false;
    if (proc.waitForStarted()) {
        if (!input.isEmpty()) {
            proc.write(input);
        }
        proc.closeWriteChannel();
        finished = proc.waitForFinished(600000);
    }
    *rcOut = finished && proc.exitStatus() == QProcess::NormalExit ? proc.exitCode() : -1;
    const QString out = QString::fromUtf8(proc.readAllStandardOutput()).trimmed();
    const QString err = QString::fromUtf8(proc.readAllStandardError()).trimmed();
    m_busy = false;
    emit busyChanged();
    if (!finished) {
        return proc.errorString();
    }
    return *rcOut == 0 || err.isEmpty() ? out : err;
}

QString InstallerBridge::probeDevice(const QString &device) {
    int rc = -1;
    const QString out = invokeBackend({"probe", "--device", device}, &rc);
    m_statusText = rc == 0 ? "Device probed cleanly" : ("Probe failed: " + out);
    emit statusTextChanged();
    return out;
}

QString InstallerBridge::generatePlan(const QString &device, const QString &serial, const QString &sizeBytes,
                                      const QString &hostname, const QString &username, const QString &passphrase,
                                      const QString &packagesDir, const QString &pubkeyPath) {
    int rc = -1;
    const QString out = invokeBackend({
        "plan",
        "--target-device", device,
        "--expect-serial", serial,
        "--expect-size-bytes", sizeBytes,
        "--hostname", hostname,
        "--username", username,
        "--luks-passphrase-stdin",
        "--packages-dir", packagesDir,
        "--pubkey", pubkeyPath,
    }, &rc, passphrase.toUtf8());
    m_planJson = out;
    emit planJsonChanged();
    m_statusText = rc == 0 ? "Installation plan validated (zero disk writes)" : ("Plan rejected: " + out);
    emit statusTextChanged();
    return out;
}

QString InstallerBridge::runInstall(const QString &device, const QString &serial, const QString &sizeBytes,
                                    const QString &hostname, const QString &username, const QString &passphrase,
                                    const QString &packagesDir, const QString &pubkeyPath, bool dryRun) {
    QStringList args = {
        "install",
        "--target-device", device,
        "--expect-serial", serial,
        "--expect-size-bytes", sizeBytes,
        "--hostname", hostname,
        "--username", username,
        "--luks-passphrase-stdin",
        "--packages-dir", packagesDir,
        "--pubkey", pubkeyPath,
    };
    if (dryRun) {
        args << "--dry-run";
    } else {
        args << "--confirm-destructive-format" << "--initramfs" << "/run/furrbyte-live/live/initramfs.img";
    }
    int rc = -1;
    const QString out = invokeBackend(args, &rc, passphrase.toUtf8(), !dryRun);
    m_planJson = out;
    emit planJsonChanged();
    m_statusText = rc == 0 ? (dryRun ? "Dry-run passed" : "Installation completed cleanly") : ("Install failed: " + out);
    emit statusTextChanged();
    return out;
}
