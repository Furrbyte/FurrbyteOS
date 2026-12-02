cmake_minimum_required(VERSION 3.24)
project(furrbyte-browser VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 REQUIRED COMPONENTS Core Gui Widgets Network)

add_executable(furrbyte-browser src/main.cpp)
target_link_libraries(furrbyte-browser PRIVATE Qt6::Core Qt6::Gui Qt6::Widgets Qt6::Network)

install(TARGETS furrbyte-browser DESTINATION bin)
install(FILES data/org.furrbyte.browser.desktop DESTINATION share/applications)
