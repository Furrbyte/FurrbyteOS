cmake_minimum_required(VERSION 3.24)
project(furrbyte-pkg-gui VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 REQUIRED COMPONENTS Core Gui Qml Quick QuickControls2)
qt_policy(SET QTP0001 NEW)

qt_add_executable(furrbyte-pkg-gui
    src/main.cpp
    src/furpkg_bridge.h
    src/furpkg_bridge.cpp
)

qt_add_qml_module(furrbyte-pkg-gui
    URI org.furrbyte.pkg
    VERSION 1.0
    QML_FILES
        qml/Main.qml
)

target_link_libraries(furrbyte-pkg-gui PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Qml
    Qt6::Quick
    Qt6::QuickControls2
)

install(TARGETS furrbyte-pkg-gui DESTINATION bin)
install(PROGRAMS helper/furrbyte-pkg-helper DESTINATION libexec)
install(PROGRAMS helper/furrbyte-pkg-list DESTINATION libexec)
install(FILES policy/org.furrbyte.pkg.policy DESTINATION share/polkit-1/actions)
install(FILES data/org.furrbyte.pkg.desktop DESTINATION share/applications)
