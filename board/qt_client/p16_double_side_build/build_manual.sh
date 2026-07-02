#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/mnt/d/竞赛/本地化系统/03_qt_source/qt"
BUILD_DIR="$PROJECT_DIR/p16_double_side_build"
SYSROOT="/mnt/d/竞赛/本地化系统/02_bsp/toolchains_reference/sysroot_2k0300"
CXX="/usr/bin/loongarch64-linux-gnu-g++-14"
QT_INCLUDE="/usr/include/x86_64-linux-gnu/qt5"

cd "$PROJECT_DIR"
mkdir -p "$BUILD_DIR"

uic mainscene.ui -o "$BUILD_DIR/ui_mainscene.h"
uic searchscene.ui -o "$BUILD_DIR/ui_searchscene.h"

moc mainscene.h -o "$BUILD_DIR/moc_mainscene.cpp"
moc searchscene.h -o "$BUILD_DIR/moc_searchscene.cpp"

QRC_SOURCE=""
if [ -f resources.qrc ] && grep -q "<file>" resources.qrc; then
    rcc resources.qrc -o "$BUILD_DIR/qrc_resources.cpp"
    QRC_SOURCE="$BUILD_DIR/qrc_resources.cpp"
else
    rm -f "$BUILD_DIR/qrc_resources.cpp"
fi

"$CXX" \
    -std=c++11 \
    -fPIC \
    -msimd=none \
    -mno-lsx \
    -mno-lasx \
    -fno-tree-vectorize \
    -DQT_WIDGETS_LIB \
    -DQT_GUI_LIB \
    -DQT_CORE_LIB \
    -DQT_NETWORK_LIB \
    -DQT_SQL_LIB \
    -DQT_MULTIMEDIA_LIB \
    -DQT_MULTIMEDIAWIDGETS_LIB \
    -I"$PROJECT_DIR" \
    -I"$BUILD_DIR" \
    -I"$QT_INCLUDE" \
    -I"$QT_INCLUDE/QtCore" \
    -I"$QT_INCLUDE/QtGui" \
    -I"$QT_INCLUDE/QtWidgets" \
    -I"$QT_INCLUDE/QtNetwork" \
    -I"$QT_INCLUDE/QtSql" \
    -I"$QT_INCLUDE/QtMultimedia" \
    -I"$QT_INCLUDE/QtMultimediaWidgets" \
    main.cpp \
    mainscene.cpp \
    searchscene.cpp \
    "$BUILD_DIR/moc_mainscene.cpp" \
    "$BUILD_DIR/moc_searchscene.cpp" \
    $QRC_SOURCE \
    -L"$SYSROOT/lib64" \
    -L"$SYSROOT/lib" \
    -L"$SYSROOT/usr/lib" \
    -Wl,-rpath-link,"$SYSROOT/lib64" \
    -Wl,-rpath-link,"$SYSROOT/lib" \
    -Wl,-rpath-link,"$SYSROOT/usr/lib" \
    -Wl,--allow-shlib-undefined \
    -o "$BUILD_DIR/preView" \
    -lQt5Widgets \
    -lQt5Gui \
    -lQt5Core \
    -lQt5Network \
    -lQt5Sql \
    -lQt5Multimedia \
    -lQt5MultimediaWidgets \
    -lpthread \
    -ldl

file "$BUILD_DIR/preView"
readelf -h "$BUILD_DIR/preView" | head -40
readelf -V "$BUILD_DIR/preView" | grep GLIBC | head -50 || true
