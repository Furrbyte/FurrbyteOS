#include "installer_bridge.h"

#include <QCommandLineOption>
#include <QCommandLineParser>
#include <QGuiApplication>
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
    QCommandLineOption passOpt("passphrase", "Prefill LUKS2 passphrase field.", "passphrase");
    parser.addOption(devOpt);
    parser.addOption(serOpt);
    parser.addOption(sizeOpt);
    parser.addOption(passOpt);
    parser.process(app);

    InstallerBridge bridge;
    bridge.setPrefill(
        parser.value(devOpt),
        parser.value(serOpt),
        parser.value(sizeOpt),
        parser.value(passOpt)
    );

    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("installerBridge", &bridge);
    engine.loadFromModule("org.furrbyte.installer", "InstallerWindow");
    if (engine.rootObjects().isEmpty()) {
        return 1;
    }
    return app.exec();
}
