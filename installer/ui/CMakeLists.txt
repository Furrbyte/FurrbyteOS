cmake_minimum_required(VERSION 3.24)
project(furrbyte-installer-ui VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 REQUIRED COMPONENTS Core Gui Qml Quick QuickControls2)
qt_policy(SET QTP0001 NEW)

qt_add_executable(furrbyte-installer-ui
    src/main.cpp
    src/installer_bridge.h
    src/installer_bridge.cpp
)

qt_add_qml_module(furrbyte-installer-ui
    URI org.furrbyte.installer
    VERSION 1.0
    QML_FILES
        qml/InstallerWindow.qml
)

target_link_libraries(furrbyte-installer-ui PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::Qml
    Qt6::Quick
    Qt6::QuickControls2
)

install(TARGETS furrbyte-installer-ui DESTINATION bin)
install(FILES policy/org.furrbyte.installer.policy DESTINATION share/polkit-1/actions)
install(FILES data/org.furrbyte.installer.desktop DESTINATION share/applications)
