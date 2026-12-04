#include "installer_bridge.h"

#include <QCommandLineOption>
#include <QCommandLineParser>
#include <QGuiApplication>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>

int main(int argc, char *argv[]) {
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName("furrbyte-installer-ui");
    QCoreApplication::setOrganizationName("Furrbyte Linux");

    QCommandLineParser parser;
    parser.addHelpOption();
    QCommandLineOption devOpt("device", "Prefill target block device.", "device");
    QCommandLineOption serOpt("serial", "Prefill expected target disk serial.", "serial");
    QCommandLineOption sizeOpt("size-bytes", "Prefill expected target disk size in bytes.", "bytes");
    QCommandLineOption passOpt("passwords-json-stdin", "Read initial account and disk passwords from standard input.");
    parser.addOption(devOpt);
    parser.addOption(serOpt);
    parser.addOption(sizeOpt);
    parser.addOption(passOpt);
    parser.process(app);

    QJsonObject secrets;
    if (parser.isSet(passOpt)) {
        QFile input;
        if (!input.open(stdin, QIODevice::ReadOnly)) return 2;
        const QJsonDocument doc = QJsonDocument::fromJson(input.readAll());
        if (!doc.isObject()) return 2;
        secrets = doc.object();
    }
    InstallerBridge bridge;
    bridge.setPrefill(
        parser.value(devOpt),
        parser.value(serOpt),
        parser.value(sizeOpt),
        secrets.value("luks_passphrase").toString(),
        secrets.value("user_password").toString()
    );

    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("installerBridge", &bridge);
    engine.loadFromModule("org.furrbyte.installer", "InstallerWindow");
    if (engine.rootObjects().isEmpty()) {
        return 1;
    }
    return app.exec();
}
