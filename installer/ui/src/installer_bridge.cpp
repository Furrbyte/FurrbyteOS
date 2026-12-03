#include "installer_bridge.h"

#include <QEventLoop>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QTimer>
#include <QVariantMap>
#include <algorithm>
#include <unistd.h>

namespace {
QByteArray makeSecretsJson(const QString &luksPass, const QString &userPass) {
    QJsonObject obj;
    obj.insert("luks_passphrase", luksPass);
    if (!userPass.isEmpty()) {
        obj.insert("user_password", userPass);
        obj.insert("root_password", userPass);
    }
    return QJsonDocument(obj).toJson(QJsonDocument::Compact);
}
}  // namespace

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

    QStringList nonProgressErrs;
    QByteArray stderrBuffer;
    auto handleStderr = [&]() {
        stderrBuffer.append(proc.readAllStandardError());
        int nl = -1;
        while ((nl = stderrBuffer.indexOf('\n')) >= 0) {
            const QString line = QString::fromUtf8(stderrBuffer.left(nl)).trimmed();
            stderrBuffer.remove(0, nl + 1);
            if (line.startsWith("PROGRESS ")) {
                const QString rest = line.mid(9).trimmed();
                const int sp = rest.indexOf(' ');
                if (sp > 0) {
                    bool ok = false;
                    const int pct = rest.left(sp).toInt(&ok);
                    const QString msg = rest.mid(sp + 1).trimmed();
                    if (ok) {
                        m_progressPercent = pct;
                        emit progressPercentChanged();
                    }
                    if (!msg.isEmpty()) {
                        m_statusText = msg;
                        emit statusTextChanged();
                    }
                }
            } else if (!line.isEmpty()) {
                nonProgressErrs.append(line);
            }
        }
    };

    QEventLoop loop;
    bool timedOut = false;
    QTimer timer;
    timer.setSingleShot(true);
    QObject::connect(&timer, &QTimer::timeout, &loop, [&]() {
        timedOut = true;
        proc.kill();
        loop.quit();
    });
    QObject::connect(&proc, &QProcess::readyReadStandardError, &loop, handleStderr);
    QObject::connect(&proc, &QProcess::finished, &loop, &QEventLoop::quit);
    QObject::connect(&proc, &QProcess::errorOccurred, &loop, &QEventLoop::quit);

    proc.start(program, backendArgs);
    if (!proc.waitForStarted(5000)) {
        m_busy = false;
        emit busyChanged();
        *rcOut = -1;
        return proc.errorString();
    }
    if (!input.isEmpty()) {
        proc.write(input);
    }
    proc.closeWriteChannel();

    timer.start(900000);
    loop.exec();
    timer.stop();

    handleStderr();
    if (!stderrBuffer.trimmed().isEmpty()) {
        const QString tail = QString::fromUtf8(stderrBuffer).trimmed();
        if (!tail.startsWith("PROGRESS ")) {
            nonProgressErrs.append(tail);
        }
    }

    const bool finished = !timedOut && proc.state() == QProcess::NotRunning && proc.exitStatus() == QProcess::NormalExit;
    *rcOut = finished ? proc.exitCode() : -1;
    const QString out = QString::fromUtf8(proc.readAllStandardOutput()).trimmed();
    const QString err = nonProgressErrs.join("\n").trimmed();

    m_busy = false;
    emit busyChanged();
    if (timedOut) {
        return QStringLiteral("Installer process timed out after 900s");
    }
    if (!finished) {
        return proc.errorString();
    }
    return *rcOut == 0 || err.isEmpty() ? out : err;
}

void InstallerBridge::refreshDisks() {
    int rc = -1;
    const QString raw = invokeBackend({"list-disks"}, &rc);
    if (rc != 0 || raw.isEmpty()) {
        m_statusText = raw.isEmpty() ? QStringLiteral("No disks detected") : raw;
        emit statusTextChanged();
        return;
    }
    const QJsonDocument doc = QJsonDocument::fromJson(raw.toUtf8());
    if (!doc.isArray()) {
        return;
    }
    QVariantList next;
    for (const QJsonValue &val : doc.array()) {
        const QJsonObject o = val.toObject();
        const double gib = o.value("size_bytes").toDouble() / (1024.0 * 1024.0 * 1024.0);
        const QString path = o.value("path").toString();
        const QString model = o.value("model").toString();
        const bool mounted = o.value("mounted").toBool();
        const QString state = mounted ? QStringLiteral(" — in use") : QString();
        QVariantMap row;
        row.insert("path", path);
        row.insert("model", model);
        row.insert("serial", o.value("serial").toString());
        row.insert("sizeBytes", QString::number(o.value("size_bytes").toInteger()));
        row.insert("sizeGb", QString::number(gib, 'f', 1) + QStringLiteral(" GB"));
        row.insert("mounted", mounted);
        row.insert("removable", o.value("removable").toBool());
        row.insert("label", QStringLiteral("%1 (%2 GB) — %3%4").arg(model, QString::number(gib, 'f', 1), path, state));
        next.append(row);
    }
    m_disksModel = next;
    emit disksModelChanged();
    if (m_statusText.isEmpty()) {
        m_statusText = QStringLiteral("Detected %1 disk(s)").arg(m_disksModel.size());
        emit statusTextChanged();
    }
}

void InstallerBridge::inspectDisk(const QString &device) {
    m_espPartitionsModel.clear();
    m_rootPartitionsModel.clear();
    m_partitionBarModel.clear();
    m_diskFreeBytes = 0;
    m_diskWindowsDetected = false;
    m_diskHasGpt = false;
    m_diskSummary.clear();

    if (device.trimmed().isEmpty()) {
        emit diskInspectionChanged();
        return;
    }

    int rc = -1;
    const QString raw = invokeBackend({"inspect-disk", "--device", device}, &rc);
    if (rc != 0 || raw.isEmpty()) {
        m_diskSummary = QStringLiteral("Disk inspection unavailable");
        emit diskInspectionChanged();
        return;
    }
    const QJsonDocument doc = QJsonDocument::fromJson(raw.toUtf8());
    if (!doc.isObject()) {
        m_diskSummary = QStringLiteral("Invalid disk inspection JSON");
        emit diskInspectionChanged();
        return;
    }
    const QJsonObject root = doc.object();
    const QString label = root.value("label").toString();
    m_diskHasGpt = (label.compare("gpt", Qt::CaseInsensitive) == 0);
    m_diskFreeBytes = root.value("largest_free_bytes").toInteger();
    m_diskWindowsDetected = root.value("windows_detected").toBool();

    const qint64 diskBytes = qMax<qint64>(1, root.value("size_bytes").toInteger());
    const qint64 sectorSz = qMax<qint64>(512, root.value("sector_size").toInteger());
    const qint64 firstLba = root.value("first_lba").toInteger();
    const qint64 lastLba = root.value("last_lba").toInteger();

    const QJsonArray parts = root.value("partitions").toArray();
    QList<QJsonObject> sortedParts;
    sortedParts.reserve(parts.size());
    for (const QJsonValue &pv : parts) {
        const QJsonObject p = pv.toObject();
        sortedParts.append(p);
        const QString pPath = p.value("path").toString();
        const QString fstype = p.value("fstype").toString();
        const QString pLabel = p.value("label").toString();
        const QString pName = p.value("name").toString();
        const qint64 sz = p.value("size_bytes").toInteger();
        const bool isEsp = p.value("is_esp").toBool();
        const bool isProt = p.value("is_protected_os").toBool();
        const bool mounted = p.value("mounted").toBool();
        const double gib = static_cast<double>(sz) / (1024.0 * 1024.0 * 1024.0);
        const double mib = static_cast<double>(sz) / (1024.0 * 1024.0);
        const QString descName = !pLabel.isEmpty() ? pLabel : (!pName.isEmpty() ? pName : fstype);

        if (isEsp && fstype.compare("vfat", Qt::CaseInsensitive) == 0 && !mounted) {
            QVariantMap erow;
            erow.insert("path", pPath);
            erow.insert("label", QStringLiteral("%1 (%2 MB) — %3").arg(descName.isEmpty() ? QStringLiteral("EFI System") : descName, QString::number(mib, 'f', 0), pPath));
            m_espPartitionsModel.append(erow);
        }
        if (!isProt && !mounted) {
            QVariantMap rrow;
            rrow.insert("path", pPath);
            rrow.insert("sizeBytes", QString::number(sz));
            rrow.insert("label", QStringLiteral("%1 (%2 GB, %3) — %4").arg(descName.isEmpty() ? QStringLiteral("Partition") : descName, QString::number(gib, 'f', 1), fstype.isEmpty() ? QStringLiteral("empty") : fstype, pPath));
            m_rootPartitionsModel.append(rrow);
        }
    }

    std::sort(sortedParts.begin(), sortedParts.end(), [](const QJsonObject &a, const QJsonObject &b) {
        return a.value("start_sector").toInteger() < b.value("start_sector").toInteger();
    });

    auto fmtSize = [](qint64 bytes) -> QString {
        const double gb = static_cast<double>(bytes) / (1024.0 * 1024.0 * 1024.0);
        if (gb >= 1.0) {
            return QString::number(gb, 'f', 1) + QStringLiteral(" GB");
        }
        const double mb = static_cast<double>(bytes) / (1024.0 * 1024.0);
        return QString::number(mb, 'f', 0) + QStringLiteral(" MB");
    };

    qint64 cursor = firstLba > 0 ? firstLba : 2048;
    const qint64 minGapBytes = 100LL * 1024LL * 1024LL;
    for (const QJsonObject &p : sortedParts) {
        const qint64 startSec = p.value("start_sector").toInteger();
        const qint64 sizeSec = p.value("size_sectors").toInteger();
        if (startSec > cursor) {
            const qint64 gapBytes = (startSec - cursor) * sectorSz;
            if (gapBytes >= minGapBytes) {
                QVariantMap seg;
                seg.insert("kind", QStringLiteral("free"));
                seg.insert("label", QStringLiteral("Free space (%1)").arg(fmtSize(gapBytes)));
                seg.insert("sizeText", fmtSize(gapBytes));
                seg.insert("fraction", static_cast<double>(gapBytes) / static_cast<double>(diskBytes));
                m_partitionBarModel.append(seg);
            }
        }
        const qint64 sz = p.value("size_bytes").toInteger();
        const QString pPath = p.value("path").toString();
        const QString pType = p.value("part_type").toString();
        const QString fstype = p.value("fstype").toString();
        const QString pLabel = p.value("label").toString();
        const QString pName = p.value("name").toString();
        const bool isEsp = p.value("is_esp").toBool();
        QString kind = QStringLiteral("other");
        if (isEsp) {
            kind = QStringLiteral("esp");
        } else if (fstype.compare("ntfs", Qt::CaseInsensitive) == 0
                   || fstype.compare("BitLocker", Qt::CaseInsensitive) == 0
                   || pType.compare("E3C9E316-0B5C-4DB8-817D-F92DF00215AE", Qt::CaseInsensitive) == 0
                   || pType.compare("DE94BBA4-06D1-4D40-A16A-BFD50179D6AC", Qt::CaseInsensitive) == 0) {
            kind = QStringLiteral("windows");
        } else if (fstype == QStringLiteral("ext4") || fstype == QStringLiteral("btrfs") || fstype == QStringLiteral("crypto_LUKS")) {
            kind = QStringLiteral("linux");
        }
        const QString title = !pLabel.isEmpty() ? pLabel : (!pName.isEmpty() ? pName : pPath.section('/', -1));
        QVariantMap seg;
        seg.insert("kind", kind);
        seg.insert("label", QStringLiteral("%1 (%2)").arg(title, fmtSize(sz)));
        seg.insert("sizeText", fmtSize(sz));
        seg.insert("fraction", static_cast<double>(qMax<qint64>(1, sz)) / static_cast<double>(diskBytes));
        m_partitionBarModel.append(seg);
        cursor = qMax(cursor, startSec + sizeSec);
    }
    if (lastLba > cursor) {
        const qint64 gapBytes = (lastLba + 1 - cursor) * sectorSz;
        if (gapBytes >= minGapBytes || m_partitionBarModel.isEmpty()) {
            QVariantMap seg;
            seg.insert("kind", QStringLiteral("free"));
            seg.insert("label", QStringLiteral("Free space (%1)").arg(fmtSize(gapBytes)));
            seg.insert("sizeText", fmtSize(gapBytes));
            seg.insert("fraction", static_cast<double>(gapBytes) / static_cast<double>(diskBytes));
            m_partitionBarModel.append(seg);
        }
    }
    if (m_partitionBarModel.isEmpty()) {
        QVariantMap seg;
        seg.insert("kind", QStringLiteral("free"));
        seg.insert("label", QStringLiteral("Empty disk (%1)").arg(fmtSize(diskBytes)));
        seg.insert("sizeText", fmtSize(diskBytes));
        seg.insert("fraction", 1.0);
        m_partitionBarModel.append(seg);
    }

    const double freeGib = static_cast<double>(m_diskFreeBytes) / (1024.0 * 1024.0 * 1024.0);
    if (m_diskHasGpt && !m_espPartitionsModel.isEmpty() && m_diskFreeBytes >= 13421772800LL) {
        m_diskSummary = QStringLiteral("%1 — %2 GB free space ready for safe dual-boot")
            .arg(m_diskWindowsDetected ? QStringLiteral("Windows detected") : QStringLiteral("Existing OS detected"),
                 QString::number(freeGib, 'f', 1));
    } else if (m_diskWindowsDetected) {
        m_diskSummary = QStringLiteral("Windows detected (%1 GB unallocated). Shrink C: in Windows Disk Management (>=16 GB) for side-by-side install, or choose a partition.")
            .arg(QString::number(freeGib, 'f', 1));
    } else {
        m_diskSummary = QStringLiteral("%1 | %2 GB free | %3 partition(s)")
            .arg(label == QStringLiteral("none") ? QStringLiteral("Empty drive") : label.toUpper(),
                 QString::number(freeGib, 'f', 1),
                 QString::number(parts.size()));
    }
    emit diskInspectionChanged();
}

QString InstallerBridge::probeDevice(const QString &device) {
    int rc = -1;
    const QString out = invokeBackend({"probe", "--device", device}, &rc);
    m_planJson = out;
    emit planJsonChanged();
    m_statusText = rc == 0 ? "Device probed cleanly" : ("Probe failed: " + out);
    emit statusTextChanged();
    return rc == 0 ? out : QString();
}

QString InstallerBridge::generatePlan(const QString &device, const QString &serial, const QString &sizeBytes,
                                      const QString &mode, const QString &espPartition, const QString &rootPartition,
                                      const QString &hostname, const QString &username, const QString &userPassword,
                                      const QString &timezone, const QString &passphrase,
                                      const QString &packagesDir, const QString &pubkeyPath) {
    int rc = -1;
    const QString effectiveMode = mode.isEmpty() ? QStringLiteral("wipe-disk") : mode;
    QStringList args = {
        "plan",
        "--target-device", device,
        "--expect-serial", serial,
        "--expect-size-bytes", sizeBytes,
        "--mode", effectiveMode,
        "--hostname", hostname,
        "--username", username,
        "--timezone", timezone,
        "--passwords-json-stdin",
        "--packages-dir", packagesDir,
        "--pubkey", pubkeyPath,
    };
    if (!espPartition.isEmpty()) {
        args << "--esp-partition" << espPartition;
    }
    if (effectiveMode == "use-partition" && !rootPartition.isEmpty()) {
        args << "--root-partition" << rootPartition;
    }
    const QString out = invokeBackend(args, &rc, makeSecretsJson(passphrase, userPassword));
    m_planJson = out;
    emit planJsonChanged();
    m_statusText = rc == 0 ? "Installation plan validated (zero disk writes)" : ("Plan rejected: " + out);
    emit statusTextChanged();
    return out;
}

QString InstallerBridge::runInstall(const QString &device, const QString &serial, const QString &sizeBytes,
                                    const QString &mode, const QString &espPartition, const QString &rootPartition,
                                    const QString &hostname, const QString &username, const QString &userPassword,
                                    const QString &timezone, const QString &passphrase,
                                    const QString &packagesDir, const QString &pubkeyPath, bool dryRun) {
    if (!dryRun && m_installSucceeded) {
        m_installSucceeded = false;
        emit installSucceededChanged();
    }
    m_progressPercent = dryRun ? 0 : 2;
    emit progressPercentChanged();

    const QString effectiveMode = mode.isEmpty() ? QStringLiteral("wipe-disk") : mode;
    QStringList args = {
        "install",
        "--target-device", device,
        "--expect-serial", serial,
        "--expect-size-bytes", sizeBytes,
        "--mode", effectiveMode,
        "--hostname", hostname,
        "--username", username,
        "--timezone", timezone,
        "--passwords-json-stdin",
        "--packages-dir", packagesDir,
        "--pubkey", pubkeyPath,
    };
    if (!espPartition.isEmpty()) {
        args << "--esp-partition" << espPartition;
    }
    if (effectiveMode == "use-partition" && !rootPartition.isEmpty()) {
        args << "--root-partition" << rootPartition;
    }
    if (dryRun) {
        args << "--dry-run";
    } else {
        args << "--confirm-destructive-format" << "--initramfs" << "/run/furrbyte-live/live/initramfs.img";
    }
    int rc = -1;
    const QString out = invokeBackend(args, &rc, makeSecretsJson(passphrase, userPassword), !dryRun);
    m_planJson = out;
    emit planJsonChanged();
    if (rc == 0) {
        m_progressPercent = 100;
        emit progressPercentChanged();
        if (!dryRun) {
            m_installSucceeded = true;
            emit installSucceededChanged();
        }
        m_statusText = dryRun ? QStringLiteral("Dry-run passed") : QStringLiteral("Installation completed cleanly");
    } else {
        m_statusText = "Install failed: " + out;
    }
    emit statusTextChanged();
    return out;
}

void InstallerBridge::rebootSystem() {
    QProcess::startDetached("/usr/bin/systemctl", {"reboot"});
}
