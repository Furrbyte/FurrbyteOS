#include "installer_bridge.h"

#include <QProcess>

QString InstallerBridge::invokeBackend(const QStringList &args, int *rcOut) {
    m_busy = true;
    emit busyChanged();
    QProcess proc;
    proc.start("/usr/bin/furrbyte-installer", args);
    proc.waitForFinished(600000);
    if (rcOut) {
        *rcOut = proc.exitCode();
    }
    const QString out = QString::fromUtf8(proc.readAllStandardOutput()).trimmed();
    const QString err = QString::fromUtf8(proc.readAllStandardError()).trimmed();
    m_busy = false;
    emit busyChanged();
    return out.isEmpty() ? err : out;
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
        "--luks-passphrase", passphrase,
        "--packages-dir", packagesDir,
        "--pubkey", pubkeyPath,
    }, &rc);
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
        "--luks-passphrase", passphrase,
        "--packages-dir", packagesDir,
        "--pubkey", pubkeyPath,
    };
    if (dryRun) {
        args << "--dry-run";
    } else {
        args << "--confirm-destructive-format";
    }
    int rc = -1;
    const QString out = invokeBackend(args, &rc);
    m_planJson = out;
    emit planJsonChanged();
    m_statusText = rc == 0 ? (dryRun ? "Dry-run passed" : "Installation completed cleanly") : ("Install failed: " + out);
    emit statusTextChanged();
    return out;
}
