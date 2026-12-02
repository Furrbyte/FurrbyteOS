#include "installer_bridge.h"

#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlContext>

int main(int argc, char *argv[]) {
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName("furrbyte-installer-ui");
    QCoreApplication::setOrganizationName("Furrbyte Linux");

    InstallerBridge bridge;
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("installerBridge", &bridge);
    engine.loadFromModule("org.furrbyte.installer", "InstallerWindow");
    if (engine.rootObjects().isEmpty()) {
        return 1;
    }
    return app.exec();
}
