#include "furpkg_bridge.h"

#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlContext>

int main(int argc, char *argv[]) {
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName("furrbyte-pkg-gui");
    QCoreApplication::setOrganizationName("Furrbyte Linux");

    FurpkgBridge bridge;
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("furpkgBridge", &bridge);
    engine.loadFromModule("org.furrbyte.pkg", "Main");
    if (engine.rootObjects().isEmpty()) {
        return 1;
    }
    return app.exec();
}
